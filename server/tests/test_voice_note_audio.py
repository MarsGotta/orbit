"""The hub keeps each voice note's audio with its message.

A Mac sends the WAV of a voice note it already sent as `chat.send` (`kind`
voice, its `client_id`), and any of the person's Macs reads it back: the
audio is the message's, never a recording or a meeting. Invented Macs,
conversations and audio only.
"""

import hashlib
import logging
import sqlite3
from uuid import uuid4

import pytest
from conftest import device
from fastapi.testclient import TestClient
from support_audio import wav_bytes

from orbit_hub import backup
from orbit_hub.app import create_app
from orbit_hub.config import Settings
from orbit_hub.log import JsonFormatter
from orbit_hub.protocol import HubError

NOTE_TEXT = "Recordar el pedido de tejas para el taller inventado"


def wav(seed: int = 1) -> bytes:
    """A short invented clip; `seed` makes clips that differ."""
    return wav_bytes(bytes([seed % 256, 0]) * 1600)


def bearer(mac) -> dict:
    return {"Authorization": f"Bearer {mac['token']}"}


def upload(http, mac, note_id, body, *, digest=None, content_type="audio/wav"):
    headers = {**bearer(mac), "Content-Type": content_type}
    if digest is not False:
        headers["X-Orbit-SHA256"] = digest or hashlib.sha256(body).hexdigest()
    return http.put(f"/v1/voice-notes/{note_id}", content=body, headers=headers)


def read(http, mac, note_id):
    return http.get(f"/v1/voice-notes/{note_id}", headers=bearer(mac))


def hub(environment):
    settings, store, adapter = environment
    app = create_app(settings, store=store, assistant=adapter, speech=adapter, now=lambda: 1001)
    return TestClient(app, base_url="https://localhost"), store


def conversation(store, mac) -> str:
    return store.chat.create_session(
        mac["device_id"], "default", "runtime", "stored", "epoch", 1000.0
    )


def voice_message(store, session, *, role="user", kind="voice", text=NOTE_TEXT) -> str:
    """A message as `chat.send` stores it; returns its `client_id`."""
    note_id = str(uuid4())
    store.chat.append_message(
        session,
        role,
        text,
        now_ms=1_700_000_000_000,
        kind=kind,
        duration_ms=4_200 if kind == "voice" else None,
        client_id=note_id,
    )
    return note_id


def refusal(response, status, code):
    assert (response.status_code, response.json()["code"]) == (status, code), response.text
    return response.json()["refusal"]


def stored_rows(store) -> list[tuple]:
    with store.reading() as db:
        return [tuple(row) for row in db.execute("SELECT * FROM voice_note_audio")]


def page(http, mac, session) -> list[dict]:
    response = http.get(f"/v1/sessions/{session}/messages", headers=bearer(mac))
    assert response.status_code == 200, response.text
    return response.json()["messages"]


def test_a_note_uploaded_reads_back_byte_for_byte_with_its_hash(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    body = wav()
    digest = hashlib.sha256(body).hexdigest()

    stored = upload(http, mac, note_id, body)
    assert stored.status_code == 200, stored.text
    assert stored.json() == {"message_id": note_id, "sha256": digest, "stored": True}

    again = read(http, mac, note_id)
    assert again.status_code == 200, again.text
    assert again.content == body
    assert again.headers["content-type"] == "audio/wav"
    assert again.headers["x-orbit-sha256"] == digest


def test_the_same_wav_twice_is_one_row_and_two_identical_answers(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    body = wav()

    first = upload(http, mac, note_id, body)
    [row] = stored_rows(store)
    second = upload(http, mac, note_id, body)

    assert (first.status_code, second.status_code) == (200, 200), second.text
    assert first.json() == second.json()
    # Sealed again, the row would hold a new nonce: the second upload wrote nothing.
    assert stored_rows(store) == [row]


def test_another_wav_for_the_same_note_is_a_conflict_that_keeps_the_first(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    first, other = wav(1), wav(2)
    assert upload(http, mac, note_id, first).status_code == 200

    details = refusal(upload(http, mac, note_id, other), 409, "voice_note_conflict")

    assert details["sha256"] == hashlib.sha256(other).hexdigest()
    assert details["stored_sha256"] == hashlib.sha256(first).hexdigest()
    assert read(http, mac, note_id).content == first
    assert len(stored_rows(store)) == 1


def test_only_a_users_voice_message_takes_audio(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    session = conversation(store, mac)
    nowhere = str(uuid4())
    typed = voice_message(store, session, kind="text", text="Un texto escrito")
    answered = voice_message(store, session, role="assistant", text="Una respuesta")

    for note_id in (nowhere, typed, answered):
        details = refusal(upload(http, mac, note_id, wav()), 404, "voice_note_unknown")
        assert details["message_id"] == note_id
        details = refusal(read(http, mac, note_id), 404, "voice_note_unknown")
        assert details["message_id"] == note_id
    assert stored_rows(store) == []


def test_a_voice_message_without_audio_says_so_until_its_audio_arrives(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    session = conversation(store, mac)
    voice_message(store, session, kind="text", text="Antes, escrito")
    note_id = voice_message(store, session)

    refusal(read(http, mac, note_id), 404, "voice_note_audio_missing")
    typed, spoken = page(http, mac, session)
    assert "audio_stored" not in typed
    assert spoken["audio_stored"] is False

    assert upload(http, mac, note_id, wav()).status_code == 200
    assert page(http, mac, session)[1]["audio_stored"] is True


def test_any_active_mac_reads_and_a_revoked_one_neither_sends_nor_reads(environment):
    http, store = hub(environment)
    first, second = device(store, "Mac de prueba A"), device(store, "Mac de prueba B")
    gone = device(store, "Mac de prueba C")
    note_id = voice_message(store, conversation(store, first))
    later = voice_message(store, conversation(store, first))
    body = wav()
    assert upload(http, first, note_id, body).status_code == 200
    store.devices.revoke(gone["device_id"])

    assert read(http, second, note_id).content == body
    assert upload(http, second, later, wav(3)).status_code == 200
    # A credential already revoked is not one the hub knows, as on every route.
    refusal(upload(http, gone, note_id, body), 401, "unauthorized")
    refusal(read(http, gone, note_id), 401, "unauthorized")
    # Revoked between its authentication and its write: refused as revoked.
    with pytest.raises(HubError) as revoked:
        store.voice_notes.put(gone["device_id"], later, hashlib.sha256(body).hexdigest(), body)
    assert revoked.value.code == "revoked"


def test_each_bad_upload_is_refused_with_its_own_cause(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    body = wav()

    oversize = b"\0" * (Settings.max_audio_bytes + 1)
    details = refusal(upload(http, mac, note_id, oversize), 413, "too_large")
    assert details["resource"] == "audio"
    assert details["max_bytes"] == Settings.max_audio_bytes
    assert details["bytes"] > Settings.max_audio_bytes
    not_a_wav = b"RIFF but not a wave"
    refusal(upload(http, mac, note_id, not_a_wav), 400, "invalid_audio")
    refusal(upload(http, mac, note_id, body, digest="0" * 64), 400, "hash_mismatch")
    for bad in (
        upload(http, mac, note_id, body, digest=False),
        upload(http, mac, note_id, body, digest="A" * 64),
        upload(http, mac, note_id, body, content_type="audio/mpeg"),
        upload(http, mac, note_id.upper(), body),
        upload(http, mac, "not-a-uuid", body),
    ):
        refusal(bad, 400, "invalid_voice_note")
    refusal(read(http, mac, "not-a-uuid"), 400, "invalid_voice_note")
    assert stored_rows(store) == []


def test_a_note_is_never_a_recording_a_transcription_or_a_meeting(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    assert upload(http, mac, note_id, wav()).status_code == 200

    listed = http.get("/v1/recordings", headers=bearer(mac))
    assert listed.status_code == 200, listed.text
    assert listed.json()["meetings"] == []
    with store.reading() as db:
        for table in ("chunks", "transcription_jobs", "recording_manifests"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table


def test_the_audio_cannot_outlive_its_message(environment):
    """The hub deletes no message that holds audio (it deletes no message at all
    today); a delete that tried would be refused by the reference, never leave
    the audio behind."""
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    assert upload(http, mac, note_id, wav()).status_code == 200

    with pytest.raises(sqlite3.IntegrityError), store.transaction() as db:
        db.execute("DELETE FROM messages WHERE client_id=?", (note_id,))
    assert len(stored_rows(store)) == 1


def test_the_nightly_copy_carries_the_audio_sealed(environment, tmp_path):
    settings, _, _ = environment
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    body = wav()
    assert upload(http, mac, note_id, body).status_code == 200

    copy = tmp_path / "copies" / "hub-copy.sqlite3"
    copy.parent.mkdir()
    backup.copy_database(settings.data_dir / "hub.sqlite3", copy)
    with sqlite3.connect(copy) as db:
        [(message, sealed)] = db.execute("SELECT message_id, body FROM voice_note_audio")
    db.close()
    assert body not in sealed
    assert store.decrypt(sealed, f"voice-note:{message}") == body


def test_one_log_line_per_upload_with_its_size_and_result(environment):
    http, store = hub(environment)
    mac = device(store, "Mac de prueba A")
    note_id = voice_message(store, conversation(store, mac))
    body, other = wav(1), wav(2)
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append
    package = logging.getLogger("orbit_hub")
    package.addHandler(handler)
    try:
        upload(http, mac, note_id, body)
        upload(http, mac, note_id, body)
        upload(http, mac, note_id, other)
    finally:
        package.removeHandler(handler)
    lines = [r for r in records if getattr(r, "event", None) == "voice_note_upload"]

    assert [(r.numbers, r.code) for r in lines] == [
        ({"bytes": len(body)}, "stored"),
        ({"bytes": len(body)}, "unchanged"),
        ({"bytes": len(other)}, "voice_note_conflict"),
    ]
    written = "\n".join(JsonFormatter().format(record) for record in records)
    assert note_id not in written and NOTE_TEXT not in written
