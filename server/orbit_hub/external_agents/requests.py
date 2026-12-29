"""What every agents-v1 request carries, read the same way by all its routes."""

from pydantic import ValidationError

from ..errors import HubError
from ..http_boundary import bounded_body
from . import identity
from .protocol import BODY_BYTES, KEY


async def body(request, parse):
    raw = await bounded_body(request, BODY_BYTES, "agent_request")
    try:
        return parse(raw)
    except (ValidationError, UnicodeError):
        raise HubError(
            "invalid_agent_body", "The JSON body violates the agents-v1 contract", 422
        ) from None


def credential(request):
    header = request.headers.get("authorization", "")
    return identity.credential(header[7:] if header.startswith("Bearer ") else "")


def idempotency_key(request):
    key = request.headers.get("idempotency-key", "")
    if KEY.fullmatch(key) is None:
        raise HubError("idempotency_key_invalid", "Idempotency-Key must be a lowercase UUID", 422)
    return key
