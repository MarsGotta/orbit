"""Describe the existing operator configuration without changing its consumers."""

from urllib.parse import urlsplit

from ..assistant.backend import Models
from .privacy import combine, describe_privacy, sentence


def endpoint_privacy(function, url, model):
    provider = {"kind": "local", "base_url": url, "name": urlsplit(url).netloc}
    return describe_privacy(function, provider, model)


def describe(registry, function):
    settings = registry.settings
    if function == "meeting_transcription":
        # The hub's transcriber is the operator's `[meeting_transcription]`,
        # read by the name the operator gave it. Choosing it explicitly is
        # still `hub`/`whisper` on the wire (`Registry.hub_provider`).
        transcription = settings.meeting_transcription
        return (
            "operator",
            transcription.model,
            endpoint_privacy(function, transcription.endpoint, transcription.model),
        )
    if function in ("meeting_notes", "vault"):
        if settings.processing is not None:
            return (
                "operator",
                settings.processing.model,
                endpoint_privacy(function, settings.processing.endpoint, settings.processing.model),
            )
        return unconfigured()
    if function == "listening":
        transcription = settings.meeting_transcription
        return (
            "operator",
            transcription.model,
            endpoint_privacy(function, transcription.endpoint, transcription.model),
        )
    agents, _ = settings.agent_configurations()
    descriptions = [
        (a.settings.model, endpoint_privacy(function, a.settings.base_url, a.settings.model))
        for a in agents
        if a.answers.models is Models.HUB and a.settings.provider == "openai"
    ]
    if not descriptions:
        return unconfigured()
    return (
        "operator",
        " · ".join(dict.fromkeys(d[0] for d in descriptions)),
        combine(d[1] for d in descriptions),
    )


def unconfigured():
    return "operator", "No model configured", sentence("unconfigured")
