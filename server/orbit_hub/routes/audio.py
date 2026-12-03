"""Voice transport routes."""

from fastapi import Request
from fastapi.responses import Response
from pydantic import ValidationError

from ..ai.speech import synthesize
from ..errors import HubError
from ..log import current_op, get_logger
from ..protocol import SpeechRequest
from ..transcription_failure import dictation_refusal, wav_duration_ms

logger = get_logger(__name__)


def mount(app, hub, identity, bounded_body, validate_wav):
    """Dictation and synthesis are hub services shared by all agents."""
    store, settings, agents = hub.store, hub.settings, hub.agents

    @app.post("/v1/audio/transcribe")
    async def transcribe(request: Request):
        device = identity(request)
        body = await bounded_body(request, settings.max_audio_bytes, "audio")
        validate_wav(body)
        try:
            text = await hub.transcriptions.transcribe(device, body)
        except HubError as error:
            refusal = dictation_refusal(error, wav_duration_ms(body))
            if refusal is not None:
                raise refusal from error
            # A short clip the provider refused holds no speech: no words,
            # which the Mac drops without a failure. Not a failure here
            # either: an info line with its numbers, never its audio.
            logger.info(
                "dictation_no_speech",
                extra={
                    "event": "dictation_no_speech",
                    "code": "provider_refused_short_clip",
                    "op": current_op(),
                    "device": device,
                    "numbers": {
                        "provider_status": (error.numbers or {}).get("provider_status"),
                        "duration_ms": wav_duration_ms(body),
                    },
                },
            )
            text = ""
        if not store.devices.is_active(device):
            raise HubError("revoked", "Device revoked")
        if text:
            hub.turn_inputs.mark_transcribed(device, text)
        return {"text": text}

    @app.post("/v1/audio/speech")
    async def speech(request: Request):
        device = identity(request)
        # 128 KiB holds every valid request: 16,000 characters of text encode,
        # in the Mac's JSON (control characters as \u00XX), to at most 96,011
        # bytes (computed 2026-10-21); an agent id of at most 80 characters
        # adds under 1 KiB. It protects the hub from reading an unbounded
        # body before validating it; it does not limit the clip.
        try:
            payload = SpeechRequest.model_validate_json(
                await bounded_body(request, 128 * 1024, "audio")
            )
        except ValidationError as exc:
            raise HubError("invalid_request", "Invalid synthesis text") from exc
        agent = agents.default if payload.agent_id is None else agents.get(payload.agent_id)
        agent_id = agent.id
        try:
            voice = hub.ai.voice(agent_id, agent.name)
        except HubError as refusal:
            if refusal.code != "speech_not_configured" or hub.speech is None:
                raise
            audio = await hub.speech.synthesize(payload.text)
        else:
            audio = await synthesize(voice, payload.text)
        if not store.devices.is_active(device):
            raise HubError("revoked", "Device revoked")
        return Response(
            content=audio.body,
            media_type=audio.mime_type,
            headers={"X-Orbit-Speech-Kind": "clip", "X-Orbit-Speech-Provider": audio.provider},
        )
