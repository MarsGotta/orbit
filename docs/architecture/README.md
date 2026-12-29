# Orbit architecture

Orbit is a macOS companion for a personal assistant: a Hermes profile, Claude
Code, Codex or an OpenAI-compatible model, as the hub's agents (Hermes is
optional). This document describes the current implementation; where code and documentation
disagree, correct the documentation against the code.

- **The hub is the single source** of meetings, transcripts, notes and conversations.
  The Mac records and uploads, then reads the hub's results. Any paired Mac
  carries on any conversation: it moves to the Mac that writes, unless a turn
  is under way on another one. The agent's questions (an approval, a
  clarification) reach only the Mac that has it; the hub refuses one, with
  its cause, only when no Mac can answer it. An agent's tools use the Mac the person writes
  from unless the agent names another; each result says which Mac it came from
  (`contracts/hub-v1.md`, «Conversations across Macs» and «Which Mac a tool uses»).
- **One app process on the Mac**, plus child helpers: Orbit.app contains the UI
  and daemon. The Swift helper and control engine are managed by the daemon.
- **Decisions are pure**, in `crates/orbit-core`; effects are adapters.

Details: [process chain](process-chain.md), [local storage](storage.md),
[interface language](interface-language.md), [transcripts](transcripts.md),
[continuous voice](continuous-voice.md),
[installation](../INSTALL.md) and [self-hosting](../self-hosting.md).

## Components

The [Markdown vault](vault.md) owns connector configuration, the
hub's encrypted working copy, its reading index and the `notes` tool group.

| Component | Location | Owns | Must not do |
|---|---|---|---|
| UI | `packages/orbit-ui` (shared views, state and copy) and `apps/desktop/src` (the Mac's frame), React/Vite in WKWebView | Views and English/Spanish catalogue copy in `packages/orbit-ui/i18n/` | Business decisions, hub traffic, `@tauri-apps/*` imports outside `apps/desktop/src/bridge/` |
| Tauri shell | `apps/desktop/src-tauri` | App instance, window, tray, floating call panel, commands and daemon thread | Business rules or separate signal handlers |
| app-core | `crates/orbit-app-core` | In-memory daemon client, topic subscriptions, reads, commands, view projections, generated TypeScript and updater (release manifest and installer download) | Open the store, talk to the hub or depend on Tauri |
| Daemon | `crates/orbit-daemon` | Capture, durable state/jobs, helper/engine lifecycle, hub connection, Keychain, privacy stop and assistant bridge | Cache hub meetings/notes/conversations, decide presentation or hold provider credentials |
| Native helper | `native/macos`, `OrbitNative --stdio --managed` | macOS effects and global shortcuts | Network, launch a daemon, or create another managed-mode icon/login item/instance lock |
| Control engine | Bundled `cua-driver` 0.28.2 | Its declared computer-use tools | Network access or arbitrary executable/socket selection |
| Hub | `server/orbit_hub`, Python/FastAPI | Pairing, devices, chat, durable audio, transcription, turns, notes/templates, dictionaries, voices, titles/languages, private notes, transient screenshots and assistant bridge | Keep a calendar copy or expose remote administration |
| Hermes (optional) | Outside this repository; only for an agent of kind `hermes` | That agent's identity, sessions, own STT and TTS, models and provider credentials | Receive the Mac's device credentials |
| Translator | `server/orbit_mcp`, launched over stdio by Hermes, by the hub for an `openai` agent, or by a vendor agent | Assistant tools, signed private hub requests and result validation | Contact the Mac directly |
| Meeting transcriber | Operator-configured OpenAI-compatible service | Recognize meeting audio | Receive plaintext HTTP audio outside loopback |
| Note model | Operator-configured `[processing]` service | Write notes from transcript, private notes and meeting metadata | Receive meeting audio |
| Update origin | Optional build configuration | `latest.txt`, packages and `install.sh` | Assume a shared operator's download host |

The native helper handles microphone/system/app audio, VoiceProcessing for calls,
TTS playback, TCC permissions, EventKit, global shortcuts, local speech recognition,
window screenshots/selected text, microphone-using app observations and its own
privacy latch. `orbit-mcp` exposes `orbit_devices`, `orbit_windows`,
`orbit_screenshot`, `orbit_look`, `orbit_selected_text`, `orbit_control_tools`,
`orbit_perform_action`, `orbit_action_result`, `orbit_calendar`,
`orbit_meetings`, `orbit_transcript`, `orbit_note`, `orbit_files_list`,
`orbit_files_search`, `orbit_files_read`, `orbit_attachment` and, for an
`openai` or official vendor agent, `orbit_skill`.

| Crate | Responsibility |
|---|---|
| `orbit-core` | Pure policies, state and typed contracts, with facts/time supplied |
| `orbit-store` | Encrypted storage; receives its key, never opens Keychain or reads clocks |
| `orbit-ipc` | Typed local transports, paths, configuration and reports |
| `orbit-control` | The control engine's adapter: the verified CUA MCP client, the engine's processes and their cleanup; its decisions are `orbit-core`'s; the daemon takes it only through its `control` feature, on by default |
| `orbit-mac` | The effects only a Mac has: the native helper's process, the Keychain, the process's signals and the account's name; the daemon reaches them behind its `mac` feature |
| `orbit-hub-client` | The client of the hub: the device's WebSocket and the HTTP calls made with its credential |
| `orbit-daemon` | Runtime composition, capture, hub, helper and engine; standalone binary is development-only |
| `orbit-app-core` | App client, projections and updater (behind its default `updater` feature), without Tauri |
| `orbit-desktop` | Tauri shell linking the daemon into the app |

Inside the daemon one actor owns the runtime (`daemon/runtime.rs`): a
coordinator over one handle per domain (the helper, the hub link, transfers,
the assistant, the capture, the audio of meetings, voice notes and calls,
screen sources, the calendar, control of the Mac, notes, call detection, the
meeting question and the assistant's folders). A handle owns its domain's
runtime state and the methods that touch only that state. What crosses
domains stays on the coordinator, including every core decision:
`daemon/kernel.rs` adopts the decision and hands each effect to the domain
that executes it, and `daemon/native_events/` routes each helper event and
answer the same way. A domain uses another only through its handle and its
types; `scripts/check/boundaries.toml` lists the edges between domains, here
and in `orbit-core`'s `transition/`, and the gate refuses new ones.

The state changes only through the kernel. Which way in depends on whether
what happened can still be refused:

- `apply` carries an order out: something asked here that the core may refuse,
  or that has effects or changes the authority. It waits for the disk when
  losing the change would lose data or authority, and undoes an order the disk
  refuses.
- `observe` takes a fact: lost audio, a sealed fragment, what the helper or
  the hub says. It is synchronous, so the audio's path can use it, is saved
  soon and is never undone. It refuses, logs and returns as an error an event
  with effects or a change of authority. `adopt_fact` is the same without the
  save, inside a decision or a stop that saves later.
- `say` says a notice. It decides nothing, so it is not an event; the next
  decision saves it.

Stops are the exception (`daemon/stops.rs`): they adopt the core's decision
before anything is saved or retired, because a disk that refuses must not keep
the microphone open. While the daemon starts there is no kernel yet:
`startup/service.rs` takes a stop on its own copy of the state.

Elsewhere the state can only be read: `daemon/kernel/held.rs` does not let a
write compile. The functions it offers to change it, the files that use them
and why are in `scripts/check/boundaries.toml`, which the gate checks. The
views (`State::views`), shown and never saved, belong to each domain.

On the server, the translator (`server/orbit_mcp`) is built on the hub
(`server/orbit_hub`) and never the reverse: what both use, such as which Mac a
name means (`device_names.py`) or the variables an `orbit-mcp` is launched with
(`assistant/translator_launch.py`), is the hub's, in modules light enough for a
process started per assistant. `scripts/check/hub_boundaries.py` keeps it that
way: no import cycle between modules, counting the imports inside functions;
`orbit_mcp` imported only by the hub file that serves its tools; and no module
using another's private (`_name`) names. `scripts/check/hub_boundaries.toml`
lists each exception with its reason.

## Boundaries and contracts

| Boundary | Transport | Contract |
|---|---|---|
| UI ↔ shell | Tauri `orbit_snapshot`, `orbit_read_sessions_page`, `orbit_read_session_messages`, `orbit_agent`, `orbit_send`, `orbit_panel_send`, `orbit_report`; `orbit://feature/<feature>` events | ts-rs types from app-core in `packages/orbit-ui/bridge/generated/` |
| app-core ↔ daemon | In-process `Call`/oneshot and a `watch` per topic | `orbit-core/src/topics/`, `reads.rs`, `protocol.rs`, three-valued `Knowledge` and typed `Refusal` |
| Daemon ↔ helper | Two private inherited pipes, NDJSON | [Native protocol](../../contracts/native-v1.md) |
| Daemon ↔ engine | MCP JSON-RPC via `cua-driver mcp --embedded` stdio, proxy to a private socket | [CUA](../../contracts/cua-v1.md), [control policy](../../contracts/control-policy-v1.md) |
| Daemon ↔ hub | HTTPS and WSS `/v1/ws` with device token | [Hub protocol](../../contracts/hub-v1.md) |
| Translator ↔ hub | HMAC-signed private HTTP routes for device requests/results and meetings | [Hub protocol](../../contracts/hub-v1.md) |
| Hub ↔ assistant | Typed `AssistantBackend` and `SpeechBackend` interfaces; Hermes over `/api/ws` JSON-RPC and HTTP audio endpoints | `server/orbit_hub/assistant/`; [setup](../self-hosting.md) |
| Hub ↔ transcriber | `POST <endpoint>/v1/audio/transcriptions` | [Transcripts](transcripts.md) |
| App ↔ update origin | HTTPS | [Release manifest](../../contracts/release-manifest-v1.md) |

Boundary limits have their purposes in source:

- The development/acceptance `orbit.sock` request line is at most 1 MiB
  (`MAX_IPC_LINE_BYTES`). Each topic/read has its own bound; transport allows
  the largest plus envelope. Voice-note audio replies allow 12 MiB for Base64
  (`orbit-ipc/src/ipc/budget.rs`). Producer limits also apply in memory;
  `Absent { TooLarge }` preserves its counts.
- Helper lines: 6 MiB; 64 commands waiting for the helper's main thread (past
  them a command is refused `native_main_thread_busy` and the channel stays
  open; stops have 16 more) and 2 MiB pending output. Heartbeat every 2
  seconds; capture stops after 6 seconds without one.
- Engine frames: 1 MiB; daemon requests normally have a 5-second timeout.
- Hub: Mac outgoing JSON frames are at most 128 KiB; the Mac's incoming hub
  JSON frame/ordinary HTTP response bound is 1 MiB. Audio has separate limits.

Shared constants and their copy checks are registered in
`contracts/constants.json` and `scripts/tests/test_constants_copies.py`.

## Process lifecycle

```text
Orbit.app/Contents/MacOS/Orbit
 │  UI + shell + app-core
 │  app-core ── Call / watch ── daemon thread "orbit-daemon"
 ├─ Contents/MacOS/OrbitNative --stdio --managed
 ├─ Contents/Helpers/Orbit Engine.app/Contents/MacOS/cua-driver serve --socket <data>/cua/driver.sock
 └─ Contents/Helpers/Orbit Engine.app/Contents/MacOS/cua-driver mcp --embedded --socket <data>/cua/driver.sock
 daemon ── HTTPS + WSS ── hub ── agent (Hermes profile, Claude Code, Codex or OpenAI-compatible model) ── orbit-mcp
```

Startup waits up to 15 seconds for daemon readiness; `daemon.lock` prevents two
daemons over the same data directory. Every quit route sends `Shutdown` once
and joins the thread for at most 17 seconds. SIGTERM/SIGINT belong to the daemon.
Unexpected daemon exit relaunches the app, and a recording that was live
resumes; a daemon that falls in its first minute closes the app instead.
Closing the window only hides it and never stops recording.

The engine starts when Accessibility and Screen Recording are granted, the
helper is connected and privacy is rearmed; no hub or pairing is required.
Privacy stop, permission withdrawal and exit stop it. An unknown permission
does not start or stop it. See [process chain](process-chain.md).

## Data flows

### Meeting

Start from a calendar event, `⌃⌥M` or the recording prompt after a call app has
used the microphone for 3 seconds (`CALL_CONFIRM_MS`). A recording accepted from
call detection stops after the app releases the microphone and a visible
countdown expires. A manually started recording does not stop for that reason.
No recording stops at its calendar event's end or at a duration ceiling.
After two minutes below the call speech threshold (500 RMS S16) in both recorded
sides, Orbit asks whether to
keep recording; thirty seconds without voice or «Seguir grabando» finishes
through the normal audio drain and save. A muted microphone is ignored. Missing,
delayed or unknown samples keep recording; the window never decides a stop.
See [silence questions](silence-questions.md). While the hub does not answer,
the recording continues: sealed chunks wait on the Mac and are
uploaded when the hub answers again.

1. The helper supplies `mic_local` and `remote_app` PCM. The daemon seals an
   encrypted chunk per track per second and its `chunk_upload` job.
2. `PUT /v1/chunks/{id}` sends capture metadata; the hub acknowledges only after
   durable storage. The Mac releases confirmed meeting audio.
3. The hub groups contiguous track audio, transcribes it and emits
   `recording.changed`. The daemon advances the `notes` topic revision; app-core
   rereads the list or open document/turns from the hub.
4. `POST /v1/recordings/{id}/finalize` records closure. The final pass and note
   worker process the stored audio/transcript; later changes emit the same event.

Recording works offline. Private notes stay in a local durable queue until
`PUT …/private-notes` is confirmed, and note edits, titles, speaker names,
languages and template orders wait in the notes outbox until the hub answers:
one lane per meeting, so a meeting the hub refuses or does not answer never
holds another one back (`daemon/recording_notes/outbox.rs`). All transcript consumers, including assistant
tools and note generation, use `server/orbit_hub/meetings/turns.py`.

«Terminar sin guardar», while recording or paused, stops the capture without
closing it: what drains is dropped, no chunk of it goes up, its audio leaves
the Mac and no note is written. «Borrar reunión» deletes a saved meeting.
Both go to the hub as `DELETE /v1/recordings/{id}` from the notes outbox,
also after the hub was away or the Mac restarted, and the hub deletes the
recording and all made from it in one transaction ([storage](storage.md),
[hub protocol](../../contracts/hub-v1.md#deleting-a-recording)).

### Writing while the agent works

While a turn is under way (or the agent's question, or a voice note being
recorded or transcribed), «Enviar» and Enter still send: the message waits on
this Mac, «En cola» above the composer, instead of being refused as busy. The
queue (`AssistantState::queue`, `orbit-core/src/transition/assistant/queue.rs`)
is durable, encrypted in the `settings.snapshot` row beside the turn, and holds
at most `MAX_QUEUED_MESSAGES` (4) messages across every conversation, the one
it sent that the hub has not kept yet included; past it «Enviar» says so with
the numbers. Each message keeps its own id, text, files and the conversation it
was written in, and is sent only there; under «En cola» a line counts those
of other conversations and lists them, each removable from there, so none waits
unseen (one whose conversation is gone would otherwise hold its place). The Mac keeps its own queue
and sends one message at a time; the hub's waiting turns (`MAX_WAITING_TURNS`)
are not used for it.

The next message leaves when the turn has ended (completed, failed or
interrupted) and the daemon has finished with it: read aloud, a meeting
question followed (`AssistantHandle::queue_moves`, after each hub event, assistant order
and voice result). One per turn, in the order written, as an ordinary
`chat.send` with the message's id. «Enviar ya» interrupts the turn under way
as «Interrumpir» does and sends that message at once (`chat.interrupt`, then
`chat.send`); the hub holds that send until the interrupted turn settles.
«Quitar» removes a message unsent. If the hub refuses a message that left the
queue before it kept it (`chat.session` under its id) — `session_busy`,
`turn_outcome_unknown`, `too_many_waiting_turns`, or the link lost meanwhile —
it goes back first with that cause shown, and nothing more of that
conversation leaves until the person sends it now or removes it; it is never
resent by itself. A restart loses the turn under way as before
(`AssistantTurnLostByRestart`) and keeps the queue, which goes on once the hub
is online. The privacy stop refuses writing and sends nothing from the queue.
The queue travels in its own topic (`chat_queue`), since the assistant topic
already carries a turn and its work at their ceilings.

### Voice note and call

Holding `⌃⌥Space` captures a voice note. In the chat, the composer's microphone
button starts one with a click and sends it with the next; holding it talks
while held, and Esc cancels the note without sending it. When the note ends the
daemon stores its encrypted
WAV locally with `upload_allowed:false` (never a meeting's chunk), sends it for
interactive dictation to `POST /v1/audio/transcribe`, then sends `chat.send`
with `client_id` and duration. Once the hub keeps that message (its
`chat.session`), the WAV also goes to `PUT /v1/voice-notes/{message_id}`, and
at each start the notes the Mac already kept go too
([storage](storage.md#voice-note-audio)); the local copy stays.
A note shorter than `MINIMUM_SPEECH_MS` (160 ms, the speech a call turn needs)
is neither stored nor sent; the composer says its length and that minimum.
A note in which the hub hears no words leaves the conversation and its audio
the Mac, with a small line in the composer; it is not a failure. A note that
waits on the Mac (`DurableState::pending_voice`) belongs to the conversation
it was spoken in and is shown and sent only there; one spoken in a new
conversation belongs to the conversation that new one becomes. A failed note
can be discarded («Descartar», after a question in place), which deletes its
audio and its pending upload (`Store::discard_voice_note`). «Reproducir» plays
the Mac's copy, or else the hub's (`GET /v1/voice-notes/{message_id}`, checked
against its sha256 and not kept), so a note plays on any Mac.
The hub asks the conversation's agent; text events return to the Mac. `POST /v1/audio/speech` gets
the spoken response for native playback, and «Escuchar» reads an answer the same
way. The request names the conversation's agent (`agent_id`, to a hub that lists
its agents). The hub reads in the Orbit voice selected for that agent or the
default Orbit voice. Dictation uses the `listening` model in Settings › AI,
or the hub's `[meeting_transcription]` service when there is no selection.
When the transcription fails, «Reintentar
transcripción» sends the stored WAV again; if this Mac no longer holds it, the
refusal says the audio is missing. During a meeting, dictation becomes
a question about that meeting; it does not play the response aloud.

`⌃⌥D` authorizes a call without a duration ceiling. The helper starts VoiceProcessing; the daemon
validates its ACK and every frame's provenance. A pure detector segments turns.
Derived turn audio is kept as a voice note (stored locally and uploaded like
one), while the continuous `voice_call` original is uploaded as a recording; it is not listed as a meeting and gets no meeting note. Barge-in joins
a still-transcribing turn or replaces an already submitted turn, interrupts the
remote response and stops playback. See [continuous voice](continuous-voice.md).

### Meeting wake phrase

During a meeting the helper uses local macOS `SpeechAnalyzer` recognition for
“Oye <name>”, “Hola <name>” or “<name>,”. The hub selects the name (Deimos
by default), advertises it in `ready`, and the daemon retains it for offline
starts and passes it to the helper and UI. Only the question text and its times leave
the helper. Silence of 1.5 seconds or the 30-second question bound closes it.
The daemon validates privacy, connection, busy state, size and meeting window.
The hub adds the last requested minutes of transcript (default 2), bounded to
31 KiB. History retains the question and the Spanish meeting marker rather than
the expanded context. The floating panel follows the response; it is shown
during any recording, started by hand or by a detected call, so the question
can be asked from it.

### Screen and actions

The translator requests a screenshot through the signed hub bridge. For a full
desktop screenshot the engine writes a PNG to an Orbit-owned temporary file;
the daemon reads, deletes and fits it to 1280×1024 and 700,000 bytes. It never
embeds a Retina screenshot in a 1 MiB engine frame. Window requests use the engine
or, if unavailable/invalid, a native window capture.

The daemon uploads the PNG with request ID/hash, then replies with `capture_id`
and scale. The hub delivers the in-memory bytes once. Desktop actions require
a previously delivered full-screen capture; coordinates map back to screen pixels.
An action is recorded as `unknown` before execution. A lost receipt never
authorizes repeating input. The bridge returns `in_progress` and an operation ID,
then a separate read retrieves the outcome.

The daemon serves one bridge request at a time of each kind: the folders, the
screen (windows, screenshots, selected text), the computer's tools and actions,
and the calendar. A second request of a kind in course is refused as busy; one
of another kind, from any conversation, is served meanwhile. A capture's upload
belongs to its request's kind.

### Calendar

`orbit_calendar` sends a signed `calendar_read` request. The daemon reads all
EventKit calendars through the helper in 31-day windows, with remote pages of
at most 96 KiB. The translator walks continuations and joins fragmented invitees.
Calendar permission is the sole consent; there is no hub calendar copy, activation
switch or change to the week currently visible in the app. Missing permissions
are explicit refusals, never an empty calendar.

Calendar work never runs on the helper's main thread, which reads the
daemon's heartbeat and starts and stops audio: EventKit runs on its own actor,
`CalendarController` on another, and `EKEventStoreChanged` on the controller's
queue; the main thread only admits a command and reads the last published
status. In the daemon a read EventKit holds is a pending request with a
deadline, never a wait in the loop (`crates/orbit-daemon/tests/calendar_isolation.rs`).

### Agent configuration

Ajustes › Agentes lists the agents of the status topic. Each read or order of
an agent's personality, skills or access groups is one `orbit_agent` call:
app-core passes an `AgentCall` to the daemon (`Command::Agent`), which sends
it, off its loop, to the hub route `orbit_core::agent_config` names, with the
device token, and answers with the outcome: the configuration, a `SKILL.md`,
done, the hub's refusal (code, HTTP status and scalar numbers) or the Mac's
own refusal (not paired, privacy stop, no link, an answer out of contract).
Nothing of it is kept on the Mac; the screen reads the configuration again
after every order the hub takes. An access switch is configuration and is
sent as it is flipped. Importing a skill reads only the `SKILL.md` at the top
of a folder chosen in WebKit's own file panel, in the web view, when it fits
the hub's ceiling.

### Assistant folders

«Añadir carpeta» in Ajustes asks the helper for the macOS panel (folders only);
the folder chosen there, and the level chosen in its row, are the whole
permission. The helper returns its path and a security-scoped bookmark, which
the daemon keeps in the encrypted store (`assistant_folders_v1`, at most eight
folders); «Quitar» forgets it and its level. Each folder has a level: «Solo
leer» (`read`), where every folder starts, or «Leer y cambiar» (`change`). The
levels are a row of their own (`assistant_folder_levels_v1`, folder id →
level), so an Orbit that predates them still reads the folder list and sees
every folder as read-only; an unreadable levels row leaves every folder at
`read` and says why in its row. Lowering a level is kept at once; raising it
first asks the helper to renew the bookmark (`assistant_folder_renew`), and a
refusal stays in the row with its cause. The control topic publishes each
folder with `accessible`, `unknown` or `unavailable` and its cause, its level
and what is said beside it.

`orbit_files_list`, `orbit_files_search` and `orbit_files_read` send
`files_list`, `files_search` and `files_read` through the signed bridge, in
any folder. Each takes two helper steps: `assistant_folders` opens every
bookmark and resolves the requested path with `realpath` (links and `..`
followed), and `orbit_core::assistant_files::admit` decides, without the disk,
whether that canonical path lies in a folder; only then does
`assistant_files_list|search|read` run on the canonical path, which the
helper reads only while it is still canonical (`O_NOFOLLOW`). A search never
follows a link. Text arrives in pages of 48,000 bytes, a PDF's text (PDFKit)
by pages, and an image fitted by ImageIO into a PNG capture uploaded like a
screenshot. Refusals name the path, where it led and every folder.

`orbit_files_write` (`create`, `replace`, `append`; 48,000 bytes of text at
most), `orbit_files_make_folder`, `orbit_files_move` and `orbit_files_trash`
send `files_write|make_folder|move|trash`, only in folders at `change`.
`assistant_folders` with `entries` resolves each path's folder with `realpath`
and describes its last name with `lstat`, never following it;
`orbit_core::assistant_files::admit_change` decides on the folder and its
level (`folder_read_only` names both), never on a folder's root
(`folder_root`) and never through a link. The helper works from the
descriptor of the admitted folder while it is still canonical: `O_CREAT|
O_EXCL`, a replace written beside the file and renamed over it, `mkdirat`,
`renameatx_np(RENAME_EXCL)` (never over what is there, never between
volumes) and `FileManager.trashItem`: nothing is deleted outright. The hub
journals a change like an action: reserved before the Mac hears of it, never
sent twice, and `unknown` when its answer is lost or late
(`file_change_unknown` on the Mac), to be checked with `orbit_files_list` or
`orbit_files_read` before repeating it. Paths and content never enter the
logs.

## Storage and trust

See [local storage](storage.md) for encryption, retention and recovery.

| Location | Data and lifetime |
|---|---|
| Mac store | Durable current state/turn, jobs, encrypted pending audio, upload receipts, pending private notes and note orders, call preference and the assistant's folders with their bookmarks; no hub history cache |
| Mac data directory | Configuration without tokens, instance lock, engine socket/temporary screenshot, bounded control history and logs |
| Keychain | Storage key and revocable device token |
| Helper | Durable local privacy latch and content-free native diagnostics |
| Hub SQLite | AES-GCM protected content: devices, pairing, conversations with their voice notes' audio, meeting audio, transcripts, notes/templates, dictionaries, voice intervals and meeting metadata |
| Hub memory | Screenshots, at most four per device, at most 300 seconds, delivered once |
| Hermes | Assistant sessions under Hermes retention policy |

The hub has a preventive database/WAL/SHM admission limit, not a physical
quota or deletion policy: `storage_quota_bytes`, or by default what its disk
leaves (half of database plus free space, after 5 GiB; see the
[self-hosting guide](../self-hosting.md#storage)). It tells each Mac what it
uses and what is left, and when it is nearly full. It does not automatically
delete audio or history.

| Secret/boundary | Holder and authority |
|---|---|
| `orbit.sock` in development/acceptance | Mode 0600; both peers validate same-user ownership |
| Helper pipes | Inherited by the managed helper; only local managed traffic can rearm |
| Engine socket | Private 0700 directory under Orbit data; no alternative executable/socket from commands |
| Mac storage key | Keychain `storage` account; development-only file keys require explicit dev mode |
| Device token | Keychain `device` account; hub stores a hash; locally revocable with `orbit-hub revoke` |
| Pairing code | Administrator output, hash in hub; one use, default 300 seconds, allowed 30–600 |
| Hub storage key | Private 0600 file, AES-256 |
| Hermes credential | Private 0600 server file |
| Bridge keys | Hub and translator only, separate 32-byte HMAC keys with route-bound signatures, 30-second clock-skew allowance and replay-rejected nonces |
| Provider credentials | Server only |
| App error reports | Build-time `ORBIT_SENTRY_DSN`; codes/numbers only, with anonymous reporting off by default in Settings |
| Updates | TLS plus manifest hashes; signing/notarization are separate publisher checks |

macOS attributes permissions to Orbit.app and its descendants. Network traffic
cannot clear the durable privacy latch. A remote revocation stop is separate
from the user's durable stop and does not persist through restart. Logs exclude conversation, transcript, note and
credential content.

Without a hub, recording, EventKit, privacy stop, shortcuts and queued private
notes still work. Hub history, chat, dictation, calls and meeting questions need
the connection. The engine may run locally, but the assistant cannot request
its tools without the hub.

## Verification

Run the whole gate described in [CONTRIBUTING.md](../../CONTRIBUTING.md) before integration.
The standalone daemon binary and “Orbit Pruebas” support isolated acceptance
fixtures. Tests against synthetic peers establish protocol decisions, not real
macOS permissions, audio quality, focus behavior, AEC or Hermes acceptance.
