"""Resolve app overrides at request boundaries; operator defaults stay intact."""

from contextlib import asynccontextmanager

from pydantic import SecretStr

from ..assistant.backend import Models
from ..meeting_transcription import MeetingTranscriber
from ..processing import ProcessingClient, ProcessingConfiguration, ProcessingError
from .discovery import api_root


def transcriber(provider, configuration, **options):
    return MeetingTranscriber(
        {
            "endpoint": api_root(provider["base_url"]).removesuffix("/v1"),
            "model": provider["model"],
            "language": configuration.language,
        },
        credential=provider.get("api_key"),
        **options,
    )


class FunctionProcessing:
    def __init__(self, registry, fallback, function="meeting_notes"):
        self.registry, self.fallback = registry, fallback
        self.function = function

    @property
    def configured(self):
        return self.fallback is not None or self.registry.selected(self.function) is not None

    @property
    def configuration(self):
        return self.resolve_configuration(self.registry.selected(self.function))

    def resolve_configuration(self, selected):
        base = self.fallback.configuration if self.fallback else None
        if selected is None:
            if base is None:
                raise ProcessingError("processing_not_configured")
            return base
        fields = {
            "endpoint": api_root(selected["base_url"]) + "/chat/completions",
            "model": selected["model"],
        }
        if selected["kind"] == "anthropic":
            # Keep the measured Anthropic request shape when an operator's
            # local model uses chat_template_kwargs to set reasoning.
            fields["reasoning"] = "provider_default"
        if base is not None:
            return base.model_copy(update=fields)
        return ProcessingConfiguration(
            **fields, credential_file=None, allow_insecure_localhost=True
        )

    @asynccontextmanager
    async def session(self):
        # Pin once for the whole note, including all map/reduce parts. A save
        # changes the next note, never the destination halfway through one.
        selected = self.registry.selected(self.function)
        if selected is None:
            if self.fallback is None:
                raise ProcessingError("processing_not_configured")
            yield self.fallback
            return
        client = ProcessingClient(
            self.resolve_configuration(selected),
            credential=SecretStr(selected.get("api_key") or ""),
            provider_kind=selected["kind"],
        )
        try:
            yield client
        finally:
            await client.close()

    async def complete_json(self, **kwargs):
        async with self.session() as client:
            return await client.complete_json(**kwargs)

    async def close(self):
        if self.fallback is not None:
            await self.fallback.close()


def assistant_model(registry, settings, agent_id):
    """None asks the generic assistant to use its original configured model."""
    selected = registry.agent_model(agent_id, settings)
    if selected is None:
        return None
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    return OpenAIChatModel(
        selected["model"],
        provider=OpenAIProvider(
            base_url=api_root(selected["base_url"]),
            api_key=selected.get("api_key") or "orbit-no-key",
        ),
    )


def wire_agents(hub):
    for agent in hub.agents.by_id.values():
        if agent.answers.models is Models.HUB and hasattr(agent.backend, "model_choice"):
            agent.backend.model_choice = lambda agent=agent: assistant_model(
                hub.ai, agent.settings, agent.id
            )
