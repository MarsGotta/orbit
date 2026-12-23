"""The audio of each voice note, kept with its message.

A Mac sends the WAV of a voice note after the hub has its message (a user's
`chat.send` with `voice`, whose `client_id` names the note), and any of the
person's Macs reads it back (`PUT`/`GET /v1/voice-notes/{message_id}`). The
audio is the message's and, through it, its conversation's: never a chunk, a
transcription job or a recording, so no meeting lists it and nothing
transcribes it again. It is sealed like a meeting's audio, in the same
database, so the nightly copy carries it.

It is kept for good. The hub deletes no message, and the reference to
`messages(id)` refuses a delete that would leave a note's audio behind.
"""

from ..protocol import HubError

SCHEMA = """
    CREATE TABLE IF NOT EXISTS voice_note_audio (
        message_id INTEGER PRIMARY KEY REFERENCES messages(id),
        sha256 TEXT NOT NULL, size INTEGER NOT NULL, body BLOB NOT NULL);
"""

# The bytes a row holds besides its audio (`Store.ensure_capacity`): its id,
# hash and size, the cipher's nonce and tag and SQLite's record header.
_ROW_BYTES = 256


def _context(message: int) -> str:
    return f"voice-note:{message}"


def _unknown(note_id: str) -> HubError:
    return HubError(
        "voice_note_unknown",
        "The hub has no voice message of the user with this id",
        404,
        numbers={"message_id": note_id},
    )


def _message(db, note_id: str) -> int:
    """The row of the user's voice message whose Mac id is `note_id`, the first
    if a Mac ever stored it twice."""
    row = db.execute(
        "SELECT id FROM messages WHERE client_id=? AND role='user' AND kind='voice'"
        " ORDER BY id LIMIT 1",
        (note_id,),
    ).fetchone()
    if row is None:
        raise _unknown(note_id)
    return row["id"]


class VoiceNoteRepository:
    def __init__(self, store):
        self.store = store

    def put(self, device: str, note_id: str, digest: str, body: bytes) -> tuple[dict, bool]:
        """Keep `body`, a WAV whose SHA-256 is `digest` (the route checked both),
        as the note's audio; the same audio again writes nothing.

        Returns the reply and whether this call stored it (`False`: it was there)."""
        with self.store.transaction() as db:
            active = db.execute("SELECT revoked FROM devices WHERE id=?", (device,)).fetchone()
            if active is None or active["revoked"]:
                raise HubError("revoked", "Device revoked")
            message = _message(db, note_id)
            kept = db.execute(
                "SELECT sha256 FROM voice_note_audio WHERE message_id=?", (message,)
            ).fetchone()
            if kept is not None and kept["sha256"] != digest:
                raise HubError(
                    "voice_note_conflict",
                    "The hub already keeps other audio for this voice note",
                    409,
                    numbers={"sha256": digest, "stored_sha256": kept["sha256"]},
                )
            if kept is None:
                self.store.ensure_capacity(len(body) + _ROW_BYTES)
                db.execute(
                    "INSERT INTO voice_note_audio(message_id,sha256,size,body) VALUES (?,?,?,?)",
                    (message, digest, len(body), self.store.encrypt(body, _context(message))),
                )
        return {"message_id": note_id, "sha256": digest, "stored": True}, kept is None

    def read(self, note_id: str) -> tuple[bytes, str]:
        """The note's audio as it was sent, and its hash."""
        with self.store.read_snapshot() as db:
            message = _message(db, note_id)
            row = db.execute(
                "SELECT sha256, body FROM voice_note_audio WHERE message_id=?", (message,)
            ).fetchone()
        if row is None:
            raise HubError(
                "voice_note_audio_missing",
                "The hub has this voice message but not its audio",
                404,
                numbers={"message_id": note_id},
            )
        return self.store.decrypt(row["body"], _context(message)), row["sha256"]
