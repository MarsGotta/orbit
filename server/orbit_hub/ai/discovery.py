"""Bounded discovery with invented text and silence, never user material."""

import asyncio
import io
import json
import wave

import httpx

from ..errors import HubError
from ..log import report
from .types import MAI, MAX_CLOUD_MODELS, MAX_LOCAL_MODELS

# One complete save, including every model probe. Fits inside the Mac's 90 s
# settings request budget. Per-request timeouts alone allow a drip-fed catalog
# or many slow models to keep settings waiting indefinitely.
PROBE_TIMEOUT_SECONDS = 20
# Catalog/probe responses only: 2 MiB holds a cloud catalog of 2048 model IDs
# and metadata; this does not limit generated text, speech or meeting audio.
MAX_DISCOVERY_BYTES = 2 * 1024 * 1024
# Anthropic rejects /models without this version. Chat completions use the
# separate OpenAI-compatible protocol and do not need this header.
ANTHROPIC_VERSION = "2023-06-01"
# The API's maximum page size minimizes requests within the discovery deadline.
# MAX_CLOUD_MODELS separately bounds the combined catalogue and saved models.
ANTHROPIC_PAGE_SIZE = 1000


def validation_audio():
    """A quarter second of invented silence; no person's audio validates a key."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(8000))
    return buffer.getvalue()


def api_root(url):
    return url.rstrip("/") if url.rstrip("/").endswith("/v1") else url.rstrip("/") + "/v1"


def refusal(code, message, **numbers):
    return HubError(code, message, http_status=502, numbers=numbers or None)


async def request(client, method, path, **kwargs):
    async with client.stream(method, path, **kwargs) as response:
        if response.status_code in (401, 403):
            raise refusal(
                "ai_key_invalid",
                "The provider rejected the key",
                provider_status=response.status_code,
            )
        if response.status_code in (402, 429) or response.status_code >= 500:
            raise refusal(
                "ai_provider_http_error",
                f"The provider returned HTTP {response.status_code}; comprueba su saldo, cuota o disponibilidad",
                provider_status=response.status_code,
            )
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > MAX_DISCOVERY_BYTES:
                raise refusal(
                    "ai_response_too_large",
                    "The provider response exceeds the limit",
                    bytes=len(body),
                    max_bytes=MAX_DISCOVERY_BYTES,
                )
        return response.status_code, bytes(body), response.headers


async def discover(provider, key):
    headers = {"Authorization": "Bearer " + key} if key else {}
    try:
        async with (
            asyncio.timeout(PROBE_TIMEOUT_SECONDS),
            httpx.AsyncClient(
                base_url=api_root(provider.base_url) + "/",
                headers=headers,
                timeout=PROBE_TIMEOUT_SECONDS,
                follow_redirects=False,
                trust_env=False,
            ) as client,
        ):
            return await catalog(client, provider.kind)
    except HubError as error:
        failure = error
    except (TimeoutError, httpx.TimeoutException):
        failure = refusal(
            "ai_provider_timeout",
            f"The provider did not finish verification within {int(PROBE_TIMEOUT_SECONDS * 1000)} ms",
            timeout_ms=int(PROBE_TIMEOUT_SECONDS * 1000),
        )
    except httpx.HTTPError:
        failure = refusal(
            "ai_provider_unreachable", "Could not connect to the provider; check its URL"
        )
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        failure = refusal("ai_invalid_catalog", "The provider returned an invalid model catalogue")
    report("ai_discovery_failed", failure.code, numbers=failure.numbers, exc_info=False)
    raise failure from None


async def catalog(client, kind):
    if kind == "anthropic":
        return await anthropic_catalog(client)
    _, entries = await model_page(client)
    check_catalog_size(len(entries), MAX_LOCAL_MODELS if kind == "local" else MAX_CLOUD_MODELS)
    models = []
    for entry in entries:
        model = model_id(entry)
        if kind == "local":
            capabilities = await probe(client, model)
        elif kind == "openrouter":
            capabilities = cloud_capabilities(entry)
        else:
            # An `api` provider's models do what the person says they do.
            capabilities = []
        models.append({"id": model, "capabilities": capabilities})
    if kind == "openrouter":
        # /models is public: validate the credential with the existing MAI
        # silence probe; no free-text error from a provider reaches a caller.
        from ..meeting_transcription import MeetingTranscriptionConfiguration
        from ..openrouter_transcription import OpenRouterTranscriber

        config = MeetingTranscriptionConfiguration(endpoint="http://localhost", model="whisper")
        await OpenRouterTranscriber(
            client.headers["Authorization"][7:], config, timeout=PROBE_TIMEOUT_SECONDS
        ).transcribe(validation_audio())
        if not any(m["id"] == MAI for m in models):
            models.append({"id": MAI, "capabilities": ["transcription", "word_timestamps"]})
    return models


def model_id(entry):
    model = entry["id"]
    if not isinstance(model, str) or not 1 <= len(model) <= 256:
        raise ValueError("Invalid model ID")
    return model


async def model_page(client, **options):
    status, body, _ = await request(client, "GET", "models", **options)
    if status != 200:
        raise refusal(
            "ai_provider_http_error",
            f"The catalogue returned HTTP {status}",
            provider_status=status,
        )
    document = json.loads(body)
    entries = document["data"]
    if not isinstance(entries, list):
        raise TypeError("Catalog must be a list")
    return document, entries


def check_catalog_size(count, maximum):
    if not 1 <= count <= maximum:
        raise refusal(
            "ai_catalog_size",
            f"The catalogue has {count} models; it must have between 1 and {maximum}",
            count=count,
            max_count=maximum,
        )


async def anthropic_catalog(client):
    models, seen_cursors = [], set()
    count = 0
    params = {"limit": ANTHROPIC_PAGE_SIZE}
    headers = {"anthropic-version": ANTHROPIC_VERSION}
    while True:
        document, page = await model_page(client, params=params, headers=headers)
        count += len(page)
        check_catalog_size(count, MAX_CLOUD_MODELS)
        # Retain model IDs and capabilities so only one page of metadata is
        # needed at a time, independently of the size of the full catalogue.
        for entry in page:
            if entry.get("lifecycle") != "retired":
                structured = (entry.get("capabilities") or {}).get("structured_outputs") or {}
                capabilities = ["text"] if structured.get("supported") is True else []
                models.append({"id": model_id(entry), "capabilities": capabilities})
        if document["has_more"] is False:
            check_catalog_size(len(models), MAX_CLOUD_MODELS)
            return models
        cursor = document["last_id"]
        if (
            document["has_more"] is not True
            or not page
            or not isinstance(cursor, str)
            or not 1 <= len(cursor) <= 256
            or cursor in seen_cursors
            or cursor != model_id(page[-1])
        ):
            raise refusal(
                "ai_invalid_catalog", "The Anthropic catalogue did not advance to the next page"
            )
        seen_cursors.add(cursor)
        params["after_id"] = cursor


def cloud_capabilities(entry):
    if entry["id"] == MAI:
        return ["transcription", "word_timestamps"]
    architecture = entry.get("architecture", {})
    output = architecture.get("output_modalities", ["text"])
    if "text" not in output:
        return []
    return ["text", "tools"] if "tools" in entry.get("supported_parameters", []) else ["text"]


async def probe_text(client, model):
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply OK."}],
        "max_tokens": 16,
    }
    capabilities = []
    status, body, _ = await request(client, "POST", "chat/completions", json=payload)
    if status != 200 or not isinstance(json.loads(body).get("choices"), list):
        return capabilities
    capabilities.append("text")
    payload.update(
        {
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "orbit_probe",
                        "description": "A synthetic capability probe",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
            "tool_choice": {"type": "function", "function": {"name": "orbit_probe"}},
        }
    )
    status, body, _ = await request(client, "POST", "chat/completions", json=payload)
    if status == 200:
        choices = json.loads(body).get("choices", [])
        if choices and choices[0].get("message", {}).get("tool_calls"):
            capabilities.append("tools")
    return capabilities


async def probe(client, model):
    capabilities = await probe_text(client, model)
    status, body, _ = await request(
        client,
        "POST",
        "audio/transcriptions",
        data={
            "model": model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": "word",
        },
        files={"file": ("silence.wav", validation_audio(), "audio/wav")},
    )
    if status == 200:
        result = json.loads(body)
        if isinstance(result.get("text"), str):
            capabilities.append("transcription")
            if isinstance(result.get("words"), list) and result["words"]:
                from ..meeting_transcription import timed_words

                timed_words(result["words"])
                capabilities.append("word_timestamps")
    status, body, headers = await request(
        client,
        "POST",
        "audio/speech",
        json={
            "model": model,
            "input": "Hola",
            "voice": "alloy",
            "response_format": "mp3",
        },
    )
    if status == 200 and body and headers.get("content-type", "").startswith("audio/"):
        capabilities.append("speech")
    return capabilities
