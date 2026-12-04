"""The note of a recording: requested by the Mac, written when the transcript is complete."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from conftest import device
from pydantic import SecretStr
from support_grouping import finalize, put
from support_notes import FakeModel, configuration, note_answer
from test_error_reports import FakeSentry, LogLines
from test_meeting_language_and_title import routes_only

from orbit_hub import error_reports
from orbit_hub.app import create_app
from orbit_hub.meeting_final_pass import FinalPassRepository
from orbit_hub.meetings import repository as meetings
from orbit_hub.notes import NoteRepository, NotesWorker
from orbit_hub.processing import ProcessingClient, ProcessingError
from orbit_hub.protocol import HubError

NOW = 2000.0


def recording(
    store, owner, *, count=2, text="Hablamos del presupuesto.", transcribed=True, final=True
):
    identity, epoch = str(uuid4()), str(uuid4())
    for track in ("mic_local", "remote_app"):
        for sequence in range(count):
            put(store, owner, identity, track, sequence, capture_epoch_id=epoch)
    if final:
        finalize(store, owner, identity, count)
    if transcribed:
        while job := store.groups.claim(1000):
            store.groups.finish(job, text)
    return identity


@pytest.fixture
def notes(environment):
    _, store, _ = environment
    owner = device(store)["device_id"]
    executor = ThreadPoolExecutor(max_workers=1)
    model = FakeModel()
    clock = {"now": NOW}
    worker = NotesWorker(
        NoteRepository(store),
        lambda: clock["now"],
        signal=asyncio.Event(),
        store_executor=executor,
        client=model,
    )
    worker.repository.initialize()
    yield worker, store, owner, model, clock
    executor.shutdown()


async def step(worker, clock):
    """Run the worker once on whatever is due, as its loop would."""
    job = await worker._run(worker.repository.claim, clock["now"])
    if job is not None:
        await worker.generate(job)
    return job


def request(worker, owner, recording_id, *, owner_name=None, template_id=None):
    """Ask for the note as the hub does; the owner's name is the device's profile."""
    if owner_name is not None:
        meetings.set_owner_name(worker.repository.store, owner, owner_name, NOW)
    return worker.repository.request(
        owner, recording_id, NOW, worker.configured, template_id=template_id
    )


async def test_a_note_waits_for_the_transcript_then_is_written(notes):
    worker, store, owner, model, clock = notes
    identity = recording(store, owner, transcribed=False)
    assert request(worker, owner, identity, owner_name="Alina")["state"] == "waiting_transcript"
    await step(worker, clock)
    document = worker.repository.document(owner, identity)
    assert (document["state"], model.calls) == ("waiting_transcript", [])
    assert document["next_attempt_ms"] == int((NOW + 10) * 1000)
    while job := store.groups.claim(1000):
        store.groups.finish(job, "Hablamos del presupuesto.")
    clock["now"] += 10
    await step(worker, clock)
    document = worker.repository.document(owner, identity)
    assert document["state"] == "ready" and document["revision"] == 1
    assert document["note"]["sections"][0]["name"] == "Resumen"
    assert document["note"]["action_items"][0]["owner"] == "Lucía"
    assert [call["purpose"] for call in model.calls] == ["note"]
    transcript = model.calls[0]["messages"][1]["content"]
    assert "Alina: Hablamos del presupuesto." in transcript
    assert "Another person: Hablamos del presupuesto." in transcript


async def test_a_long_meeting_is_written_by_parts_and_joined(notes):
    worker, store, owner, model, clock = notes
    worker.client.configuration = configuration(context_tokens=4096, max_completion_tokens=256)
    identity = recording(store, owner, count=12, text="palabra " * 900)
    request(worker, owner, identity)
    await step(worker, clock)
    purposes = [call["purpose"] for call in model.calls]
    assert purposes[-1] == "note_reduce" and purposes.count("note_part") >= 2
    document = worker.repository.document(owner, identity)
    assert document["state"] == "ready"
    assert document["note"]["parts"] == purposes.count("note_part")


async def test_a_transient_failure_is_retried_later_with_its_cause(notes):
    worker, store, owner, model, clock = notes
    identity = recording(store, owner)
    model.script("note", ProcessingError("provider_timeout", timeout_seconds=300))
    request(worker, owner, identity)
    await step(worker, clock)
    document = worker.repository.document(owner, identity)
    assert document["state"] == "queued"
    assert document["error"] == {"code": "provider_timeout", "timeout_seconds": 300, "attempt": 1}
    assert document["next_attempt_ms"] == int((NOW + 30) * 1000)
    clock["now"] += 30
    await step(worker, clock)
    assert worker.repository.document(owner, identity)["state"] == "ready"


async def test_a_failure_that_needs_a_person_is_reported_once_with_its_numbers(notes):
    worker, store, owner, model, clock = notes
    identity = recording(store, owner)
    model.script(
        "note",
        ProcessingError(
            "incomplete_completion", completion_tokens=8192, max_completion_tokens=8192
        ),
    )
    request(worker, owner, identity)
    await step(worker, clock)
    clock["now"] += 3600
    assert await step(worker, clock) is None
    document = worker.repository.document(owner, identity)
    assert document["state"] == "failed"
    assert document["error"] == {
        "code": "incomplete_completion",
        "completion_tokens": 8192,
        "max_completion_tokens": 8192,
        "attempt": 1,
    }


async def test_exhausted_note_retries_keep_http_cause_for_mac_and_operator(environment):
    settings, store, adapter = environment
    paired = device(store)
    material = "Invented meeting transcript about the Northwind orchard"
    upstream = "Invented private explanation from the provider"
    identity = recording(store, paired["device_id"], text=material)
    headers = {"Authorization": "Bearer " + paired["token"]}
    clock = NOW

    def reject(request):
        assert material.encode() in request.content
        return httpx.Response(502, stream=httpx.ByteStream(upstream.encode()))

    provider = ProcessingClient(
        configuration(),
        credential=SecretStr("synthetic-note-key"),
        transport=httpx.MockTransport(reject),
    )
    app = create_app(
        settings,
        store=store,
        assistant=adapter,
        speech=adapter,
        now=lambda: clock,
        processing_client=provider,
    )
    worker = app.state.notes
    worker.repository.initialize()
    error = {"code": "provider_http_error", "status": 502, "attempt": 4}

    with FakeSentry() as sentry, LogLines() as logged:
        error_reports.start(error_reports.ErrorReportsConfiguration(dsn=sentry.dsn), "fixture")
        try:
            async with routes_only(app) as http:
                path = f"/v1/recordings/{identity}"
                response = await http.post(path + "/note", json={}, headers=headers)
                assert response.status_code == 202
                for delay in (30, 120, 600):
                    assert await worker.run_once()
                    assert not logged.with_event("note_generation_failed")
                    clock += delay
                assert await worker.run_once()
                note = await http.get(path + "/note", headers=headers)
                assert note.status_code == 200 and note.json()["state"] == "failed"
                assert note.json()["error"] == error
                meeting = await http.get(path, headers=headers)
                assert meeting.status_code == 200
                assert meeting.json()["note"]["error"] == error
        finally:
            await worker.close()
            worker.executor.shutdown()
            error_reports.stop()

    failures = logged.with_event("note_generation_failed")
    events = [item for _, item in sentry.items() if item["tags"]["code"] == error["code"]]
    assert (len(failures), len(events)) == (1, 1)
    assert failures[0]["code"] == error["code"]
    assert failures[0]["numbers"] == {"status": 502, "attempt": 4}
    [event] = events
    assert event["tags"]["op"] == failures[0]["op"]
    assert event["extra"] == {"status": 502, "attempt": 4}
    telemetry = json.dumps(logged.lines) + b"".join(sentry.bodies).decode()
    assert material not in telemetry
    assert upstream not in telemetry
    assert "synthetic-note-key" not in telemetry


@pytest.mark.parametrize("groups", [1, 8])
async def test_completed_empty_groups_leave_a_note_without_speech(notes, groups):
    worker, store, owner, model, _clock = notes
    identity = str(uuid4())
    for sequence in range(groups):
        put(store, owner, identity, "mic_local", sequence, capture_epoch_id=str(uuid4()))
    finalize(store, owner, identity, groups, tracks=("mic_local",))
    for _ in range(groups):
        job = store.groups.claim(1000)
        assert job is not None
        store.groups.finish(job, "   ")
    assert store.groups.claim(1000) is None
    request(worker, owner, identity)
    with LogLines() as logged:
        assert await worker.run_once()
        assert not await worker.run_once()
    document = worker.repository.document(owner, identity)
    assert (document["state"], document["error"], document["note"], model.calls) == (
        "failed",
        {"code": "no_speech", "words": 0, "segments": groups},
        None,
        [],
    )
    assert not logged.with_event("note_generation_failed")
    [line] = logged.with_event("note_without_speech")
    assert (line["level"], line["code"], line["numbers"]) == (
        "INFO",
        "no_speech",
        {"words": 0, "segments": groups},
    )
    assert document["attempts"] == 0 and document["next_attempt_ms"] is None


async def test_an_empty_transcript_with_failed_groups_is_still_a_failure(notes):
    worker, store, owner, model, _clock = notes
    identity = recording(store, owner, transcribed=False)
    while job := store.groups.claim(1000):
        store.groups.fail(job, "transcription_failed", NOW, terminal=True)
    final = FinalPassRepository(store)
    assert final.request(owner, identity)
    final.fail(final.claim(), {"code": "transcription_failed"})
    request(worker, owner, identity)
    with LogLines() as logged:
        assert await worker.run_once()
    document = worker.repository.document(owner, identity)
    assert document["state"] == "failed"
    assert document["error"] == {
        "code": "note_transcript_incomplete",
        "attempt": 1,
        "segments": 0,
        "failed_groups": 2,
    }
    assert model.calls == []
    assert len(logged.with_event("note_generation_failed")) == 1


async def test_without_a_processing_model_the_note_says_so(notes):
    worker, store, owner, _model, clock = notes
    worker.client = None
    identity = recording(store, owner)
    assert request(worker, owner, identity)["state"] == "not_configured"
    assert await step(worker, clock) is None


async def test_an_unknown_template_is_named(notes):
    worker, store, owner, _model, clock = notes
    identity = recording(store, owner)
    request(worker, owner, identity, template_id="no-existe")
    await step(worker, clock)
    error = worker.repository.document(owner, identity)["error"]
    assert error == {"code": "note_template_not_found", "template_id": "no-existe", "attempt": 1}


def test_a_recording_of_another_device_is_not_found(notes):
    worker, store, owner, _model, _clock = notes
    other = device(store, name="otro")["device_id"]
    identity = recording(store, other)
    with pytest.raises(HubError) as caught:
        request(worker, owner, identity)
    assert caught.value.code == "recording_not_found"


async def test_edits_need_the_current_revision(notes):
    worker, store, owner, _model, clock = notes
    identity = recording(store, owner)
    request(worker, owner, identity)
    await step(worker, clock)
    from orbit_hub.notes.models import EditRequest

    edited = worker.repository.edit(
        owner, identity, EditRequest(base_revision=1, title="Mi título"), NOW
    )
    assert edited["revision"] == 2 and edited["edits"]["title"] == "Mi título"
    with pytest.raises(HubError) as caught:
        worker.repository.edit(owner, identity, EditRequest(base_revision=1, title="Otro"), NOW)
    assert caught.value.code == "note_revision_changed"
    assert "revision 2" in caught.value.message and "from 1" in caught.value.message


async def test_regenerating_keeps_done_marks_and_sets_text_edits_aside(notes):
    worker, store, owner, model, clock = notes
    identity = recording(store, owner)
    request(worker, owner, identity)
    await step(worker, clock)
    from orbit_hub.notes.models import EditRequest

    task = worker.repository.document(owner, identity)["note"]["action_items"][0]["id"]
    worker.repository.edit(
        owner,
        identity,
        EditRequest(base_revision=1, title="Mío", done={task: True}),
        NOW,
    )
    regenerated = worker.repository.request(owner, identity, NOW, True, template_id="project")
    assert regenerated["state"] == "waiting_transcript"
    assert regenerated["superseded_edits"] == {"title": "Mío", "sections": None}
    model.script("note", note_answer(sections=5))
    await step(worker, clock)
    document = worker.repository.document(owner, identity)
    assert document["note"]["template_id"] == "project"
    assert document["edits"] == {"done": {task: True}}


async def test_empty_regeneration_settles_without_losing_an_edit_made_during_it(notes):
    from orbit_hub.notes.models import EditRequest

    worker, store, owner, model, clock = notes
    identity = recording(store, owner)
    request(worker, owner, identity)
    await step(worker, clock)
    final = FinalPassRepository(store)
    assert final.request(owner, identity)
    final.complete(final.claim(), {"words": [], "spans": [], "audio_ms": 2000, "language": "es"})
    request(worker, owner, identity)
    job = worker.repository.claim(NOW)
    assert job is not None
    worker.repository.edit(
        owner, identity, EditRequest(base_revision=job["revision"], title="Cedar"), NOW
    )

    await worker.generate(job)

    document = worker.repository.document(owner, identity)
    assert document["state"] == "failed" and document["error"]["code"] == "no_speech"
    assert document["edits"]["title"] == "Cedar"
    assert [call["purpose"] for call in model.calls] == ["note"]


async def test_a_note_being_written_when_the_hub_stopped_is_written_again(notes):
    worker, store, owner, _model, clock = notes
    identity = recording(store, owner)
    request(worker, owner, identity)
    worker.repository.claim(NOW)
    assert worker.repository.recover_interrupted(NOW) == 1
    await step(worker, clock)
    assert worker.repository.document(owner, identity)["state"] == "ready"


async def test_the_routes_request_read_and_edit_a_note(environment):
    settings, store, adapter = environment
    model = FakeModel()
    app = create_app(
        settings, store=store, assistant=adapter, speech=adapter, processing_client=model
    )
    owner = device(store)
    identity = recording(store, owner["device_id"])
    headers = {"Authorization": "Bearer " + owner["token"]}
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
            await client.put(
                f"/v1/recordings/{identity}/private-notes",
                json={"text": "- presupuesto", "base_revision": 0},
                headers=headers,
            )
            answer = await client.post(f"/v1/recordings/{identity}/note", json={}, headers=headers)
            assert answer.status_code == 202
            for _ in range(200):
                document = (
                    await client.get(f"/v1/recordings/{identity}/note", headers=headers)
                ).json()
                if document["state"] == "ready":
                    break
                await asyncio.sleep(0.01)
            assert document["state"] == "ready"
            assert "- presupuesto" in model.calls[0]["messages"][1]["content"]
            edited = await client.put(
                f"/v1/recordings/{identity}/note/edits",
                json={"base_revision": document["revision"], "title": "Nuevo"},
                headers=headers,
            )
            assert edited.json()["edits"]["title"] == "Nuevo"
            wrong = await client.post(
                f"/v1/recordings/{identity}/note",
                json={"template_id": "No vale"},
                headers=headers,
            )
            assert wrong.status_code == 400
            assert "template_id" in wrong.json()["message"]
            templates = await client.get("/v1/note-templates", headers=headers)
            assert {t["id"] for t in templates.json()["templates"]} >= {"general", "one_on_one"}
            missing = await client.get(f"/v1/recordings/{uuid4()}/note", headers=headers)
            assert missing.status_code == 404


async def test_notes_asked_without_a_model_are_written_once_one_is_configured(notes):
    worker, store, owner, _model, clock = notes
    client, worker.client = worker.client, None
    identity = recording(store, owner)
    assert request(worker, owner, identity)["state"] == "not_configured"
    worker.client = client
    worker.start()
    try:
        document = worker.repository.document(owner, identity)
        assert document["state"] == "waiting_transcript"
        assert document["revision"] == 1
        await step(worker, clock)
        assert worker.repository.document(owner, identity)["state"] == "ready"
    finally:
        await worker.close()
