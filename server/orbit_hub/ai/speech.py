"""Synthesize a named Orbit voice through its OpenAI-compatible provider."""

import httpx

from ..assistant.speech import MAX_SPEECH_CLIP_BYTES, SpeechClip
from ..errors import HubError
from ..log import report
from .discovery import api_root

# Keep the existing per-read 180 s and 10 s connection budgets for one clip.
# These do not limit audio size or the duration of a call.
SPEECH_TIMEOUT_SECONDS = 180
SPEECH_CONNECT_TIMEOUT_SECONDS = 10


async def synthesize(voice, text: str) -> SpeechClip:
    base_url = api_root(voice["base_url"])
    headers = {"Authorization": "Bearer " + voice["api_key"]} if voice["api_key"] else {}
    try:
        async with (
            httpx.AsyncClient(
                timeout=httpx.Timeout(
                    SPEECH_TIMEOUT_SECONDS, connect=SPEECH_CONNECT_TIMEOUT_SECONDS
                ),
                follow_redirects=False,
                trust_env=False,
            ) as client,
            client.stream(
                "POST",
                base_url + "/audio/speech",
                headers=headers,
                json={
                    "model": voice["model"],
                    "voice": voice["voice"],
                    "input": text,
                    "response_format": "mp3",
                },
            ) as response,
        ):
            mime_type, body = await _clip(base_url, response)
    except HubError as refusal:
        report(event="orbit_speech_failed", code=refusal.code, numbers=refusal.numbers)
        raise
    except httpx.TimeoutException as exc:
        report(event="orbit_speech_failed", code="speech_timeout")
        connecting = isinstance(exc, httpx.ConnectTimeout)
        seconds = SPEECH_CONNECT_TIMEOUT_SECONDS if connecting else SPEECH_TIMEOUT_SECONDS
        raise HubError(
            "speech_timeout",
            f"The speech service ({base_url}) did not {('accept the connection' if connecting else 'respond')} within {seconds * 1000} ms",
            http_status=504,
            numbers={"timeout_ms": seconds * 1000},
        ) from exc
    except httpx.HTTPError as exc:
        report(event="orbit_speech_failed", code="speech_unreachable")
        raise HubError(
            "speech_unreachable",
            f"Could not connect to the speech service ({base_url})",
            http_status=503,
        ) from exc
    if not body:
        raise HubError(
            "speech_empty", "The speech service delivered an empty clip", http_status=502
        )
    # The Mac shows where a clip came from: the speech model, as printable ASCII.
    provider = "".join(c if " " <= c <= "~" else "?" for c in voice["model"])[:128]
    return SpeechClip(mime_type, provider, bytes(body))


async def _clip(base_url: str, response: httpx.Response) -> tuple[str, bytearray]:
    """The audio's type and bytes, refused by status, type or size as they stream."""
    if response.status_code != 200:
        raise HubError(
            "speech_http_error",
            f"The speech service ({base_url}) returned HTTP {response.status_code}",
            http_status=502,
            numbers={"provider_status": response.status_code},
        )
    mime_type = response.headers.get("content-type", "").split(";")[0].strip()
    if not mime_type.startswith("audio/") or len(mime_type) > 128:
        raise HubError(
            "speech_not_audio",
            f"The speech service ({base_url}) did not return audio",
            http_status=502,
        )
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(chunk) > MAX_SPEECH_CLIP_BYTES - len(body):
            raise HubError(
                "speech_too_large",
                "The speech clip exceeds the 4 MiB limit",
                numbers={"bytes": len(body) + len(chunk), "max_bytes": MAX_SPEECH_CLIP_BYTES},
            )
        body.extend(chunk)
    return mime_type, body
