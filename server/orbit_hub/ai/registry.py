"""One encrypted provider registry, shared by paired Macs and all consumers."""

import json

from ..errors import HubError
from .privacy import describe_privacy
from .types import FUNCTIONS, MAI, OPENROUTER_URL

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_settings (
    id INTEGER PRIMARY KEY CHECK(id=1), body BLOB NOT NULL);
"""
CONTEXT = "hub-ai-settings"
# Protect the encrypted settings allocation and leave headroom for operator
# descriptions in the existing Mac response envelope. Does not bound inference.
MAX_REGISTRY_BYTES = 512 * 1024
# Bound the voice picker and its share of the encrypted document. 64 permits
# two entries per supported agent, independent of concurrent synthesis.
MAX_VOICES = 64


def privacy_line(function, provider, model):
    return describe_privacy(function, provider, model).text


def require_agent_option(choice, options):
    if choice is not None and not any(
        group["provider_id"] == choice.provider_id
        and any(entry["id"] == choice.model for entry in group["models"])
        for group in options
    ):
        raise HubError(
            "agent_model_not_offered",
            "Choose a provider and model offered for this assistant",
            422,
            {
                "count": sum(len(group["models"]) for group in options),
                "model": choice.model,
                "provider_id": choice.provider_id,
            },
        )


class Registry:
    def __init__(self, store, settings=None):
        self.store, self.settings = store, settings

    def read(self):
        with self.store.read_snapshot() as db:
            return self._read(db)

    def _read(self, db):
        return self._document(db.execute("SELECT body FROM ai_settings WHERE id=1").fetchone())

    def _document(self, row):
        return (
            json.loads(self.store.decrypt(row["body"], CONTEXT))
            if row
            else {"providers": {}, "functions": {}}
        )

    def write(self, document):
        with self.store.transaction() as db:
            self._write(db, document)

    def _write(self, db, document):
        body = json.dumps(document).encode()
        if len(body) > MAX_REGISTRY_BYTES:
            raise HubError(
                "ai_registry_full",
                f"The configuration is {len(body)} bytes; the maximum is {MAX_REGISTRY_BYTES}",
                numbers={"bytes": len(body), "max_bytes": MAX_REGISTRY_BYTES},
            )
        sealed = self.store.encrypt(body, CONTEXT)
        self.store.ensure_capacity(len(sealed))
        db.execute(
            "INSERT INTO ai_settings VALUES (1,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
            (sealed,),
        )

    def migrate(self):
        """At hub load, migrate once. The old row stays readable by older Macs."""
        with self.store.read_snapshot() as db:
            if db.execute("SELECT 1 FROM ai_settings WHERE id=1").fetchone():
                return
            row = db.execute("SELECT body FROM transcription_preferences WHERE id=1").fetchone()
            if row is None:
                # Starting an unconfigured hub is read-only, including when
                # its disk/quota refuses new content. Defaults need no row.
                return
            previous = json.loads(self.store.decrypt(row[0], "hub-transcription-preference"))
        self.legacy(previous.get("model", "whisper"), previous.get("api_key"))

    def legacy(self, model, key):
        document = self.read()
        if key or model == "mai":
            provider = document["providers"].get(
                "openrouter",
                {
                    "id": "openrouter",
                    "name": "OpenRouter",
                    "kind": "openrouter",
                    "base_url": OPENROUTER_URL,
                    "models": [{"id": MAI, "capabilities": ["transcription", "word_timestamps"]}],
                },
            )
            provider["api_key"] = key
            document["providers"]["openrouter"] = provider
        choice = (
            {"provider_id": "openrouter", "model": MAI}
            if model == "mai"
            else {"provider_id": "hub", "model": "whisper"}
        )
        for function in ("meeting_transcription", "listening"):
            if model == "mai":
                document["functions"][function] = choice
            else:
                document["functions"].pop(function, None)
        self.write(document)

    def selected(self, function, doc=None):
        if doc is None:
            doc = self.read()
        choice = doc["functions"].get(function)
        if not choice or choice["provider_id"] in ("hub", "operator"):
            return None
        provider = doc["providers"].get(choice["provider_id"])
        if provider is None:
            raise HubError("ai_provider_missing", "The selected provider is no longer configured")
        return {**provider, "model": choice["model"]}

    @staticmethod
    def agent_options(providers):
        options = []
        for provider_id, provider in providers.items():
            models = [{"id": m["id"]} for m in provider["models"] if "tools" in m["capabilities"]]
            if models:
                options.append(
                    {"provider_id": provider_id, "label": provider["name"], "models": models}
                )
        return options

    def agent_model(self, agent_id, settings, *, options=False):
        with self.store.read_snapshot() as db:
            doc = self._read(db)
            choice = self._agent_choice(db, doc, agent_id, settings)
        if options:
            return self._agent_view(doc, settings, choice)
        if choice is not None:
            provider = doc["providers"][choice["provider_id"]]
            return {**provider, "model": choice["model"]}
        return None

    @staticmethod
    def _agent_choice(db, doc, agent_id, settings):
        row = db.execute(
            "SELECT provider_id,model FROM agent_model_choices WHERE agent_id=?", (agent_id,)
        ).fetchone()
        if row is not None:
            return dict(row) if row["provider_id"] is not None else None
        # Older Macs wrote a single override, effective only on OpenAI API agents.
        return doc["functions"].get("assistants") if settings.provider == "openai" else None

    def _agent_view(self, doc, settings, choice):
        return {
            "choice": choice,
            "default_model": settings.model,
            "options": self.agent_options(doc["providers"]),
        }

    def choose_agent_model(self, agent_id, choice, *, settings=None):
        with self.store.transaction() as db:
            if settings is not None:
                doc = self._read(db)
                require_agent_option(choice, self.agent_options(doc["providers"]))
            if choice is not None:
                self.store.ensure_capacity(
                    len(choice.model.encode()) + len(choice.provider_id or "")
                )
            db.execute(
                "INSERT INTO agent_model_choices(agent_id,provider_id,model) VALUES(?,?,?)"
                " ON CONFLICT(agent_id) DO UPDATE SET provider_id=excluded.provider_id,"
                " model=excluded.model",
                (
                    agent_id,
                    choice.provider_id if choice else None,
                    choice.model if choice else None,
                ),
            )
        return (
            self._agent_view(doc, settings, choice.model_dump() if choice else None)
            if settings is not None
            else None
        )

    def save_provider(self, provider_id, provider, models, key):
        entry = {
            **provider.model_dump(exclude={"models", "api_key"}),
            "id": provider_id,
            "models": models,
            "api_key": key,
        }
        with self.store.transaction() as db:
            document = self._read(db)
            # Validate in the same transaction that publishes the catalogue.
            for function, choice in document["functions"].items():
                if function in FUNCTIONS and choice["provider_id"] == provider_id:
                    self.check_function(function, choice["model"], entry)
            for voice in document.get("voices", {}).values():
                if voice["provider_id"] == provider_id:
                    self.check("speech", voice["model"], entry)
            offered = {m["id"] for m in models if "tools" in m["capabilities"]}
            for model, count in db.execute(
                "SELECT model,COUNT(*) FROM agent_model_choices WHERE provider_id=? GROUP BY model",
                (provider_id,),
            ):
                if model not in offered:
                    raise HubError(
                        "agent_model_in_use",
                        "An assistant uses this model with tools",
                        409,
                        {"count": count, "provider_id": provider_id, "model": model},
                    )
            document["providers"][provider_id] = entry
            self._write(db, document)

    @staticmethod
    def check(capability, model, provider):
        if not any(
            m["id"] == model and capability in m["capabilities"] for m in provider["models"]
        ):
            raise HubError(
                "ai_capability_missing", "The model lacks the capability this function needs"
            )

    def check_function(self, function, model, provider):
        if provider["kind"] == "anthropic" and function not in ("meeting_notes", "vault"):
            raise HubError(
                "ai_anthropic_function_unsupported",
                "Anthropic is available for meeting notes and vault distillation",
            )
        self.check(FUNCTIONS[function], model, provider)

    def choose(self, function, choice):
        if function not in FUNCTIONS:
            raise HubError("ai_function_invalid", "The AI function does not exist")
        document = self.read()
        if choice.provider_id == "operator":
            document["functions"].pop(function, None)
        else:
            provider = (
                self.hub_provider()
                if choice.provider_id == "hub"
                else document["providers"].get(choice.provider_id)
            )
            if provider is None:
                raise HubError("ai_provider_missing", "The selected provider does not exist")
            self.check_function(function, choice.model, provider)
            document["functions"][function] = choice.model_dump()
        self.write(document)

    def save_voice(self, voice_id, voice):
        document = self.read()
        voices = document.setdefault("voices", {})
        if voice_id not in voices and len(voices) >= MAX_VOICES:
            raise HubError(
                "ai_voices_full",
                f"There are {len(voices)} Orbit voices; the maximum is {MAX_VOICES}",
                numbers={"count": len(voices), "max_count": MAX_VOICES},
            )
        provider = document["providers"].get(voice.provider_id)
        if provider is None:
            raise HubError(
                "ai_provider_missing",
                "The voice's provider is not configured",
                numbers={"provider_id": voice.provider_id},
            )
        self.check("speech", voice.model, provider)
        voices[voice_id] = voice.model_dump()
        self.write(document)

    def choose_default_voice(self, voice_id):
        document = self.read()
        self.check_voice(document, voice_id)
        document["default_voice_id"] = voice_id
        self.write(document)

    @staticmethod
    def check_voice(document, voice_id):
        if voice_id is not None and voice_id not in document.get("voices", {}):
            raise HubError(
                "ai_voice_missing",
                "The Orbit voice does not exist",
                http_status=404,
                numbers={"voice_id": voice_id},
            )

    def voice(self, agent_id, agent_name):
        # Resolve the assignment and settings in one WAL snapshot: a voice
        # save cannot land between those reads during synthesis.
        with self.store.read_snapshot() as db:
            row = db.execute(
                "SELECT ai.body, choice.voice_id FROM ai_settings ai"
                " LEFT JOIN agent_voice_choices choice ON choice.agent_id=? WHERE ai.id=1",
                (agent_id,),
            ).fetchone()
        document = self._document(row)
        assigned = row["voice_id"] if row is not None else None
        voice_id = assigned if assigned is not None else document.get("default_voice_id")
        if voice_id is None:
            raise HubError(
                "speech_not_configured",
                f"{agent_name} ({agent_id}) has no selected voice and Orbit has no default voice",
                http_status=503,
                numbers={"agent_id": agent_id},
            )
        self.check_voice(document, voice_id)
        voice = document["voices"][voice_id]
        provider = document["providers"][voice["provider_id"]]
        return {**voice, "base_url": provider["base_url"], "api_key": provider["api_key"]}

    def hub_provider(self):
        return {
            "id": "hub",
            "name": "On your hub",
            "kind": "hub",
            "base_url": None,
            "key_configured": False,
            "models": [
                {"id": "whisper", "capabilities": ["transcription", "word_timestamps"]},
                {"id": "pyannote", "capabilities": []},
            ],
        }

    def default(self, function):
        from .defaults import describe

        return describe(self, function)

    def public(self):
        document = self.read()
        providers = [self.hub_provider()] + [
            {k: v for k, v in p.items() if k != "api_key"}
            | {"key_configured": bool(p.get("api_key"))}
            for p in document["providers"].values()
        ]
        functions = []
        for function, capability in FUNCTIONS.items():
            choice = document["functions"].get(function)
            if choice:
                pid, model = choice["provider_id"], choice["model"]
                provider = next(p for p in providers if p["id"] == pid)
                privacy = describe_privacy(function, provider, model)
                if pid == "hub":
                    privacy = self.default("meeting_transcription")[2]
            else:
                pid, model, privacy = self.default(function)
            functions.append(
                {
                    "id": function,
                    "provider_id": pid,
                    "model": model,
                    "capability": capability,
                    "privacy": privacy.text,
                    "privacy_copies": privacy.copies,
                }
            )
        return {
            "providers": providers,
            "functions": functions,
            "agent_models": True,
            **self.public_voices(document),
        }

    @staticmethod
    def public_voices(document):
        return {
            "voices": [{"id": id, **voice} for id, voice in document.get("voices", {}).items()],
            "default_voice_id": document.get("default_voice_id"),
        }
