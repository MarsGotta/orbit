"""What each reader of a recording's closing manifest does with it.

Closed, open and unreadable are three answers, and no reader may take one for
another: an open recording has its own answer, and a manifest that does not
open, or is not one, fails. It never reads as an open recording.
"""

import io
from uuid import uuid4

import pytest
from conftest import device
from cryptography.exceptions import InvalidTag
from support_grouping import finalize, finish_all, put

from orbit_hub.distillation import material
from orbit_hub.final_pass_audio import prepare_track
from orbit_hub.meeting_final_pass import FinalPassRepository, planned_lengths
from orbit_hub.meeting_voice_identity import speaker_bound
from orbit_hub.meetings import dictionaries, muted, turns, views
from orbit_hub.meetings.muted import MutedSpan
from orbit_hub.meetings_bridge.models import MeetingsBridgeError, NoteRequest
from orbit_hub.meetings_bridge.service import MeetingsBridgeService
from orbit_hub.notes import NoteRepository

EVENT = {
    "title": "Weekly sync",
    "calendar_item_id": "series-1",
    "attendees": [{"name": "Lucia", "is_self": False}, {"name": "Nora", "is_self": False}],
}
# The chunks `put` stores say they started here; the manifest says `CLOSED_START`.
CHUNK_START, CLOSED_START = 900_000, 1_000


def track(name):
    # Two chunks held, and the one between them declared missing.
    return {
        "track": name,
        "chunk_count": 2,
        "last_sequence": 2,
        "total_frames": 32_000,
        "missing_sequences": [1],
    }


def closing_manifest():
    return {
        "tracks": [track("mic_local"), track("remote_app")],
        "gaps": 1,
        "started_at_ms": CLOSED_START,
        "finalized_at_ms": CLOSED_START + 3_000,
        "title": "Weekly sync",
        "event": EVENT,
        "muted_spans": [{"start_ms": 500, "end_ms": 900}],
    }


def snapshot(store, read):
    with store.read_snapshot() as db:
        return read(db)


def missing_audio(store, owner, recording):
    holes = snapshot(store, lambda db: turns.missing_audio(store, db, owner, recording, None))
    return len(holes)


def started_at(store, owner, recording):
    return snapshot(store, lambda db: turns.started_at(store, db, owner, recording))


def muted_spans(store, owner, recording):
    return snapshot(store, lambda db: muted.read(store, db, owner, recording))


def series(store, owner, recording):
    return snapshot(store, lambda db: dictionaries.series_of(store, db, owner, recording))


def heading(store, owner, recording):
    notes = NoteRepository(store)
    found = snapshot(store, lambda db: views.heading(store, notes, db, owner, recording))
    return found["capture"], found["started_at_ms"]


def invited(store, owner, recording):
    return snapshot(store, lambda db: speaker_bound(store, db, owner, recording))


def lengths(store, owner, recording):
    return snapshot(store, lambda db: planned_lengths(store, db, owner, recording))


def upload_status(store, owner, recording):
    status = store.groups.capture(owner, recording)
    return status["capture_finalized"], status["transcript_ready"]


def note_inputs(store, owner, recording):
    inputs = snapshot(
        store, lambda db: NoteRepository(store).planned(db, owner, recording, "general")
    )
    return inputs.title, inputs.event is not None


def distilled_title(store, owner, recording):
    return material.read(store, owner, recording)["title"]


READERS = {
    # reader: (closed, open)
    missing_audio: (2, 0),
    started_at: (CLOSED_START, CHUNK_START),
    muted_spans: ((MutedSpan(500, 900),), ()),
    series: ({"calendar_item_id": "series-1", "title": "Weekly sync"}, None),
    heading: (("closed", CLOSED_START), ("open", CHUNK_START)),
    invited: (2, None),
    lengths: ({"mic_local": 3_000, "remote_app": 3_000}, {}),
    upload_status: ((True, True), (False, False)),
    note_inputs: (("Weekly sync", True), ("", False)),
    distilled_title: ("Weekly sync", "Meeting"),
}
each_reader = pytest.mark.parametrize("read", READERS, ids=lambda read: read.__name__)


@pytest.fixture
def recording(environment):
    """An open recording, transcribed, with its note written."""
    _, store, _ = environment
    owner, identity = device(store)["device_id"], str(uuid4())
    for name in ("mic_local", "remote_app"):
        for sequence in (0, 2):
            put(store, owner, identity, name, sequence)
    # Long after the last chunk: a short group of an open recording is due too.
    finish_all(store, now=10_000)
    notes = NoteRepository(store)
    notes.initialize()
    notes.request(owner, identity, 1_000, True)
    with store.transaction() as db:
        db.execute("UPDATE recording_notes SET state='ready' WHERE recording=?", (identity,))
    return store, owner, identity


def close(store, owner, recording):
    store.recordings.finalize(owner, recording, closing_manifest())
    finish_all(store)


def another_recordings_close(store, owner):
    """The close of another recording: it opens only for that one."""
    other = str(uuid4())
    put(store, owner, other, "mic_local", 0)
    finalize(store, owner, other, 1, tracks=("mic_local",))
    with store.read_snapshot() as db:
        return db.execute(
            "SELECT body FROM recording_manifests WHERE recording=?", (other,)
        ).fetchone()["body"]


def replace_close(store, recording, body):
    with store.transaction() as db:
        db.execute("UPDATE recording_manifests SET body=? WHERE recording=?", (body, recording))


@each_reader
def test_an_open_and_a_closed_recording_have_their_own_answer(recording, read):
    closed, still_open = READERS[read]
    assert read(*recording) == still_open
    close(*recording)
    assert read(*recording) == closed


@each_reader
def test_an_unreadable_close_fails_and_never_reads_as_open(recording, read):
    store, owner, identity = recording
    close(*recording)
    replace_close(store, identity, another_recordings_close(store, owner))
    with pytest.raises(InvalidTag):
        read(*recording)
    # `null` opens and decodes to nothing: it is not "there is no close".
    sealed = store.encrypt(b"null", f"manifest:{owner}:{identity}")
    replace_close(store, identity, sealed)
    with pytest.raises((TypeError, AttributeError)):
        read(*recording)


def test_the_final_pass_audio_needs_a_close_it_can_read(recording):
    store, owner, identity = recording
    passes = FinalPassRepository(store)
    job = {"device_id": owner, "recording": identity}

    def prepared():
        return prepare_track(passes, job, "mic_local", io.BytesIO())

    # The worker tells a corrupt track (`ValueError`, `KeyError`) from a fault
    # of its own, and a pass is only asked for once the recording is closed.
    with pytest.raises(TypeError):
        prepared()
    close(*recording)
    replace_close(store, identity, another_recordings_close(store, owner))
    with pytest.raises(InvalidTag):
        prepared()
    replace_close(store, identity, store.encrypt(b"null", f"manifest:{owner}:{identity}"))
    with pytest.raises(TypeError):
        prepared()


def test_closing_again_over_an_unreadable_close_fails_and_keeps_it(recording):
    store, owner, identity = recording
    close(*recording)
    close(*recording)  # The same close again is accepted.
    damaged = another_recordings_close(store, owner)
    replace_close(store, identity, damaged)
    with pytest.raises(InvalidTag):
        store.recordings.finalize(owner, identity, closing_manifest())
    with store.read_snapshot() as db:
        kept = db.execute("SELECT body FROM recording_manifests WHERE recording=?", (identity,))
        assert kept.fetchone()["body"] == damaged
    replace_close(store, identity, store.encrypt(b"null", f"manifest:{owner}:{identity}"))
    with pytest.raises((TypeError, AttributeError)):
        store.recordings.finalize(owner, identity, closing_manifest())


def test_a_note_still_waiting_is_answered_over_an_unreadable_close(environment):
    # The bridge asks only whether the recording is closed: it needs no
    # content, so a close that does not open costs its caller nothing.
    _, store, _ = environment
    owner, identity = device(store)["device_id"], str(uuid4())
    for name in ("mic_local", "remote_app"):
        for sequence in (0, 2):
            put(store, owner, identity, name, sequence)
    bridge = MeetingsBridgeService(store, None, lambda: 1.0)
    bridge.notes.request(owner, identity, 1_000, True)
    request = NoteRequest(device_id=owner, recording_id=identity)

    def capture():
        with pytest.raises(MeetingsBridgeError) as refused:
            bridge.read_note(request)
        assert refused.value.code == "note_waiting_transcript"
        return refused.value.numbers["capture"]

    assert capture() == "open"
    store.recordings.finalize(owner, identity, closing_manifest())
    replace_close(store, identity, another_recordings_close(store, owner))
    assert capture() == "closed"
