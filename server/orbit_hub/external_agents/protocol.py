"""The public agents-v1 wire types and limits."""

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from ..errors import HubError

VERSION = "agents-v1"
EVENTS_READ = "events:read"
MESSAGES_WRITE = "messages:write"
PERMISSIONS = (EVENTS_READ, MESSAGES_WRITE)
# Bounds request parsing memory. 256 KiB fits a 32,000-character answer even
# if every character takes six JSON bytes, with room for its envelope.
BODY_BYTES = 256 * 1024
# A response shares the same memory budget, including its cursor and envelope.
PAGE_BYTES = 256 * 1024
# One busy installation gets at most eight events per response, so decoding and
# dispatch are bounded even for tiny cancellations.
PAGE_EVENTS = 8
# Limit a parked HTTP request to 25 seconds, below common proxy idle limits.
WAIT_SECONDS = 25
# Sixty-four open turns bound the unclaimed mailbox to 16 MiB per installation
# while allowing parallel conversations. TurnSender still gates each conversation.
OPEN_TURNS = 64
# A day lets a stopped consumer recover recent events and receipts; unclosed
# turns are kept until resolved. This does not limit conversation history.
RETENTION_SECONDS = 24 * 60 * 60
# Limit durable progress receipts per turn. Even at one update a second this
# allows over an hour of progress, with the final message and finish reserved.
PROGRESS_WRITES = 4096
# One text update fits existing Mac frames and a 256 KiB request even escaped.
TEXT_CHARS = 32_000
# Sequences fit SQLite's signed 64-bit integer representation.
MAX_SEQUENCE = (1 << 63) - 1
# One diagnostic label fits in the Mac's existing error notice.
CAUSE = re.compile(r"[a-z][a-z0-9_]{0,63}")
# Request keys are RFC 4122 UUIDs, bounded before they are stored or compared.
KEY = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
# 32 random bytes, or a SHA-256 MAC, in unpadded URL-safe base64.
OPAQUE = re.compile(r"[A-Za-z0-9_-]{43}")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Claim(Strict):
    pass


class Text(Strict):
    text: str

    @field_validator("text")
    @classmethod
    def bounded_text(cls, value):
        if len(value) > TEXT_CHARS:
            raise HubError(
                "text_too_large",
                "Agent text exceeds the character limit",
                413,
                {"characters": len(value), "max_characters": TEXT_CHARS},
            )
        # Unpaired JSON surrogates do not encode to the hub's UTF-8 storage.
        value.encode()
        return value


class Progress(Text):
    type: Literal["text.progress"]
    seq: int = Field(ge=1, le=MAX_SEQUENCE)
    grant: str


class Message(Text):
    type: Literal["message"]
    grant: str


class Finished(Strict):
    type: Literal["turn.finished"]
    status: Literal["completed", "failed", "cancelled", "uncertain"]
    cause: str | None = None
    grant: str


Output = Progress | Message | Finished
OUTPUT = TypeAdapter(Annotated[Output, Field(discriminator="type")])
