"""Write-only credentials and bounded, typed AI settings inputs."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..errors import HubError
from ..urls import protected_url

Capability = Literal["text", "transcription", "word_timestamps", "speech", "tools"]
FUNCTIONS = {
    "meeting_transcription": "word_timestamps",
    "listening": "transcription",
    "meeting_notes": "text",
    "vault": "text",
    "assistants": "tools",
}
# Local catalogs are probed, four requests per model. 32 bounds the work;
# cloud catalogs use metadata instead, and an `api` provider's catalogue is only
# read to check the models the person names: a paid API is never sent test
# requests. 2048 bounds the catalogue read and the models stored for one
# provider. Neither limits inference requests.
MAX_LOCAL_MODELS = 32
MAX_CLOUD_MODELS = 2048
OPENROUTER_URL = "https://openrouter.ai/api/v1"
ANTHROPIC_URL = "https://api.anthropic.com/v1"
MAI = "microsoft/mai-transcribe-2"
# Settings label, URL and encrypted key allocation. Provider keys are normally
# under 200 characters; 4096 leaves margin. These do not limit inference.
# UI copies are compared by contracts/constants.json.
MAX_AI_PROVIDER_NAME_CHARS = 80
MAX_AI_PROVIDER_URL_CHARS = 2048
MAX_AI_PROVIDER_KEY_CHARS = 4096


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Model(Input):
    id: str = Field(min_length=1, max_length=256)
    capabilities: list[Capability] = Field(max_length=5)


class Provider(Input):
    name: str = Field(min_length=1, max_length=MAX_AI_PROVIDER_NAME_CHARS)
    # `local`: a server whose models are probed; `openrouter`: OpenRouter, at
    # its own URL; `api`: any OpenAI-compatible API, whose models are named;
    # `anthropic`: Anthropic, with its versioned catalogue and fixed URL.
    kind: Literal["local", "openrouter", "api", "anthropic"]
    base_url: str = Field(min_length=1, max_length=MAX_AI_PROVIDER_URL_CHARS)
    api_key: str | None = Field(
        default=None, min_length=1, max_length=MAX_AI_PROVIDER_KEY_CHARS, repr=False
    )
    models: list[Model] | None = Field(default=None, max_length=MAX_CLOUD_MODELS)

    @field_validator("base_url")
    @classmethod
    def url(cls, value):
        protected_url(value, allow_insecure_localhost=True)
        return value.rstrip("/")

    @field_validator("api_key")
    @classmethod
    def token(cls, value):
        if value is not None and any(ord(c) < 33 or ord(c) > 126 for c in value):
            raise ValueError("Key must be a printable token")
        return value


class Choice(Input):
    provider_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")
    model: str = Field(min_length=1, max_length=256)


# As with other catalogue IDs, 256 characters leaves room for qualified
# names while bounding settings storage. It does not bound inference.
MAX_AGENT_MODEL_ID_CHARS = 256


class AgentModel(Input):
    model: str
    provider_id: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")] | None

    @field_validator("model")
    @classmethod
    def bounded_id(cls, model):
        size = len(model)
        if not 1 <= size <= MAX_AGENT_MODEL_ID_CHARS:
            raise HubError(
                "agent_model_id_length",
                f"The model ID has {size} characters; it needs 1 to {MAX_AGENT_MODEL_ID_CHARS}",
                422,
                {
                    "characters": size,
                    "min_characters": 1,
                    "max_characters": MAX_AGENT_MODEL_ID_CHARS,
                },
            )
        try:
            model.encode()
        except UnicodeEncodeError:
            raise HubError(
                "agent_model_id_encoding",
                "The model ID contains invalid Unicode",
                422,
                {"characters": size},
            ) from None
        return model


class AgentModelChoice(Input):
    choice: AgentModel | None


# A provider's voice is a short identifier. Bound the settings and outbound
# request metadata independently of the size of the text or generated audio.
MAX_ORBIT_VOICE_NAME_CHARS = 64
VoiceId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")]


class Voice(Choice):
    voice: str = Field(min_length=1, max_length=MAX_ORBIT_VOICE_NAME_CHARS)

    @field_validator("voice")
    @classmethod
    def name(cls, value):
        if not value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Voice must be a non-empty provider identifier without controls")
        return value


class VoiceChoice(Input):
    voice_id: VoiceId | None
