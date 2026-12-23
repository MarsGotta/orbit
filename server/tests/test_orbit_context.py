"""Owner settings and per-conversation instructions through the paired Mac API."""

from dataclasses import replace

import pytest
from conftest import device
from fastapi.testclient import TestClient
from test_error_reports import FakeSentry, LogLines

from orbit_hub.app import create_app

PREFERENCES = "/v1/settings/conversation-preferences"


@pytest.fixture
def settings_client(environment):
    settings, store, assistant = environment
    owner = device(store)
    other = device(store, name="Cedar Workshop Mac")
    session = store.chat.create_session(owner["device_id"], "default", "live", "stored", "", 0)
    with TestClient(
        create_app(settings, store=store, assistant=assistant), base_url="https://localhost"
    ) as client:
        yield client, store, session, auth(owner), auth(other)


def auth(paired):
    return {"Authorization": f"Bearer {paired['token']}"}


def instructions(session):
    return f"/v1/sessions/{session}/instructions"


def test_preferences_belong_to_the_hub_and_instructions_to_the_conversation(settings_client):
    http, store, session, owner, other = settings_client
    assert http.get(PREFERENCES).status_code == 401
    default = http.get(PREFERENCES, headers=owner)
    assert default.status_code == 200
    assert default.json()["preferences"] == {"language": "auto", "tone": "", "about_you": ""}
    current = {"language": "en", "tone": "Brief", "about_you": "I run Birch Workshop."}
    assert http.put(PREFERENCES, headers=owner, json=current).status_code == 200
    assert http.get(PREFERENCES, headers=other).json()["preferences"] == current
    path = instructions(session)
    assert http.get(path, headers=owner).json()["text"] == ""
    # A conversation's instructions are the conversation's, on every paired
    # Mac (SES-hub); only one the hub does not have is not found.
    assert http.get(path, headers=other).json()["text"] == ""
    assert http.put(path, headers=other, json={"text": "From the other Mac"}).status_code == 200
    assert http.get(path, headers=owner).json()["text"] == "From the other Mac"
    missing = instructions("00000000-0000-4000-8000-000000000000")
    assert http.get(missing, headers=other).status_code == 404
    assert http.put(missing, headers=other, json={"text": "No access"}).status_code == 404
    text = "Use metric units for Birch Workshop."
    assert http.put(path, headers=owner, json={"text": text}).json()["text"] == text
    assert http.get(path, headers=owner).json()["text"] == text
    assert http.put(path, headers=owner, json={"text": ""}).status_code == 200
    assert http.get(path, headers=owner).json()["text"] == ""
    with store.read_snapshot() as db:
        assert db.execute("SELECT COUNT(*) FROM conversation_instructions").fetchone()[0] == 0


@pytest.mark.parametrize(("field", "limit"), [("tone", 256), ("about_you", 4096), ("text", 4096)])
def test_limits_count_utf8_and_return_the_field_and_measured_bytes(settings_client, field, limit):
    http, _, session, owner, _ = settings_client
    path = instructions(session) if field == "text" else PREFERENCES
    body = {} if field == "text" else {"language": "auto", "tone": "", "about_you": ""}
    exact = "é" * (limit // 2)
    assert http.put(path, headers=owner, json={**body, field: exact}).status_code == 200
    refused = http.put(path, headers=owner, json={**body, field: exact + "a"})
    assert refused.status_code == 413
    numbers = refused.json()["refusal"]
    assert {key: numbers[key] for key in ("field", "bytes", "max_bytes")} == {
        "field": field,
        "bytes": limit + 1,
        "max_bytes": limit,
    }
    value = http.get(path, headers=owner).json()
    assert value.get("preferences", value)[field] == exact


def test_preference_and_instruction_markers_stay_out_of_storage_logs_and_sentry(
    environment, monkeypatch
):
    settings, store, assistant = environment
    owner = device(store)
    session = store.chat.create_session(owner["device_id"], "default", "live", "stored", "", 0)
    markers = ("f6-birch-tone", "f6-birch-about", "f6-birch-conversation")
    with FakeSentry() as sentry, LogLines() as logged:
        settings = replace(settings, error_reports={"dsn": sentry.dsn})
        # Reuse the normal logging/reporting lifetime around device requests.
        with TestClient(
            create_app(settings, store=store, assistant=assistant), base_url="https://localhost"
        ) as http:
            headers = auth(owner)
            assert (
                http.put(
                    PREFERENCES,
                    headers=headers,
                    json={
                        "language": "auto",
                        "tone": markers[0],
                        "about_you": markers[1],
                    },
                ).status_code
                == 200
            )
            assert (
                http.put(
                    instructions(session), headers=headers, json={"text": markers[2]}
                ).status_code
                == 200
            )
            assert (
                http.put(
                    instructions(session), headers=headers, json={"text": [markers[2]]}
                ).status_code
                == 400
            )
            assert (
                http.get(PREFERENCES, headers=headers).json()["preferences"]["tone"] == markers[0]
            )
            assert http.get(instructions(session), headers=headers).json()["text"] == markers[2]

            def broken(_data, _context):
                raise RuntimeError("Synthetic failure " + " ".join(markers))

            monkeypatch.setattr(store, "encrypt", broken)
            assert (
                http.put(
                    instructions(session), headers=headers, json={"text": markers[2]}
                ).status_code
                == 500
            )
        assert logged.with_event("internal_error")
    assert any(
        item["tags"].get("route") == "/v1/sessions/{session_id}/instructions"
        for _, item in sentry.items()
    )
    for marker in markers:
        assert marker not in str(logged.lines)
        assert marker.encode() not in b"".join(sentry.bodies)
        for database in settings.data_dir.glob("hub.sqlite3*"):
            assert marker.encode() not in database.read_bytes()
