"""Orbit voices over authenticated hub routes and a provider bound to loopback."""

import json
import sys
from dataclasses import replace

from conftest import device
from support_client_e2e import tcp_server
from test_agent_kinds import every_kind
from test_ai_settings import Endpoint, add
from test_meeting_language_and_title import routes_only
from test_meeting_views import bearer

from orbit_hub.app import create_app
from orbit_hub.external_agents.admin import register


async def test_every_agent_reads_with_its_profile_voice_or_the_orbit_default(environment, tmp_path):
    settings, store, chat = environment
    hermes, api, claude = every_kind(tmp_path, speech=True)
    codex = {**claude, "id": "larch", "name": "Larch", "kind": "codex", "command": [sys.executable]}
    settings = replace(settings, agents=(hermes, api, claude, codex))
    register(store, settings, "birch", "Birch", ("events:read", "messages:write"))
    owner = device(store)
    provider = Endpoint()
    async with tcp_server(provider.app) as url:
        app = create_app(settings, store=store, assistant=chat)
        async with routes_only(app) as http:
            assert (await add(http, owner, url)).status_code == 200
            headers = bearer(owner)
            for choice in ("orbit-default", "atlas", "lyra", "vega", "larch", "birch"):
                saved = await http.put(
                    f"/v1/settings/ai/voices/{choice}",
                    headers=headers,
                    json={"provider_id": "cedar", "model": "cedar", "voice": "fixture-" + choice},
                )
                assert saved.status_code == 200, saved.text
            default = await http.put(
                "/v1/settings/ai/default-voice", headers=headers, json={"voice_id": "orbit-default"}
            )
            assert default.status_code == 200, default.text
            assert default.json()["default_voice_id"] == "orbit-default"
            for agent in ("atlas", "lyra", "vega", "larch", "birch"):
                saved = await http.put(
                    f"/v1/agents/{agent}/voice", headers=headers, json={"voice_id": agent}
                )
                assert saved.status_code == 204, saved.text
        # The new app rebuilds the agents from persisted settings.
        from test_error_reports import LogLines

        with LogLines() as logged:
            restarted = create_app(settings, store=store, assistant=chat)
        assert {
            (line["code"], line["numbers"]["voice_id"], line["numbers"]["voice"])
            for line in logged.with_event("orbit_voice_startup")
        } == {
            ("hermes_voice_retired", "atlas", "fixture-atlas"),
            ("legacy_agent_speech_retired", "lyra", "fixture-lyra"),
        }
        async with routes_only(restarted) as http:
            for agent in ("atlas", "lyra", "vega", "larch", "birch"):
                response = await http.post(
                    "/v1/audio/speech",
                    headers=headers,
                    json={"text": "Read this", "agent_id": agent},
                )
                assert response.status_code == 200, response.text
                assert response.content == b"fake-mp3"
                assert response.headers["X-Orbit-Speech-Kind"] == "clip"
                assert json.loads(provider.requests[-1][2])["voice"] == "fixture-" + agent
            assert (
                await http.put("/v1/agents/birch/voice", headers=headers, json={"voice_id": None})
            ).status_code == 204
            response = await http.post(
                "/v1/audio/speech", headers=headers, json={"text": "Read this", "agent_id": "birch"}
            )
            assert response.content == b"fake-mp3"
            assert json.loads(provider.requests[-1][2])["voice"] == "fixture-orbit-default"


async def test_configured_provider_failure_does_not_fall_back(environment):
    settings, store, chat = environment
    owner = device(store)
    headers = bearer(owner)
    failing, other = Endpoint(), Endpoint("birch")
    app = create_app(settings, store=store, assistant=chat)
    async with (
        tcp_server(failing.app) as cedar_url,
        tcp_server(other.app) as birch_url,
        routes_only(app) as http,
    ):
        for id, url in (("cedar", cedar_url), ("birch", birch_url)):
            assert (await add(http, owner, url, id)).status_code == 200
            response = await http.put(
                f"/v1/settings/ai/voices/{id}",
                headers=headers,
                json={"provider_id": id, "model": id, "voice": "fixture-voice"},
            )
            assert response.status_code == 200, response.text
        assert (
            await http.put(
                "/v1/settings/ai/default-voice", headers=headers, json={"voice_id": "birch"}
            )
        ).status_code == 200
        assert (
            await http.put("/v1/agents/default/voice", headers=headers, json={"voice_id": "cedar"})
        ).status_code == 204
        failing.status = 503
        other.requests.clear()
        before = len(failing.headers)
        response = await http.post("/v1/audio/speech", headers=headers, json={"text": "Read this"})
        assert (response.status_code, response.json()["code"]) == (502, "speech_http_error")
        assert response.json()["refusal"]["provider_status"] == 503
        assert len(failing.headers) == before + 1
        assert other.requests == []


def test_old_toml_starts_and_names_each_retired_voice(environment, tmp_path):
    from fastapi.testclient import TestClient
    from test_error_reports import LogLines

    from orbit_hub.config import Settings

    original, store, _ = environment
    config_path = tmp_path / "orbit.toml"
    tool_config = tmp_path / "mcp.toml"
    tool_config.write_text("# Fixture\n")
    config_path.write_text(
        f'''data_dir = "{original.data_dir}"
key_file = "{original.key_file}"
hermes_url = "https://hermes.example.test"
hermes_credential_file = "{tmp_path / "unused-hermes.key"}"
[meeting_transcription]
endpoint = "{original.meeting_transcription.endpoint}"
model = "fixture"
[[agents]]
id = "atlas"
name = "Atlas"
kind = "hermes"
profile = "atlas-fixture"
[[agents]]
id = "lyra"
name = "Lyra"
kind = "openai"
base_url = "https://model.example.test/v1"
model = "fixture"
orbit_mcp_config = "{tool_config}"
[agents.speech]
base_url = "https://voice.example.test/v1"
model = "retired"
voice = "former-voice"
api_key_file = "{tmp_path / "unused-voice.key"}"
'''
    )
    settings = Settings.load(config_path)
    headers = bearer(device(store))
    with (
        LogLines() as logged,
        TestClient(create_app(settings, store=store), base_url="https://localhost") as http,
    ):
        for id in ("atlas", "lyra"):
            response = http.post(
                "/v1/audio/speech", headers=headers, json={"text": "Test", "agent_id": id}
            )
            assert response.status_code == 503
            assert response.json()["refusal"]["agent_id"] == id
    warnings = logged.with_event("orbit_voice_startup")
    assert {
        (item["code"], item["numbers"]["agent_id"], item["numbers"]["voice_id"])
        for item in warnings
    } == {
        ("hermes_voice_retired", "atlas", None),
        ("legacy_agent_speech_retired", "lyra", None),
    }
    assert "unused-voice.key" not in json.dumps(logged.lines)


def test_voice_and_dictation_content_stay_out_of_logs_and_sentry(environment, monkeypatch):
    from fastapi.testclient import TestClient
    from support_audio import wav_bytes
    from test_error_reports import FakeSentry, LogLines

    from orbit_hub.meeting_transcription import MeetingTranscriber

    settings, store, chat = environment
    text = "SYNTHETIC_TTS_TEXT_f5bc"
    audio_marker = b"SYNTHETIC_AUDIO_f9b3"
    audio = wav_bytes(audio_marker * 800)
    headers = bearer(device(store))

    async def broken_synthesis(voice, spoken):
        raise RuntimeError(spoken + audio_marker.decode())

    async def broken_dictation(self, heard):
        assert heard == audio
        raise RuntimeError(audio_marker.decode() + text)

    with FakeSentry() as sentry, LogLines() as logged:
        settings = replace(settings, error_reports={"dsn": sentry.dsn})
        from test_agent_kinds import atlas_voice

        atlas_voice(settings, store, monkeypatch, default=True)
        monkeypatch.setattr("orbit_hub.routes.audio.synthesize", broken_synthesis)
        monkeypatch.setattr(MeetingTranscriber, "transcribe", broken_dictation)
        with TestClient(
            create_app(settings, store=store, assistant=chat),
            base_url="https://localhost",
            raise_server_exceptions=False,
        ) as http:
            spoken = http.post("/v1/audio/speech", headers=headers, json={"text": text})
            heard = http.post("/v1/audio/transcribe", headers=headers, content=audio)
        assert spoken.status_code == 500
        assert heard.json()["code"] == "transcription_failed"
        assert logged.with_event("internal_error")
        assert logged.with_event("transcription_failed")
    for marker in (text.encode(), audio_marker):
        assert marker not in json.dumps(logged.lines).encode()
        assert marker not in b"".join(sentry.bodies)
    tags = [item["tags"] for _, item in sentry.items()]
    assert any(tag.get("route") == "/v1/audio/speech" for tag in tags)
    assert any(tag.get("code") == "transcription_failed" for tag in tags)
