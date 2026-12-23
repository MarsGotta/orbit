"""A voice note's audio: a Mac sends it once, any of the person's Macs reads it.

The note is named by its message's `client_id` (`storage/voice_notes.py`).
Agents never reach these routes: only a paired device's credential opens them.
"""

import hashlib
import re

from fastapi import Request
from fastapi.responses import Response

from ..errors import HubError
from ..identifiers import canonical_uuid
from ..log import current_op, get_logger, in_store

logger = get_logger(__name__)


def _note_id(note_id: str) -> str:
    try:
        return canonical_uuid(note_id)
    except ValueError as exc:
        raise HubError("invalid_voice_note", "Invalid voice note ID") from exc


def mount(app, store, identity, bounded_body, validate_wav, settings, store_executor):
    @app.put("/v1/voice-notes/{message_id}")
    async def put_voice_note(message_id: str, request: Request):
        device = identity(request)
        message_id = _note_id(message_id)
        digest = request.headers.get("x-orbit-sha256", "")
        if request.headers.get("content-type") != "audio/wav" or not re.fullmatch(
            r"[a-f0-9]{64}", digest
        ):
            raise HubError("invalid_voice_note", "audio/wav and X-Orbit-SHA256 are required")
        # The hub's ceiling for one WAV it takes whole (`max_audio_bytes`).
        body = await bounded_body(request, settings.max_audio_bytes, "audio")
        try:
            if not store.devices.is_active(device):
                raise HubError("revoked", "Device revoked")
            reply, stored = await in_store(
                store_executor, _checked_put, store, validate_wav, device, message_id, digest, body
            )
        except HubError as refusal:
            _logged(device, len(body), refusal.code)
            raise
        _logged(device, len(body), "stored" if stored else "unchanged")
        return reply

    @app.get("/v1/voice-notes/{message_id}")
    async def get_voice_note(message_id: str, request: Request):
        device = identity(request)
        message_id = _note_id(message_id)
        body, digest = await in_store(store_executor, store.voice_notes.read, message_id)
        if not store.devices.is_active(device):
            raise HubError("revoked", "Device revoked")
        return Response(content=body, media_type="audio/wav", headers={"X-Orbit-SHA256": digest})


def _checked_put(store, validate_wav, device, message_id, digest, body):
    """The hash first: bytes cut or changed on the way are that, not a bad WAV."""
    if hashlib.sha256(body).hexdigest() != digest:
        raise HubError("hash_mismatch", "The hash does not match received bytes")
    validate_wav(body)
    return store.voice_notes.put(device, message_id, digest, body)


def _logged(device: str, size: int, result: str) -> None:
    """One line per upload: its size and what became of it, never its note."""
    logger.info(
        "voice_note_upload",
        extra={
            "event": "voice_note_upload",
            "code": result,
            "op": current_op(),
            "device": device,
            "numbers": {"bytes": size},
        },
    )
