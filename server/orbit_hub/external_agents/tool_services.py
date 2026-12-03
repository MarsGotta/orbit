"""Call the same services as the signed MCP transport using a claimed turn."""

from starlette.concurrency import run_in_threadpool

from .. import bridge_route as bridge
from ..bridge_outcomes import rendered_action
from ..errors import HubError, PrivateError
from ..genui import PATH as UI_PATH
from ..genui.route import Emission
from ..meetings_bridge import models as meetings
from ..private_route import json_response
from ..vault import routes as vault
from ..vault.models import Read, parse
from .protocol import UiPublish
from .routes import commit_output

MEETING_READS = {
    meetings.LIST_PATH: (meetings.ListRequest, "read_list_meetings"),
    meetings.NOTE_PATH: (meetings.NoteRequest, "read_note"),
    meetings.TRANSCRIPT_PATH: (meetings.TranscriptRequest, "read_transcript"),
}


class ToolServices:
    def __init__(self, attempt, vault_service, key):
        self.attempt, self.vault, self.key = attempt, vault_service, key
        self.hub = attempt.hub
        self.bridge = self.hub.device_bridge

    async def call(self, path, body):
        caller, device = self.attempt.check(
            receipt_only=self.attempt.name in {"orbit_action_result", "orbit_perform_action"}
        )
        if path == bridge.DEVICES_PATH:
            return json_response({"devices": self.bridge.device_inventory(device)})
        if path == bridge.ACCESS_PATH:
            return json_response(self.bridge.describe_access(caller.agent_id))
        if path == bridge.PATH:
            return await self.device_call(body, device)
        if path == bridge.ACTION_RESULT_PATH:
            request = bridge.ActionResultRequest.model_validate_json(body)
            self.attempt.existing_action(request.operation_id)
            return self.action_result(device, caller.agent_id, request.operation_id)
        if path == bridge.SKILL_PATH:
            request = bridge.SkillRequest.model_validate_json(body)
            return json_response(self.bridge.read_skill(request))
        if path == UI_PATH:
            return await self.publish_ui(device, Emission.model_validate_json(body))
        if path == vault.BRIDGE_PATH:
            request = parse(Read, body)
            return await vault.read(self.vault, request)
        if path == meetings.ATTACHMENT_PATH:
            request = meetings.AttachmentRequest.model_validate_json(body)
            result = await run_in_threadpool(
                self.hub.meetings_bridge.read_attachment,
                request,
                conversation_id=self.attempt.call.conversation_id,
            )
            return json_response(result)
        if path in MEETING_READS:
            model, read = MEETING_READS[path]
            request = model.model_validate_json(body)
            result = await run_in_threadpool(getattr(self.hub.meetings_bridge, read), request)
            return json_response(result)
        raise HubError("tool_service_unknown", "The tool service is unavailable", 500)

    async def publish_ui(self, device: str, request: Emission):
        call = self.attempt.call
        output = UiPublish(
            type="ui.publish", grant=call.grant, spec=request.spec, fallback=request.fallback
        )

        def save():
            self.attempt.check()
            return self.hub.store.external_agents.publish_tool_ui(
                self.attempt.digest,
                call.conversation_id,
                call.turn_id,
                output,
                round(self.hub.now() * 1000),
            )

        receipt = await commit_output(
            self.hub, device, call.conversation_id, call.turn_id, output, save
        )
        return json_response(receipt)

    def action_result(self, device: str, agent_id: str, operation_id: str):
        request = bridge.ActionResultRequest(
            protocol=bridge.PROTOCOL,
            device_id=device,
            agent_id=agent_id,
            operation_id=operation_id,
        )
        return json_response(rendered_action(self.bridge.read_action_result(request)))

    async def device_call(self, body, device):
        request = self.bridge.parse_request(body)
        if request.device_id != device:
            raise HubError("device_outside_turn", "The tool must use the turn's device", 403)
        if request.capability != "perform_action":
            return await self.dispatch(request)
        operation_id = self.attempt.operation_id(self.key)
        try:
            self.attempt.existing_action(operation_id, request.model_dump(mode="json"))
        except PrivateError as exc:
            if exc.code != "operation_not_found":
                raise
            self.attempt.check()
            return await self.dispatch(request, operation_id=operation_id)
        response = self.action_result(device, request.agent_id, operation_id)
        return response

    async def dispatch(self, request, *, operation_id=None):
        slots = self.bridge.requests
        if slots.locked():
            raise PrivateError(429, "busy", {"max": bridge.CONCURRENT_REQUESTS})
        async with slots:
            self.attempt.check()
            reply = await self.bridge.dispatch(
                request,
                operation_id=operation_id,
                reserve=self.attempt.reserve_action,
            )
        return bridge.device_response(reply)
