"""Orbit's provider transport and the Mac's clip response."""

import json

import httpx
import pytest
from conftest import device
from support_app import client

from orbit_hub.ai.speech import synthesize
from orbit_hub.assistant.speech import MAX_SPEECH_CLIP_BYTES, SpeechClip
from orbit_hub.protocol import HubError

VOICE = {
    "base_url": "https://voice.example.test/v1",
    "model": "fixture-model",
    "voice": "fixture-voice",
    "api_key": "synthetic-token-only",
}
ORIGINAL_ASYNC_CLIENT = httpx.AsyncClient


def install_http(monkeypatch, reply):
    monkeypatch.setattr(
        "orbit_hub.ai.speech.httpx.AsyncClient",
        lambda **kwargs: ORIGINAL_ASYNC_CLIENT(transport=httpx.MockTransport(reply), **kwargs),
    )


@pytest.mark.parametrize(
    ("mime_type", "audio"),
    [
        ("audio/mpeg", b"synthetic-mp3"),
        ("audio/wav", b"RIFFsynthetic-wave"),
    ],
)
async def test_named_voice_returns_the_provider_clip(monkeypatch, mime_type, audio):
    requests = []

    def reply(request):
        requests.append(request)
        return httpx.Response(200, content=audio, headers={"content-type": mime_type})

    install_http(monkeypatch, reply)
    result = await synthesize(VOICE, "frase sintética")
    assert result == SpeechClip(mime_type, VOICE["model"], audio)
    [request] = requests
    assert request.url.path == "/v1/audio/speech"
    assert request.headers["authorization"] == "Bearer synthetic-token-only"
    assert json.loads(request.content) == {
        "model": VOICE["model"],
        "voice": VOICE["voice"],
        "input": "frase sintética",
        "response_format": "mp3",
    }


async def test_unavailable_speech_and_oversized_clip_are_typed(monkeypatch):
    install_http(monkeypatch, lambda _: httpx.Response(503, json={"error": "private body"}))
    with pytest.raises(HubError) as error:
        await synthesize(VOICE, "frase")
    assert error.value.code == "speech_http_error"
    assert error.value.numbers == {"provider_status": 503}
    assert "private body" not in str(error.value)
    oversized = b"x" * (MAX_SPEECH_CLIP_BYTES + 1)
    install_http(
        monkeypatch,
        lambda _: httpx.Response(200, content=oversized, headers={"content-type": "audio/mp4"}),
    )
    with pytest.raises(HubError) as error:
        await synthesize(VOICE, "frase")
    assert error.value.code == "speech_too_large"
    assert error.value.numbers == {"bytes": len(oversized), "max_bytes": MAX_SPEECH_CLIP_BYTES}


@pytest.mark.parametrize("mime_type", ["audio/mpeg", "audio/wav"])
def test_route_preserves_clip_headers_and_bytes(environment, mime_type):
    settings, store, _ = environment
    audio = b"synthetic-clip"

    class ClipAdapter:
        async def synthesize(self, _text):
            return SpeechClip(mime_type, "synthetic-route", audio)

    headers = {"Authorization": "Bearer " + device(store)["token"]}
    with client((settings, store, ClipAdapter())) as http:
        response = http.post("/v1/audio/speech", headers=headers, json={"text": "frase"})
    assert response.status_code == 200
    assert response.content == audio
    assert response.headers["content-type"] == mime_type
    assert response.headers["X-Orbit-Speech-Kind"] == "clip"
    assert response.headers["X-Orbit-Speech-Provider"] == "synthetic-route"
