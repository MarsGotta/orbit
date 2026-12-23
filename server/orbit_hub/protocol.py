"""Validated public protocol; upstream JSON-RPC is deliberately not exposed."""

import re
from itertools import pairwise
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from .device_groups import DEVICE_GROUPS, DEVICE_KINDS
from .errors import HubError  # also re-exported: the public protocol error
from .identifiers import RecordingId, canonical_uuid


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")


# Bounds the human recording title copied into the final manifest, and the
# name the user gives a meeting (`meetings.repository.meeting_title`):
# the same title, so the same bound, which the Mac keeps in
# `orbit_core::MAX_MANIFEST_TITLE_CHARACTERS` (both in contracts/constants.json
# as MAX_MEETING_TITLE_CHARS, compared by scripts/tests/test_constants_copies.py).
# Pydantic counts Unicode characters in `str`; this is not a byte, receipt,
# transcript, or source-content limit.
MAX_RECORDING_TITLE_CHARACTERS = 256
HUB_PROTOCOL = 1
# Same cause-label bound as the Mac; capability details remain opaque.
MAX_BRIDGE_CODE_BYTES = 64


# An installation's id as a device sends it: a canonical UUID, 36 lowercase
# hexadecimal characters with hyphens.
InstallationId = Annotated[str, Field(min_length=36, max_length=36), AfterValidator(canonical_uuid)]


class PairRequest(StrictModel):
    code: str = Field(min_length=16, max_length=160)
    name: str = Field(min_length=1, max_length=80)
    # What the device is and the groups it handles (`device_groups`); one
    # that says neither is a Mac that handles every group.
    kind: Literal[DEVICE_KINDS] = "mac"
    capabilities: list[Literal[DEVICE_GROUPS]] | None = None
    # The id of the Orbit installation that pairs; none is unknown. Kept,
    # never read by the hub: two pairings of one installation stay two devices.
    installation_id: InstallationId | None = None

    @model_validator(mode="after")
    def _groups_once(self):
        if self.capabilities is not None and len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("a device group is repeated")
        return self


class DeviceSummary(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=80)
    paired_at: float = Field(ge=0)
    connected: bool
    assistant_turn_active: bool | None = None
    last_seen: float = Field(ge=0)
    # Absent from an older hub, whose devices are all Macs that handle
    # everything: None is every group (`device_groups.handled`).
    kind: Literal[DEVICE_KINDS] = "mac"
    capabilities: list[str] | None = None


class Frame(StrictModel):
    v: Literal[1]
    id: str
    method: Literal[
        "chat.send",
        "chat.ui.action",
        "chat.observe",
        "chat.interrupt",
        "approval.respond",
        "clarify.respond",
        "ping",
        "device.reply",
    ]
    params: dict = Field(default_factory=dict)
    # The action this frame belongs to (`log.OP_PATTERN`). Not part
    # of the request: an operation's fingerprint leaves it out, and one that is
    # not valid is replaced rather than refusing the frame (`log.bind_op`).
    op: Any = None

    def uuid(self) -> str:
        return str(UUID(self.id))


class SessionParams(StrictModel):
    session_id: str = Field(min_length=1, max_length=80)


class UiActionParams(SessionParams):
    model_config = ConfigDict(strict=True, extra="forbid")

    # SQLite's positive ROWID, sent as a string to preserve all 64 bits in JS.
    message_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    surface_id: InstallationId
    revision: int = Field(ge=0, le=2**63 - 1)
    action: str = Field(min_length=1)
    node_id: str | None = Field(default=None, min_length=1)
    path: str | None = Field(default=None, min_length=1)
    values: dict[str, Any]

    @model_validator(mode="after")
    def node_identity(self):
        if (self.node_id is None) == (self.path is None):
            raise ValueError("provide either node_id or path")
        return self


class InterruptParams(SessionParams):
    turn_id: str = Field(min_length=1, max_length=80)


class VoiceParams(StrictModel):
    """The turn is a voice note of this length; its Mac sends the audio apart
    (`PUT /v1/voice-notes/{client_id}`, `storage/voice_notes.py`)."""

    duration_ms: int = Field(ge=0, le=2**63 - 1)


class MeetingParams(StrictModel):
    """The turn is a question about this meeting; the hub adds its
    last `minutes` of transcript. The title is the Mac's: the hub only learns
    it when the recording is finalized."""

    recording_id: RecordingId
    # Only selects transcript lines; the turn's size is bounded by
    # `meeting_context.MAX_TURN_BYTES`, so no ceiling is needed here.
    minutes: int = Field(ge=1)
    title: str = Field(default="", max_length=MAX_RECORDING_TITLE_CHARACTERS)


class SendParams(StrictModel):
    # Empty only beside attachments: a file alone is a question too.
    text: str = Field(max_length=32000)
    session_id: str | None = Field(default=None, max_length=80)
    call_active: bool = False
    # The Mac's id for the message, kept in the user's row so the Mac
    # can tell its own turn and its voice note's audio. A UUID; 80 is the
    # session id's bound.
    client_id: str | None = Field(default=None, min_length=1, max_length=80)
    voice: VoiceParams | None = None
    meeting: MeetingParams | None = None
    # The agent the turn is for (`ready.agents`); absent, the session's or the
    # default. 80 bounds what `agent_not_found` echoes back, like the session
    # id: an id is at most 32, so a longer one is refused as not found.
    agent_id: str | None = Field(default=None, min_length=1, max_length=80)
    # The ids of the files uploaded for this turn (`POST /v1/attachments`),
    # in the order the user attached them. 64 bounds what the frame validates
    # before the hub counts them; the ceiling the user hears, with its numbers,
    # is `attachments.MAX_MESSAGE_ATTACHMENTS`. An id is a UUID.
    attachments: list[str] = Field(default_factory=list, max_length=64)
    # Hand this conversation of the device over to `agent_id` (`handover`):
    # the turn opens a new conversation that carries what was said in it,
    # and, with an empty `text`, its unanswered question. 80 is the session
    # id's bound.
    handover_from: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def text_or_attachments(self):
        if not self.text and not self.attachments and self.handover_from is None:
            raise ValueError("chat.send needs text or attachments")
        if self.handover_from is not None and (
            self.session_id is not None or self.meeting is not None or self.agent_id is None
        ):
            raise ValueError(
                "handover_from opens a new conversation with agent_id, without session_id or meeting"
            )
        if any(not 1 <= len(attachment) <= 80 for attachment in self.attachments):
            raise ValueError("an attachment id has 1 to 80 characters")
        return self


class ApprovalParams(SessionParams):
    request_id: str = Field(min_length=1, max_length=160)
    approved: bool
    turn_id: str | None = Field(default=None, max_length=80)
    # Which of the request's `choices` (`once`, `session`, `always`, `deny`…);
    # absent, `once` or `deny` by `approved`, as a 0.9.0 Mac answers. 256 is
    # the bound of one public choice (`interactions.pending_data`).
    choice: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def choice_agrees(self):
        # `approved:false` is what routes a refusal through the safety ledger
        # (ws.py), so a choice may never say the opposite of it.
        if self.choice is not None and (self.choice == "deny") == self.approved:
            raise HubError(
                "approval_choice_mismatch",
                f"Choice «{self.choice[:64]}» contradice approved={str(self.approved).lower()}; only «deny» rejects",
            )
        return self

    def answer(self) -> str:
        return self.choice or ("once" if self.approved else "deny")


class ClarifyParams(SessionParams):
    request_id: str = Field(min_length=1, max_length=160)
    answer: str = Field(max_length=16000)
    question_id: str | None = Field(default=None, max_length=160)


class SpeechRequest(StrictModel):
    text: str = Field(min_length=1, max_length=16000)
    # Whose voice reads it (`ready.agents`): the conversation's agent. Absent,
    # the default agent's, as a 0.9.0 Mac asks. 80 bounds what
    # `agent_not_found` echoes back, as in `SendParams`.
    agent_id: str | None = Field(default=None, min_length=1, max_length=80)


class EmptyParams(StrictModel):
    pass


class DeviceReplyParams(StrictModel):
    """A Mac answering something a remote assistant asked it.

    Either a refusal or a result, never both and never neither: "refused with a
    result" and "neither refused nor answered" are both shapes a caller would
    have to guess about, and guessing here means guessing about a picture of
    someone's screen.

    A frame is capped at 128 KB, so a screenshot cannot travel in one. Anything
    large is uploaded separately and named here by reference; that is a
    constraint of the transport, not a detail worth hiding from this contract.
    """

    request_id: str = Field(min_length=1, max_length=160)
    refusal: dict | None = None
    result: dict | None = None

    @model_validator(mode="before")
    @classmethod
    def current_envelope(cls, data):
        if isinstance(data, dict) and ("refused" in data or "code" in data):
            raise ValueError("The old refused + code shape is no longer supported")
        return data

    @model_validator(mode="after")
    def exactly_one_answer(self):
        if (self.refusal is None) == (self.result is None):
            raise ValueError("device reply needs exactly one result or refusal")
        if self.refusal is not None:
            code = self.refusal.get("code")
            if (
                not isinstance(code, str)
                or re.fullmatch(rf"[a-z0-9_]{{1,{MAX_BRIDGE_CODE_BYTES}}}", code) is None
            ):
                raise ValueError("a refusal requires its cause code")
        return self


# Sequences one track may declare missing in its closing manifest: chunks the
# Mac kept but the hub refused for good (`chunk_conflict`, a revoked device…).
# It bounds what the hub checks and stores in one closure: 1 024 is about 17
# minutes of one-second chunks, a few KB of JSON inside the 512 KiB manifest.
# A track that lost more cannot be declared: its closure is refused as
# `invalid_manifest`, which the Mac says with its code.
MAX_DECLARED_MISSING_CHUNKS = 1024


# Stretches one recording may declare its microphone muted («Silenciar»): the
# Mac's `orbit_core::microphone_mute::MAX_MUTED_SPANS`, compared in
# contracts/constants.json. About 40 bytes each, 256 fit beside the largest
# calendar event inside the 512 KiB manifest; a four hour meeting muted
# about once a minute. It does not bound how long a stretch lasts.
MAX_MUTED_SPANS = 256


class TrackManifest(StrictModel):
    track: Literal["mic_local", "remote_app"]
    # The chunks the hub holds for this track, and their frames.
    chunk_count: int = Field(ge=1, le=1000000)
    # The last sequence the capture produced, held or declared missing.
    last_sequence: int = Field(ge=0, le=1000000)
    total_frames: int = Field(ge=1, le=2**63 - 1)
    # Sequences the hub will never get, in increasing order: the hub holds
    # every other one from 0 to `last_sequence`. Absent (a Mac up to 0.10.1):
    # none, and the track must run 0..chunk_count-1 as before.
    missing_sequences: list[int] = Field(
        default_factory=list, max_length=MAX_DECLARED_MISSING_CHUNKS
    )

    @model_validator(mode="after")
    def _missing_in_order(self):
        missing = self.missing_sequences
        if any(sequence < 0 or sequence > self.last_sequence for sequence in missing) or any(
            later <= earlier for earlier, later in pairwise(missing)
        ):
            raise ValueError("missing_sequences must increase within 0..last_sequence")
        return self


class MutedSpan(StrictModel):
    """Where the microphone was muted, in ms from the recording's start."""

    start_ms: int = Field(ge=0, le=2**63 - 1)
    end_ms: int = Field(ge=0, le=2**63 - 1)

    @model_validator(mode="after")
    def _ends_after_it_starts(self):
        if self.end_ms < self.start_ms:
            raise ValueError("a muted span ends after it starts")
        return self


class RecordingManifest(StrictModel):
    tracks: list[TrackManifest] = Field(max_length=2)
    gaps: int = Field(ge=0, le=2**63 - 1)
    started_at_ms: int = Field(ge=0, le=2**63 - 1)
    finalized_at_ms: int = Field(ge=0, le=2**63 - 1)
    title: str | None = Field(default=None, max_length=MAX_RECORDING_TITLE_CHARACTERS)
    # The Mac uploads its voice calls (⌃⌥D) as recordings too
    # (`recording_kind: voice_call`); a call is not a meeting, so the hub asks
    # for no note and the meetings list leaves it out. Absent: a meeting.
    kind: Literal["meeting", "voice_call"] = "meeting"
    # The calendar event the recording was started from, so
    # the note the hub asks for at finalize has its title, invitees and series.
    # The finalize route validates it as `notes.models.EventContext`.
    event: dict | None = None
    # «Silenciar»: the stretches the Mac sent silence for on the microphone
    # track. Absent (a Mac before it): none.
    muted_spans: list[MutedSpan] = Field(default_factory=list, max_length=MAX_MUTED_SPANS)


PARAMETERS = {
    "chat.send": SendParams,
    "chat.ui.action": UiActionParams,
    "chat.observe": SessionParams,
    "chat.interrupt": InterruptParams,
    "approval.respond": ApprovalParams,
    "clarify.respond": ClarifyParams,
    "ping": EmptyParams,
    "device.reply": DeviceReplyParams,
}


def emit(name: str, data: dict, request_id: str | None = None) -> dict:
    return {"v": HUB_PROTOCOL, "id": request_id, "event": name, "data": data}
