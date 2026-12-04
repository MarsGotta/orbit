"""Authenticated provider validation and independent function choices."""

import asyncio
import re

from fastapi import Request
from pydantic import TypeAdapter, ValidationError

from ..errors import HubError
from ..log import in_store
from .discovery import discover
from .types import ANTHROPIC_URL, OPENROUTER_URL, Choice, Provider, Voice, VoiceChoice, VoiceId

# 64 provider records bounds the encrypted settings document and settings UI;
# independent of the per-provider model count and inference concurrency.
MAX_PROVIDERS = 64
# Credentials escaped in JSON, plus a cloud catalog and manual corrections.
MAX_SETTINGS_BYTES = 1024 * 1024


def refuse_busy(lock):
    if lock.locked():
        raise HubError(
            "ai_settings_busy",
            "An AI check is already in progress; wait for it to finish",
            http_status=429,
            numbers={"in_flight": 1},
        )


def refuse_provider(provider_id, provider):
    """What is refused before any provider is contacted."""
    if re.fullmatch(r"[a-z0-9-]{1,64}", provider_id) is None or provider_id in (
        "hub",
        "operator",
    ):
        raise HubError("ai_provider_invalid", "Invalid provider identifier")
    if (provider.kind == "openrouter") != (provider_id == "openrouter"):
        raise HubError("ai_provider_invalid", "OpenRouter uses its own provider registry")
    if provider.kind == "openrouter" and provider.base_url != OPENROUTER_URL:
        raise HubError("ai_provider_invalid", "The OpenRouter URL cannot be changed")
    if (provider.kind == "anthropic") != (provider_id == "anthropic"):
        raise HubError("ai_provider_invalid", "Anthropic uses its own provider registry")
    if provider.kind == "anthropic":
        if provider.base_url != ANTHROPIC_URL:
            raise HubError("ai_provider_invalid", "The Anthropic URL cannot be changed")
        if provider.models is not None:
            raise HubError(
                "ai_anthropic_models_managed", "Anthropic models come from its catalogue"
            )
    if provider.kind == "api" and not provider.models:
        # Refused before the catalogue is read: an API is never probed, so
        # its models are only the ones the person names.
        raise HubError(
            "ai_models_missing",
            "Name the models you use from this API and what each one does",
            numbers={"count": 0},
        )


def saved_models(provider, detected):
    """The models stored for `provider`: those named for an `api` provider;
    otherwise those discovered, or their corrected capabilities."""
    if provider.models is None:
        return detected
    models = [m.model_dump() for m in provider.models]
    if provider.kind == "api":
        check_named(models, detected)
    elif {m["id"] for m in models} != {m["id"] for m in detected}:
        raise HubError("ai_models_invalid", "Correct only the models returned by the provider")
    return models


def check_named(named, catalogue):
    """An `api` provider's named models must all be in its catalogue."""
    ids = [model["id"] for model in named]
    listed = {model["id"] for model in catalogue}
    unlisted = [model for model in dict.fromkeys(ids) if model not in listed]
    if unlisted:
        shown = ", ".join(unlisted[:3]) + (
            f" and {len(unlisted) - 3} more" if len(unlisted) > 3 else ""
        )
        raise HubError(
            "ai_models_invalid",
            f"{len(unlisted)} of the {len(ids)} models named are not in its catalogue: {shown}",
            numbers={"count": len(unlisted), "named": len(ids), "catalogue": len(listed)},
        )


def mount(app, registry, identity, bounded_body, executor, changed=lambda: None):
    lock = asyncio.Lock()

    async def payload(request, model, maximum=MAX_SETTINGS_BYTES):
        try:
            return model.model_validate_json(await bounded_body(request, maximum))
        except ValidationError:
            raise HubError(
                "ai_settings_invalid",
                "Check the provider name, URL, models and key",
            ) from None

    def active(device):
        if not registry.store.devices.is_active(device):
            raise HubError("revoked", "Device revoked")

    @app.get("/v1/settings/ai")
    async def read(request: Request):
        identity(request)
        return await in_store(executor, registry.public)

    @app.put("/v1/settings/ai/providers/{provider_id}")
    async def save(provider_id: str, request: Request):
        device = identity(request)
        provider = await payload(request, Provider)
        refuse_provider(provider_id, provider)
        refuse_busy(lock)
        async with lock:
            active(device)
            previous = await in_store(executor, registry.read)
            records = previous["providers"]
            if provider_id not in records and len(records) >= MAX_PROVIDERS:
                raise HubError(
                    "ai_providers_full",
                    f"There are {len(records)} providers; the maximum is {MAX_PROVIDERS}",
                    numbers={"count": len(records), "max_count": MAX_PROVIDERS},
                )
            previous_provider = records.get(provider_id, {})
            # A paired Mac cannot redirect a hub-only credential to a new URL.
            # Preserving a key requires the same validated destination.
            kept = (
                previous_provider.get("api_key")
                if previous_provider.get("base_url") == provider.base_url
                else None
            )
            key = provider.api_key or kept
            if provider.kind == "openrouter" and not key:
                raise HubError("ai_key_missing", "Enter the OpenRouter key")
            if provider.kind == "anthropic" and not key:
                raise HubError("ai_key_missing", "Enter the Anthropic key")
            models = saved_models(provider, await discover(provider, key))
            active(device)
            await in_store(executor, registry.save_provider, provider_id, provider, models, key)
            changed()
            return await in_store(executor, registry.public)

    @app.put("/v1/settings/ai/functions/{function}")
    async def choose(function: str, request: Request):
        device = identity(request)
        choice = await payload(request, Choice)
        refuse_busy(lock)
        async with lock:
            active(device)
            await in_store(executor, registry.choose, function, choice)
            changed()
            return await in_store(executor, registry.public)

    mount_voices(app, registry, identity, executor, changed, lock, payload, active)


def mount_voices(app, registry, identity, executor, changed, lock, payload, active):
    @app.put("/v1/settings/ai/voices/{voice_id}")
    async def save_voice(voice_id: str, request: Request):
        device = identity(request)
        try:
            TypeAdapter(VoiceId).validate_python(voice_id)
        except ValidationError:
            raise HubError(
                "ai_voice_invalid", "Voice ID must have 1–64 lowercase letters, digits or dashes"
            ) from None
        # The longest identifiers and model escaped as JSON fit within 4 KiB.
        # This limits the settings request, independent of synthesis.
        voice = await payload(request, Voice, 4096)
        refuse_busy(lock)
        async with lock:
            active(device)
            await in_store(executor, registry.save_voice, voice_id, voice)
            changed()
            return await in_store(executor, registry.public)

    @app.put("/v1/settings/ai/default-voice")
    async def choose_voice(request: Request):
        device = identity(request)
        # One 64-character voice ID or null, plus its JSON envelope.
        choice = await payload(request, VoiceChoice, 1024)
        refuse_busy(lock)
        async with lock:
            active(device)
            await in_store(executor, registry.choose_default_voice, choice.voice_id)
            changed()
            return await in_store(executor, registry.public)
