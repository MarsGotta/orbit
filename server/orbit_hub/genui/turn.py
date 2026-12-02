"""Carry the admitted turn to an API tool call or a turn-scoped Claude MCP process."""

from contextvars import ContextVar
from dataclasses import dataclass
from secrets import token_urlsafe
from time import monotonic

# A turn can run longer than this and can still answer in text. Ten minutes
# gives the provider time for several model requests and local tool calls,
# while limiting the value of a copied credential even on a stalled turn.
UI_TURN_TTL_SECONDS = 600


@dataclass(frozen=True, repr=False)
class TurnGrant:
    agent_id: str
    scope: dict[str, str]
    deadline: float
    user_message_id: int

    @classmethod
    def issue(cls, agent_id, device_id, session_id, turn_id, user_message_id):
        return cls(
            agent_id,
            {
                "device_id": device_id,
                "session_id": session_id,
                "turn_id": turn_id,
                "capability": token_urlsafe(32),
            },
            monotonic() + UI_TURN_TTL_SECONDS,
            user_message_id,
        )


# The agent integrations start tasks from the prompt call. Each new task takes
# its own context, even when two turns share the same pydantic-ai MCP client.
current_grant: ContextVar[TurnGrant | None] = ContextVar("chat_ui_turn", default=None)
