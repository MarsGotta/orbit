# Encrypted local storage

The Mac keeps no copy of hub conversations, meetings or notes. It stores what it
produces and still needs to deliver, plus local voice-note audio, which it also
uploads to the hub (see [voice-note audio](#voice-note-audio)). See the
[overview](README.md) for the hub's ownership. Meeting history is shared across
all paired Macs; [personal meetings](personal-meetings.md) records the read-scope
decisions and how the original recording device remains the storage key.
Conversations are too: any paired Mac reads one and carries it on, and the hub
records the Mac of its last turn as its owner (`sessions.device_id`); a Mac
keeps no conversation of its own.

The hub keeps each voice note's audio with its message, for good and sealed
like a meeting's audio (`voice_note_audio` in the
[hub's storage](../../contracts/hub-storage-v1.md#voice_note_audio)); any
paired Mac reads it back (`GET /v1/voice-notes/{message_id}`, see the
[protocol](../../contracts/hub-v1.md#voice-notes)).

`orbit-store` is an effects adapter. It receives a 32-byte key from the daemon;
it does not open Keychain, read clocks, decide permissions or use the network.
Only the daemon opens it: the storage actor has the sole write connection and
the loop a read-only connection (`daemon/startup.rs`, `daemon/store_actor.rs`).
The UI queries the daemon and never opens the database.

## Files

The data root depends on the app identity; see `orbit-ipc/src/paths.rs` and
`orbit-core/src/orbit_bundle.rs`. Acceptance and normal builds use separate roots.

```text
config.toml               settings, never tokens
orbit.sock                development/acceptance socket, mode 0600
daemon.lock               instance lock
store/
  orbit.sqlite3           SQLite database, plus WAL/SHM
  chunks/                 encrypted file per audio chunk
cua/                      engine socket and temporary desktop screenshot
computer-control.json     control history, at most 256 rows and 256 KiB
logs/                     daemon.log, report-daemon.log, report-app.log, updates.log (1 MiB each)
```

Keychain holds the storage key and device token in accounts `storage` and `device`.
The service is identity-specific (`KEYCHAIN_SERVICE` in `crates/orbit-core/src/orbit_bundle.rs`).
Explicit `--dev` mode uses `development-<account>.key` files in the data root;
non-macOS development requires that mode. There is no production fallback.

## Database contents

| Data | Location | Writer/reader | Retention |
|---|---|---|---|
| `DurableState`: privacy latch/requester, generation, connection, selected session ID, current turn, messages queued while a turn runs, recording/call, pending approval and notices | `settings`, `snapshot` | Actor writes/coalesces; startup reads | Replaced on change |
| Durable queue and receipts | `jobs` | Daemon | Rows remain; terminal states do not revert |
| Audio | `chunks` receipts and `store/chunks/` | Actor seals/prunes; uploaders and local playback read | Meeting chunks removed after authenticated durable hub ACK, or when the meeting is deleted or thrown away; unconfirmed audio retained; voice-note audio retained until the note is discarded or nothing was heard in it, also after the hub keeps its own copy |
| Temporary capture receipts without audio | `records`, `uploaded_chunks:<recording>` | Actor writes on audio release; finalization/recovery read | Until hub confirms closure; not added after closure |
| Private notes awaiting hub | `records`, `recording_notes`, `note-private-<recording>` | Actor writes, hub upload reads | Until the hub confirms that text |
| Note and library orders awaiting hub (edits, ticked tasks, titles, speaker names, languages, rewrites, templates, series, dictionary orders) | `note_outbox`, one row per lane (`meeting:<recording>` or `library`) and target | Actor writes; the daemon keeps a copy to schedule | Until the hub answers; a newer order on the same target replaces the row |
| Call-detection preference | `settings`, `call_preference_v1` | Daemon | Until changed |
| Key check | `settings`, `key_check` | Creation/open | Permanent |

The conversation content `DurableState` holds is the current turn
(`DurableState.turn`), the voice notes waiting for the hub and the messages
the person wrote while a turn was under way (`queued`, at most
`MAX_QUEUED_MESSAGES`, four, across every conversation, each with the
conversation it was written in). Startup reports `AssistantTurnLostByRestart`
if a restart interrupted the turn; the queue survives it and its messages
leave one at a time, one per turn, once the hub is online. A message the hub
refused before keeping it waits first with its cause until the person sends it
now or removes it. Conversation pages come from
`GET /v1/sessions/{id}/messages`.

Pending voice notes belong to one conversation. Before the hub names a new
conversation, only notes spoken in that open view can be adopted. Leaving the
view records an `abandoned_draft` group using its first note's id. Those notes
stay hidden locally; unsent ones are transcribed and sent into their own hub
conversation when the link is available, without navigating the open view.
The hub's history shows delivered messages. A missing delivery receipt leaves
an unconfirmed local note and never causes an automatic resend.

Startup removes session-less joined fragments and refused or empty clips
shorter than `SHORT_REFUSED_VOICE_MS` (three seconds). It deletes their
voice-note audio through the authenticated discard path before saving the
recovered snapshot; a failed cleanup is retried on the next startup. Notes
already assigned to a hub conversation and all other notes are preserved.

### Jobs

`orbit_store::QUEUE_KINDS` declares seven kinds:

| Kind | Purpose | Producer |
|---|---|---|
| `chunk_upload` | `PUT /v1/chunks/{id}` | `seal_chunk` in the receipt transaction |
| `recording_finalize` | Hub closure | `daemon/finalize.rs` |
| `voice_upload` | `PUT /v1/voice-notes/{message_id}`, one per note (`voice-upload-<message_id>`) | `daemon/voice_uploads.rs` |
| `recording_manifest` | Meeting, `voice_call` or `voice_turn` manifest | Commands/audio/call adapters |
| `capture_epoch` | Recording capture epoch | Audio/call adapters |
| `audio_processing_receipt` | Native VoiceProcessing ACK | Call adapter |
| `call_recovery_boundary` | Call interrupted by restart | `daemon/call_recovery.rs` |

Only the uploads and finalize are pending work; the other four are written
`succeeded` and read by identity. Pending states are `queued`, `running`,
`retry_wait` and `unknown`; terminal states are `succeeded`, `blocked` and
`cancelled`. `unknown` requires reconciliation, never repetition of the effect.
`upload_allowed:false` (voice notes) cancels their `chunk_upload` instead of
sending audio: a voice note never goes up as a meeting's chunk.

### Voice-note audio

A voice note's WAV goes to `POST /v1/audio/transcribe` and stays encrypted on
this Mac. Once the hub keeps the note's message, its audio is uploaded too, so
any Mac can play it and a Mac that is wiped loses none: the hub's
`chat.session` for the note's request is that moment (the hub sends it after
the message's transaction). One `voice_upload` job per note goes on the
transfers' worker and retry gate, one at a time, after a meeting's closure and
never while a meeting records; nothing goes while the privacy stop holds.

| Hub answer | Job |
|---|---|
| `200` (also when it already had the same sha256) | `succeeded` |
| `404 voice_note_unknown` | `blocked`, cause kept in its payload; queued again when the note's `chat.session` arrives |
| `409 voice_note_conflict`, `401 unauthorized` or `403 revoked` (a revoked Mac), `hash_mismatch`, `invalid_audio`, size | `blocked` with the hub's code |
| Network, timeout, `5xx`, `507` | `retry_wait`, after the gate's backoff (`507`: five minutes) |
| `404` without a code (a hub up to 0.18.3) | `retry_wait`; no more voice uploads until the next start |

At each start with a paired hub, one pass reads the jobs a page at a time and
gives each kept note (a `voice_turn` manifest that was not cancelled, with its
sealed chunk) its upload if it has none; it logs the counts only (`queued`,
`uploaded`, `unknown`, `failed`, `waiting`). Discarding a note, or one in which
nothing was heard, deletes its upload job with its audio. The local copy stays
after the hub confirms: it plays without the network and «Reintentar
transcripción» reads it. «Reproducir» reads it first; for a note this Mac does
not keep it asks the hub (`GET`), off the loop, up to `MAX_VOICE_NOTE_BYTES`,
checks its sha256 and keeps nothing. A conversation's page says a note can play
when this Mac has it or the hub says `audio_stored`. An Orbit 0.18.3 opening
this store ignores `voice_upload` jobs: its queue traversals only read the kinds
it declares.

### Deleting a meeting

«Borrar reunión» and «Terminar sin guardar» first write a `NoteOrder::Delete`
to `note_outbox` (lane `meeting:<recording>`, target `delete`), so a restart
finishes what was asked (`daemon/recording_notes/deletion.rs`). The order goes
before the meeting's other orders and its private notes, which wait behind
it; a meeting still closing (its capture or its `recording_finalize`
pending) is sent once closed. The meeting leaves the Notes list at once.

`Store::delete_recording` removes what the Mac keeps of one meeting by its
identity only: chunk rows (by `recording_id`) and their files, 256 a step,
unlinked before each commit; their upload jobs; the upload receipts of audio
already released (found by id range, kept unless their authenticated payload
names the recording); the manifest, closure and capture-epoch jobs; and the
`uploaded_chunks:<recording>` records. With `Everything` it also removes the
meeting's outbox lane and its pending private notes. A voice note or a voice
call is refused. A thrown-away recording drops what drains after the stop
(`sealing::seal`), is skipped by the uploads (`UploadView::discarded`), and
loses its audio as soon as its capture is over; everything else goes when the
hub confirmed the delete. A hub without the route (0.11) keeps a saved
meeting whole on this Mac.

### Ephemeral sources and migrations

Window captures, selected text and inventories stay in memory. Core validates
bytes; the daemon builds a receipt and delivers text or uploads the PNG.
Neither content, inventory, progress nor receipt enters the durable snapshot.
A late reply, privacy stop, changed session or generation does not repeat a read.
Legacy `max_source_intents`/`max_source_bytes` configuration is accepted but no
longer used and disappears on save.

Every open adds the `note_outbox` table when it is missing, without raising
the schema version: an older release still opens the store and leaves the
table alone. The obsolete `messages` table is removed on open. Hub meeting/transcript/note
copies are retired; pending private notes remain. Schema 3→4 removes ten unused
vertical namespaces and their known keys/triggers, `action_journal`,
`calendar_copies`, `source_intents` and `sources`. Unknown keys/namespaces are
preserved. Audio/private notes are unchanged. `store/sources/` is deleted after
commit; every open retries interrupted cleanup, rejects a symlink there and
does not recreate the directory.

## Encryption

RustCrypto XChaCha20-Poly1305 uses a random 192-bit nonce and associated data
including record kind and ID. The versioned envelope contains magic, nonce and
ciphertext. Orbit uses the library's cryptography. The key is not in the store;
losing it makes the data unreadable.

SQLite leaves opaque IDs, kinds, roles, sequence/timing/count/state indexes
plaintext. Titles, text, recipients and payloads are encrypted. Indexed state is
checked against authenticated state before returning a job. Logs do not serialize
messages, snapshots or payloads. Production uses `keyring` with `apple-native`,
not a dummy credential backend.

## Durability and recovery

- WAL, `synchronous=FULL`, `foreign_keys=ON`, `fullfsync=ON`,
  `checkpoint_fullfsync=ON` and `trusted_schema=OFF` are configured.
  `Store::open` verifies effective values for the first five and rejects SQLite
  older than 3.51.3.
- A chunk is written to an exclusive temporary file, synced, published without
  replacing an existing file, and its directory synced. Receipt and
  `upload-<chunk_id>` job commit together. A pre-commit crash may leave a valid
  orphan whose header reconstructs both records with the same identity.
  Conflicts do not delete either file.
- `begin_recovery`/`recover_next` traverse chunks in batches to the end,
  reconcile orphans, detect missing originals and retain invalid ones.
  `recover_upload_jobs` makes only immutable interrupted uploads retryable;
  the hub deduplicates by ID and bytes.
- The daemon validates remote identity, hash and `durable`, then records
  `Succeeded` before releasing meeting audio. Unlink/directory sync precede
  the transaction removing `chunks` and keeping closure/recovery facts.
  A crash after unlink may leave a confirmed receipt without a file; recovery
  authenticates that upload receipt and does not count it as lost or upload
  again. Without confirmation, a missing file still counts as lost.
  Cleanup failures are logged/retried without changing upload success.
  Old confirmed chunks are cleaned one at a time when the worker has no
  eligible transfers, including while disconnected.
- Directories are 0700, database/temporaries 0600. Direct destination symlinks
  are refused. This does not protect against root or a same-user process
  manipulating parent directories.
- Linux tests do not establish power-loss safety on physical APFS. Do not copy
  only an open `.sqlite3` file: its WAL is part of the state.

## Schema and bounds

`PRAGMA user_version` is 4. Open authenticates the key before migrating schema 3;
SQL retirement and version change commit in one transaction. Reopening clean
schema 4 does not write. Earlier-than-3 and future versions are rejected with
store name, version and supported range. `open_existing`/`open_reader` require
the current schema and never migrate.

`crates/orbit-store/src/lib.rs` bounds JSON payloads to 1 MiB, chunks to 8 MiB,
and job pages to 500 rows/8 MiB.

## Storage actor

`daemon/store_actor.rs`:

- The loop admits writes through a bounded 8192-operation channel
  (`STORE_OP_CAPACITY`). The actor's sole write connection seals PCM, saves
  snapshots, mutates jobs/receipts (`StoreOp::Run`) and returns typed results.
- Admission order is preserved. No mutation overtakes a previously admitted
  seal, retry or snapshot. Failed sealing is reported before the next operation
  and parked for retry.
- Admitted PCM counts against a 64 MiB reserve (`daemon/sealing.rs`) until its
  `Sealed` receipt; only then does `sealed_chunks` increase. Exhaustion reports
  loss immediately.
- What a change of `DurableState` asks of the disk is decided in one place,
  `DurableState::saving_since` (`orbit-core`, `model/saving.rs`), which names
  every field, so a new one does not compile until it has an answer. *Before
  going on*: the privacy latch, its requester and the generation, the
  connection, the conversation and its agent, the agent's question, the queue,
  the voice notes waiting, the turn's own voice note, the recording and the
  call. *Soon*, without waiting: notices and the request in flight. *Nothing*:
  the answer as it arrives and written text, which are the hub's, and what a
  restart clears or counts again.
- The daemon's kernel (`daemon/kernel/persist.rs`) asks it after each decision
  against the last state it handed to the writer. `Persisted::save` waits for
  the disk and `Persisted::save_soon` does not; nothing else in the daemon
  saves the state, except the start before the runtime exists. An order the
  disk refuses is undone; the end of a turn, which the hub decided, is not.
- A fact (`Runtime::observe`: lost audio, a sealed fragment, what the helper or
  the hub says) never waits, whatever part it changes: a sudden end loses at
  most the last interval of them. The fragments are counted again from their
  receipts, and the hub and the helper say theirs again.
- The writer holds one pending snapshot, always the newest. It writes it at
  once when somebody waits for it; those nobody waits for coalesce at a minimum
  250 ms interval. Admitted audio goes first either way. A refused snapshot is
  tried again every 250 ms until it is written or a newer one replaces it.
  Unchanged snapshots do not create new ciphertext.
- Loop-side reads are bounded: identities, job pages, receipts, authenticated
  chunks, closure counts and pending private notes. They never sync or mutate;
  resulting decisions return through the actor.
