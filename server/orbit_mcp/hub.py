"""Signed, bounded HTTP client for the private Orbit hub routes."""

from __future__ import annotations

import json
import time
from uuid import uuid4

import httpx
from pydantic import ValidationError

from orbit_hub.assistant.access import GROUPS
from orbit_hub.bridge_outcomes import JOURNALED
from orbit_hub.bridge_route import ACCESS_PATH, ACTION_RESULT_PATH, DEVICES_PATH, SKILL_PATH
from orbit_hub.bridge_route import IN_FLIGHT as IN_FLIGHT_OUTCOME
from orbit_hub.bridge_route import PATH as BRIDGE_PATH
from orbit_hub.bridge_route import PROTOCOL as BRIDGE_PROTOCOL
from orbit_hub.genui import ACCESS_GROUP
from orbit_hub.log import current_op, get_logger, new_op
from orbit_hub.meetings_bridge import ATTACHMENT_PATH, LIST_PATH, NOTE_PATH, TRANSCRIPT_PATH
from orbit_hub.meetings_bridge import PROTOCOL as MEETINGS_PROTOCOL
from orbit_hub.private_auth import canonical, sign_request

from . import calendar as agenda
from . import meeting_replies as replies
from .bridge import (
    MAX_BRIDGE_DETAIL_CHARS,
    MAX_TOOL_NAME_BYTES,
    PARAMETER_MODELS,
    RESULT_MODELS,
    BridgeRefusal,
    ScreenshotContentResult,
    validation_detail,
)
from .config import Config, Credentials
from .meeting_requests import listing as meeting_listing

# The hub waiter ends at 30 s; five more seconds let its named refusal return.
# This is the translator's HTTP wait, not a retry of an input action.
BRIDGE_TIMEOUT_SECONDS = 35.0
# The device listing and an action's outcome are answered by the hub itself,
# without a round trip to the Mac, so they get the shorter wait.
ROUTE_TIMEOUT_SECONDS = 10.0
MEETINGS_TIMEOUT_SECONDS = 10.0
DEVICES_CACHE_SECONDS = 10.0
# The most pages one catalogue may take. A Mac's catalogue is bounded to
# 256 KiB and a page carries up to 96 KiB, so three would do; 64 leaves room
# for a Mac whose pages are small without ever letting the walk run forever.
CATALOGUE_PAGES = 64

# An action the hub has handed to the Mac is in flight, and that is the only
# word for it. The tolerance for the approval word an older hub used is gone,
# because the hub and this translator ship and restart together from one
# version folder; any other word is an invalid response and is never repeated
# to the assistant. The user granted Orbit the use of their computer in macOS;
# nothing downstream of that is waiting on them.
IN_FLIGHT_OUTCOMES = frozenset({IN_FLIGHT_OUTCOME})
IN_FLIGHT_NOTICE = "The action is already running on the Mac."
IN_FLIGHT_NEXT_STEP = "Check its outcome with orbit_action_result and this operation_id."
# These are journal reads, including receipts saved before 0.6, not states a
# current Mac may emit. Removing old values would make durable receipts unreadable.
SETTLED_OUTCOMES = frozenset({"performed", "unknown", "failed", "expired", "rejected"})

# How much of the Mac's own sentence travels back to whoever asked.
# Long enough for any refusal the Mac actually writes — the longest one today is
# under 200 characters — and short enough that a Mac answering with something
# else cannot use a refusal as a channel.
MAC_NOTICE_CHARS = MAX_BRIDGE_DETAIL_CHARS

logger = get_logger("orbit_hub.orbit_mcp")


def _in_flight(operation_id: str | None = None) -> dict:
    """What an action still under way is called, and where to read its end.

    Never the word approval: saying so made the assistant tell the user a page
    had been left pending their approval when it was already open on their screen.
    """
    answer: dict = {
        "outcome": IN_FLIGHT_OUTCOME,
        "notice": IN_FLIGHT_NOTICE,
        "next_step": IN_FLIGHT_NEXT_STEP,
    }
    if operation_id is not None:
        answer["operation_id"] = operation_id
    return answer


class HubClientError(RuntimeError):
    def __init__(self, code: str, status: int | None = None, detail: dict | None = None):
        self.code = code
        self.status = status
        # Numbers the hub measured for this one refusal, kept apart from the
        # fixed message so the tool decides what is safe to say out of them.
        # The same channel carries `mac_notice`: the one
        # sentence the Mac wrote about this refusal, already bounded.
        self.detail = detail if isinstance(detail, dict) else {}
        super().__init__(code)


def _walk_failure(exc: agenda.WalkError) -> HubClientError:
    """A page that could not be joined, with the translator's own sentence on why.

    The sentence is built from numbers in ``calendar.py``, never from agenda
    content, and travels in the same ``walk_notice`` channel as the restart count.
    """
    return HubClientError(exc.code, detail={"walk_notice": exc.notice} if exc.notice else None)


def _failure(payload: dict, status: int) -> HubClientError:
    code, refusal = payload.get("code"), payload.get("refusal")
    detail = {
        key: payload[key]
        for key in ("message", "device_version")
        if isinstance(payload.get(key), str)
    }
    if isinstance(refusal, dict):
        detail["refusal"] = refusal
        if not isinstance(code, str):
            code = refusal.get("code")
    return HubClientError(
        code if isinstance(code, str) else "hub_response_without_code", status, detail
    )


def validate_parameters(capability, parameters):
    try:
        PARAMETER_MODELS[capability].model_validate(parameters)
    except KeyError:
        raise HubClientError("unknown_capability") from None
    except ValidationError as error:
        details = validation_detail(error, "")
        if (
            capability in {"screenshot", "selected_text"}
            and error.errors()[0]["type"] == "extra_forbidden"
        ):
            details["expected"] = (
                "application, title and full_screen"
                if capability == "screenshot"
                else "application and title"
            )
        if capability == "perform_action":
            action = parameters.get("action") if isinstance(parameters, dict) else parameters
            details["received_keys"] = (
                json.dumps(sorted(action), ensure_ascii=False) if isinstance(action, dict) else "[]"
            )
            details["received_type"] = type(action).__name__
            if (
                details["field"] == "action.tool"
                and isinstance(action, dict)
                and isinstance(action.get("tool"), str)
            ):
                details.update(
                    bytes=len(action["tool"].encode("utf-8")), max_bytes=MAX_TOOL_NAME_BYTES
                )
        raise HubClientError(
            "invalid_parameters",
            detail={
                "refusal": {"code": "invalid_parameters", **details, "retry": {"kind": "after_fix"}}
            },
        ) from None
    return parameters


def validate_mac_payload(capability, payload):
    """Validate at the consumer, retaining every byte of the relayed JSON values."""
    prefix = (
        "refusal"
        if payload.get("state") == "refused" or ("refusal" in payload and "result" not in payload)
        else "result"
    )
    try:
        if prefix == "refusal":
            BridgeRefusal.model_validate(payload["refusal"])
        else:
            model = (
                ScreenshotContentResult if capability == "screenshot" else RESULT_MODELS[capability]
            )
            model.model_validate(payload.get("result"))
    except ValidationError as error:
        details = validation_detail(error, prefix)
        details["device_version"] = payload.get("device_version") or "not reported"
        raise HubClientError(
            "device_reply_invalid",
            detail={
                "device_version": details["device_version"],
                "refusal": {
                    "code": "device_reply_invalid",
                    **details,
                    "retry": {"kind": "check_outcome" if capability in JOURNALED else "after_fix"},
                },
            },
        ) from None


class HubClient:
    def __init__(self, config: Config, *, client_factory=None, clock=None, local_request=None):
        self.config = config
        self.local_request = local_request
        self._client_factory = client_factory or httpx.AsyncClient
        self._clock = clock or (lambda: int(time.time() * 1000))
        self._devices_cache: tuple[float, list[dict]] | None = None

    def update_config(self, config: Config) -> None:
        if (
            config.hub_url != self.config.hub_url
            or config.device_bridge != self.config.device_bridge
        ):
            self._devices_cache = None
        self.config = config

    async def devices(self, *, fresh: bool = False) -> list[dict]:
        now = time.monotonic()
        if not fresh and self._devices_cache is not None:
            cached_at, cached = self._devices_cache
            if now - cached_at < DEVICES_CACHE_SECONDS:
                return [dict(row) for row in cached]
        response = await self._request(
            DEVICES_PATH,
            b"",
            self.config.device_bridge,
            BRIDGE_PROTOCOL,
            ROUTE_TIMEOUT_SECONDS,
            None,
            method="GET",
        )
        payload = self._json_payload(response)
        rows = payload.get("devices")
        if response.status_code >= 400:
            raise _failure(payload, response.status_code)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise HubClientError("invalid_response", response.status_code)
        cached = [dict(row) for row in rows]
        self._devices_cache = (now, cached)
        return [dict(row) for row in cached]

    def _agent(self) -> dict:
        """The agent field of a request: this translator's agent, or nothing
        for the default agent, so a request without it stays as it was."""
        agent_id = self.config.agent_id
        return {} if agent_id is None else {"agent_id": agent_id}

    async def agent_request(self, path: str, **fields) -> dict:
        response = await self._request(
            path,
            canonical({"protocol": BRIDGE_PROTOCOL, **self._agent(), **fields}),
            self.config.device_bridge,
            BRIDGE_PROTOCOL,
            ROUTE_TIMEOUT_SECONDS,
            None,
        )
        payload = self._json_payload(response)
        if response.status_code >= 400:
            raise _failure(payload, response.status_code)
        return payload

    async def agent_access(self) -> tuple[str, dict[str, bool], bool, str | None]:
        """The translator's agent, its access groups, skill storage and kind."""
        payload = await self.agent_request(ACCESS_PATH)
        agent_id, groups = payload.get("agent_id"), payload.get("groups")
        skills_in_hub = payload.get("skills_in_hub")
        kind = payload.get("kind")
        if (
            not isinstance(agent_id, str)
            or not isinstance(groups, dict)
            or any(type(groups.get(group)) is not bool for group in GROUPS if group != ACCESS_GROUP)
            or type(skills_in_hub) is not bool
            or (kind is not None and not isinstance(kind, str))
            or (ACCESS_GROUP in groups and type(groups[ACCESS_GROUP]) is not bool)
        ):
            raise HubClientError("invalid_response", 200)
        return agent_id, {group: groups.get(group, False) for group in GROUPS}, skills_in_hub, kind

    async def skill(self, name: str) -> str:
        """The instructions of this translator's agent's enabled skill `name`."""
        instructions = (await self.agent_request(SKILL_PATH, name=name)).get("instructions")
        if not isinstance(instructions, str):
            raise HubClientError("invalid_response", 200)
        return instructions

    async def device_request(self, device_id: str, capability: str, parameters: dict) -> dict:
        validate_parameters(capability, parameters)
        body = canonical(
            {
                "protocol": BRIDGE_PROTOCOL,
                "device_id": device_id,
                "capability": capability,
                "parameters": parameters,
                **self._agent(),
            }
        )
        response = await self._request(
            BRIDGE_PATH,
            body,
            self.config.device_bridge,
            BRIDGE_PROTOCOL,
            BRIDGE_TIMEOUT_SECONDS,
            device_id,
        )
        payload = self._json_payload(response)
        if response.status_code < 400 and payload.get("state") == "pending":
            operation_id = payload.get("operation_id")
            if (
                capability != "perform_action"
                or not isinstance(operation_id, str)
                or payload.get("outcome") not in IN_FLIGHT_OUTCOMES
            ):
                raise HubClientError("invalid_response", response.status_code)
            # «Pending» means the Mac has it, not that anyone is being asked.
            return _in_flight(operation_id)
        if (
            capability in JOURNALED
            and response.status_code < 400
            and payload.get("state") == "answered"
            and "outcome" in payload
        ):
            return self._action_payload(payload, response.status_code, capability)
        if payload.get("state") == "refused":
            # Old Macs' refused+code replies are deliberately no longer accepted.
            if not isinstance(payload.get("refusal"), dict):
                raise HubClientError("invalid_response", response.status_code)
            validate_mac_payload(capability, payload)
        if response.status_code >= 400 or payload.get("state") != "answered":
            # The Mac explains its own refusals in a sentence and
            # this is where that sentence used to die, leaving the caller the
            # code and the fixed table entry — which is how `orbit_calendar`
            # spent its first day telling the user their parameters were wrong
            # without ever saying which one or why. Every capability's refusal
            # comes through here, so every one of them now carries its cause.
            failure = _failure(payload, response.status_code)
            failure.detail["capability"] = capability
            raise failure
        validate_mac_payload(capability, payload)
        return payload["result"]

    async def control_tools(self, device_id: str) -> list[dict]:
        """The engine's whole catalogue, walked page by page.

        The Mac answers `control_tools` one page at a time because the whole
        catalogue does not fit a hub frame. The walk lives here rather than in
        the tool so that Deimos still asks once and gets everything: the extra
        round trips are between this process and the Mac, never between Deimos
        and this process.

        Every page is validated as `ControlToolsResult` first, so its counters
        are there; a catalogue that fits one page comes without a continuation
        and the walk ends on it.
        """
        after_index = 0
        tools: list[dict] = []
        total = None
        for _ in range(CATALOGUE_PAGES):
            parameters = {"after_index": after_index} if after_index else {}
            result = await self.device_request(device_id, "control_tools", parameters)
            declared = result["total"]
            if result["after_index"] != after_index or declared < 0:
                raise HubClientError("invalid_response")
            # A catalogue that changed size mid-walk would assemble into a
            # list that never existed on the Mac. Say so rather than hand
            # Deimos a mixture of two engines.
            if total is not None and declared != total:
                raise HubClientError("catalogue_changed")
            total = declared
            tools.extend(result["tools"])
            following = result.get("next_after_index")
            if following is None:
                if len(tools) != total:
                    raise HubClientError("invalid_response")
                return tools
            if type(following) is not int or following <= after_index:
                raise HubClientError("invalid_response")
            after_index = following
        raise HubClientError("invalid_response")

    async def action_result(self, device_id: str, operation_id: str) -> dict:
        body = canonical(
            {
                "protocol": BRIDGE_PROTOCOL,
                "device_id": device_id,
                "operation_id": operation_id,
                **self._agent(),
            }
        )
        response = await self._request(
            ACTION_RESULT_PATH,
            body,
            self.config.device_bridge,
            BRIDGE_PROTOCOL,
            ROUTE_TIMEOUT_SECONDS,
            device_id,
        )
        payload = self._json_payload(response)
        if response.status_code >= 400 or payload.get("state") != "answered":
            raise _failure(payload, response.status_code)
        # The Mac the hub found the action on, when not the one asked: its
        # result, even one that cannot be read, is that Mac's (`tools.control`).
        ran_on = payload.pop("device_id", None)
        try:
            answer = self._action_payload(payload, response.status_code)
        except HubClientError as exc:
            exc.detail["device_id"] = ran_on
            raise
        return answer if ran_on is None else {**answer, "device_id": ran_on}

    def _action_payload(self, payload: dict, status_code: int, capability="perform_action") -> dict:
        if "result" in payload or "refusal" in payload:
            validate_mac_payload(capability, payload)
        outcome = payload.get("outcome")
        if outcome in IN_FLIGHT_OUTCOMES:
            # Still running. Say that, and say where to look again.
            return _in_flight(
                payload.get("operation_id") if self.local_request is not None else None
            )
        if outcome not in SETTLED_OUTCOMES:
            raise HubClientError("invalid_response", status_code)
        hidden = (
            {"protocol", "state"}
            if self.local_request is not None
            else {
                "protocol",
                "state",
                "operation_id",
            }
        )
        return {key: value for key, value in payload.items() if key not in hidden}

    async def calendar_read(self, device_id: str, start_ms: int, end_ms: int) -> dict:
        """The user's whole agenda for ``[start_ms, end_ms)``, however many pages it takes.

        Deimos asks once. The Mac answers ``calendar_read`` a page at
        a time and says where the next one starts; the walk lives here, like the
        catalogue's, so the extra round trips are between this process and the
        Mac and never between Deimos and this process.

        When the Mac says the read it was paging was lost because its reader
        restarted (``calendar_read_restarted``) or macOS cut capture without a
        privacy stop (``capture_stopped``), the walk starts again from the
        beginning, up to ``agenda.RESTARTS`` times, and then says how many
        times it tried.
        """
        attempts = 0
        while True:
            try:
                return await self._calendar_walk(device_id, start_ms, end_ms)
            except HubClientError as exc:
                reason = None
                refusal = exc.detail.get("refusal")
                if exc.code == "read_interrupted" and isinstance(refusal, dict):
                    cause = refusal.get("cause")
                    reason = cause.get("kind") if isinstance(cause, dict) else None
                    if reason == "helper_restarted":
                        reason = "calendar_read_restarted"
                if reason not in {"calendar_read_restarted", "capture_stopped"}:
                    raise
                attempts += 1
                if attempts > agenda.RESTARTS:
                    raise HubClientError(
                        exc.code,
                        exc.status,
                        {
                            **exc.detail,
                            "walk_notice": (
                                f"Orbit started the read {attempts} times and the Mac lost it "
                                "each time before finishing it."
                            ),
                        },
                    ) from None

    async def _calendar_walk(self, device_id: str, start_ms: int, end_ms: int) -> dict:
        reading = agenda.Reading(start_ms, end_ms)
        parameters: dict | None = {"start_ms": start_ms, "end_ms": end_ms}
        while parameters is not None:
            result = await self.device_request(device_id, "calendar_read", parameters)
            try:
                parameters = agenda.next_request(reading, parameters, result)
            except agenda.WalkError as exc:
                raise _walk_failure(exc) from None
        try:
            return reading.answer()
        except agenda.WalkError as exc:
            raise _walk_failure(exc) from None

    async def meetings(
        self,
        device_id: str,
        since_ms: int,
        limit: int,
        before_ms: int | None = None,
        before_id: str | None = None,
    ) -> dict:
        """One page of the person's meetings, newest first, and whether more remain."""
        request = meeting_listing(device_id, since_ms, limit, before_ms, before_id)
        payload = await self._meetings_call(LIST_PATH, request, device_id)
        if not replies.listing_valid(payload):
            raise HubClientError("invalid_response")
        return {"meetings": payload["meetings"], "more": payload["more"]}

    async def transcript(
        self, device_id: str, recording_id: str, format: str, after_index: int = 0
    ) -> dict:
        """The hub's page of the transcript that starts at `after_index`.

        The hub pages at 1 MiB; what reaches Deimos is cut much shorter by the
        tool, so one hub page is always enough for one answer.
        """
        request = {"device_id": device_id, "recording_id": recording_id, "format": format}
        if after_index:
            request["after_index"] = after_index
        payload = await self._meetings_call(TRANSCRIPT_PATH, request, device_id)
        if not replies.transcript_valid(payload, after_index):
            raise HubClientError("invalid_response")
        return payload

    async def note(self, device_id: str, recording_id: str) -> dict:
        """The note as the user sees it; a note not written yet is the hub's refusal."""
        payload = await self._meetings_call(
            NOTE_PATH, {"device_id": device_id, "recording_id": recording_id}, device_id
        )
        if not replies.note_valid(payload):
            raise HubClientError("invalid_response")
        return payload

    async def attachment(self, device_id: str, attachment_id: str, after_index: int = 0) -> dict:
        """One file the user attached: an image whole, text from `after_index`."""
        request = {"device_id": device_id, "attachment_id": attachment_id}
        if after_index:
            request["after_index"] = after_index
        payload = await self._meetings_call(ATTACHMENT_PATH, request, device_id)
        if not replies.attachment_valid(payload, after_index):
            raise HubClientError("invalid_response")
        return payload

    async def _meetings_call(self, path: str, request: dict, device_id: str) -> dict:
        credentials = self.config.meetings
        response = await self._request(
            path,
            canonical({**request, **self._agent()}),
            credentials,
            MEETINGS_PROTOCOL,
            MEETINGS_TIMEOUT_SECONDS,
            device_id,
        )
        payload = self._json_payload(response)
        if response.status_code >= 400:
            raise _failure(payload, response.status_code)
        return payload

    async def _request(
        self,
        path: str,
        body: bytes,
        credentials: Credentials | None,
        protocol: str,
        timeout: float,
        device: str | None,
        *,
        method: str = "POST",
    ) -> httpx.Response:
        if self.local_request is not None:
            return await self.local_request(path, body)
        if credentials is None:
            raise HubClientError(
                "meetings_not_configured" if protocol == MEETINGS_PROTOCOL else "config_invalid"
            )
        started = time.monotonic()
        code = "answered"
        try:
            issued_at_ms = self._clock()
            if type(issued_at_ms) is not int:
                raise HubClientError("client_clock")
            headers = sign_request(
                protocol,
                path,
                credentials.key_id,
                credentials.key,
                body,
                issued_at_ms=issued_at_ms,
                nonce=str(uuid4()),
            )
            headers["content-type"] = "application/json"
            headers["X-Orbit-Op"] = current_op() or new_op()
            async with self._client_factory(timeout=timeout) as client:
                url = f"{self.config.hub_url}{path}"
                if method == "GET":
                    response = await client.get(url, headers=headers)
                else:
                    response = await client.post(url, content=body, headers=headers)
            if response.status_code >= 400:
                code = f"http_{response.status_code}"
                try:
                    error_payload = response.json()
                except (ValueError, UnicodeError):
                    error_payload = None
                if isinstance(error_payload, dict):
                    response_code = error_payload.get("code")
                    if isinstance(response_code, str):
                        code = response_code
            return response
        except httpx.TimeoutException:
            code = "no_answer"
            raise HubClientError(code) from None
        except httpx.HTTPError:
            code = "hub_unavailable"
            raise HubClientError(code) from None
        except HubClientError as exc:
            code = exc.code
            raise
        finally:
            logger.info(
                "orbit_mcp_request",
                extra={
                    "event": "orbit_mcp_request",
                    "code": code,
                    "device": device,
                    "elapsed_ms": max(0, int((time.monotonic() - started) * 1000)),
                },
            )

    @staticmethod
    def _json_payload(response: httpx.Response) -> dict:
        try:
            payload = response.json()
        except (ValueError, UnicodeError):
            raise HubClientError("invalid_response", response.status_code) from None
        if not isinstance(payload, dict):
            raise HubClientError("invalid_response", response.status_code)
        return payload
