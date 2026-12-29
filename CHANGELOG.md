# Changelog

All notable changes to Orbit are documented in this file. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and Orbit uses
[semantic versioning](https://semver.org/spec/v2.0.0.html). The app supports
English and Spanish; labels quoted below may use either language.

## [Unreleased]

## [0.18.9] - 2026-12-29

### Fixed

- What you write while the assistant works is saved at once. If Orbit died
  suddenly, the messages «En cola» were lost, one already sent went again and
  one taken out with «Quitar» came back.
- An answer that has ended ends on your Mac even when its disk refuses to
  write: the conversation used to go on showing it as under way.
- After reconnecting, a question the assistant is waiting for you to answer is
  shown even when your Mac's disk refuses to write. It used to stay hidden.
- When the disk refuses to save a voice note, or the start or the end of a
  recording, that step is undone on disk too. Orbit used to write it later,
  once the disk recovered, and a restart found it as if it had been done.
- A voice note the hub has not taken stays in the conversation, to send again
  or discard, when a turn you sent from another Mac arrives there; it used to
  disappear.
- An answer that ended while Orbit was disconnected is no longer shown as still
  being worked on. If you had asked by voice, the next answer is no longer read
  aloud in its place.

### Changed

- What cannot be lost (a stop, a recording, a call, a voice note) is written to
  disk at once instead of waiting up to a quarter of a second for its turn, so
  the app answers sooner.
- A call or a recording goes on without waiting for the disk to note that some
  audio was lost, or that the assistant starts or ends its answer, so a slow
  disk holds up the audio less. What you say in a call is still saved before it
  is sent.

## [0.18.8] - 2026-12-28

The app only: the hub stays at 0.18.6.

### Changed

- The first run's «Tu IA» step says what your hub's AI does and where: a row
  for each thing, with «✓ En tu hub», «Fuera de tu hub» or «● Sin configurar»,
  and the assistants' voice, which can be chosen there. It used to offer three
  options that said nothing of what the hub already had.
- Another provider is connected and put to use in that same step. Connecting
  one used to leave it saved on the hub with nothing using it; now its card
  goes on to «Usarlo para», with the model, the things it can do and, under
  each, whether your audio or text leaves the hub. Nothing is ticked for you.
- «Listo» has a row for the AI: whether all of it is on your hub, whether part
  of it leaves, or what is still to choose.
- A function without a model says «Tu hub no tiene ningún modelo para esto. Elige
  un proveedor.» It used to speak of the operator's models.
- Ajustes › IA calls each function by what it does for you: «Transcribir tus
  reuniones», «Escuchar tus notas de voz y llamadas», «Escribir el resumen y la
  nota» and «Pasar lo importante a Notas».

### Fixed

- Without a paired hub, «Tu IA» no longer offers providers it could not save:
  it says it needs your hub and takes you to pair it.

## [0.18.7] - 2026-12-26

The app only: the hub stays at 0.18.6.

### Fixed

- Calls work again on macOS 27.3.1. macOS stops a call's audio engine as it
  starts, because its channels change; Orbit answered with a new engine, which
  went through the same, and the call heard nothing and ended after three
  tries. Orbit now starts again the engine macOS stopped, in about 0.05 s
  instead of 2.5 s, and makes a new one only if that one cannot start. The
  limit of three restarts in a row stays.
- Another app's audio process ending no longer makes Orbit forget who is using
  the microphone. macOS sometimes answers for a process that has just ended
  with an error Orbit read as a failure. If the notice offering to record a
  call was showing then, it disappeared for the rest of that call; if a call's
  recording was counting down to its end, the countdown started over. A process
  is now left out once macOS drops it from its list; any other failure is still
  a failure.

## [0.18.6] - 2026-12-25

### Fixed

- An approval or a question from Hermes is no longer cancelled at once when
  the conversation has moved to another Mac. The Mac it came from used to
  refuse it, and Hermes took that refusal as the answer; now only the Mac that
  has the conversation shows it and answers. If no Mac can answer it any more
  (the one that had it lost Hermes or was revoked), the hub refuses it at once
  and says why: no connected Mac has the conversation.

## [0.18.5] - 2026-12-25

### Added

- Each folder you give your assistants has its level, in Ajustes › tus
  asistentes: «Solo leer», where every folder starts, or «Leer y cambiar».
  With «Leer y cambiar» your assistants also create, edit, move, rename and
  send files and folders to the Trash there (`orbit_files_write`,
  `orbit_files_make_folder`, `orbit_files_move`, `orbit_files_trash`); a move
  never replaces anything, and nothing is deleted outright. Choosing the level
  is the whole decision: nothing asks again. Raising it first renews the
  folder's permission with macOS, and a refusal is said in its row. A change
  whose answer is lost is said to be unknown, never repeated: the assistant
  checks the folder first.

### Changed

- What you write while the assistant works is queued instead of refused:
  «Send» and Enter work, and the message waits «Queued» above the box, up to
  4 messages, and goes when the turn ends, one per turn, in the conversation
  where you wrote it. «Send now» interrupts the turn and sends that message at
  once; «Remove» takes it out. A message the hub refuses comes back first with
  the reason, and waits for you. The queue survives quitting Orbit.

### Fixed

- The pairing form, in the first run and from «Emparejar» in Ajustes, takes
  the code `orbit-hub pair-code` gives again: 32 letters, digits, `-` and
  `_`. Since Orbit 0.11.0 it only allowed 6 digits, so no Mac could pair from
  the app. Spaces and line breaks copied from the terminal are dropped, and a
  code outside the hub's 16 to 160 characters is not sent: the field says how
  many it has.

### Compatibility

- Upgrade the hub first, then the Mac. A Mac with Orbit 0.18.4 does not know
  the four changes: it refuses them, and the assistant is told that Orbit on
  that Mac has to be updated. Reading works as before.
- The levels are kept apart from the folders, in a row of their own: going
  back to Orbit 0.18.4 keeps every folder, at «Solo leer».

## [0.18.4] - 2026-12-24

### Changed

- The hub keeps the audio of your voice notes, for good, with their message,
  so any of your Macs plays a note recorded on another, also after the Mac
  that recorded it is formatted. It is never a meeting and nothing
  transcribes it again.
- The Mac uploads the audio of your voice notes to your hub once the hub has
  the note's message, also the notes it already kept, so formatting a Mac no
  longer loses them. The copy on the Mac stays, for playing without the network
  and «Retry transcription». «Play» works from any Mac: a note this Mac does
  not keep plays from the hub, and when there is no audio it says why: neither
  this Mac nor the hub has it, the hub is not connected, the audio is over its
  size with both numbers, or it does not match its sha256. With a hub from
  before this, the audio stays on the Mac and goes at its next start after the
  hub is upgraded.

### Compatibility

- Upgrade the hub first, then the Mac. A Mac from before this does not send
  its voice notes' audio to the hub: their audio stays on that Mac, and plays
  only there. The hub's database gains a table, `voice_note_audio`, that an
  earlier hub (0.18.3) ignores when it opens the database.

## [0.18.3] - 2026-12-23

### Changed

- Any of your Macs carries on any conversation, also one started on a Mac you
  have since formatted or revoked: it moves to the Mac you write from. While a
  turn is under way on another Mac, the message is refused with that Mac's
  name. The assistant's tools use the Mac you write from unless it names
  another, says which Mac each result came from, and when a Mac it names is
  not connected, says so with the Macs that are. Each step and the summary of
  a turn's work name the Mac they used.
- Each step of the agent that used another of your Macs names it («Looking
  at the screen · on Test Mac A»), and so does the folded line of its
  answer; a step on this Mac names none. A Mac the hub says is not connected
  carries a mark that says so, and since when, on hover; a Mac the Mac knows
  nothing of (an older hub, a lost link) has no mark. «That conversation is
  no longer on your hub» replaces «isn't on this Mac».

### Compatibility

- Upgrade the hub first, then the Mac. A Mac from before this can carry on
  another Mac's conversations with this hub, but does not show the Mac of each
  step, the Macs of a turn's summary, or the new `devices` event, which it
  ignores. Neither the hub's database nor the Mac's store changes format.

## [0.18.2] - 2026-12-23

### Fixed

- The calendar, window screenshots and selected text no longer say that
  you stopped Orbit when it did not: while a microphone engine macOS stopped
  restarts (as in a call) or a stop that is not yours cleans up, the Mac now
  refuses with `capture_stopped`, which passes and can be asked again;
  `helper_quitting` and `daemon_disconnected` name the other two causes.
  Only your own stop says `privacy_stopped`.
- A call whose engine macOS stops while the helper's main thread is held no
  longer risks a `no_audio` cut before the helper notices: the helper now
  says `audio_engine_stopped` the moment the engine posts its stop, on the
  engine's own queue, and the call waits as it does for a restart, up to the
  same 10 s from its last frame.

### Compatibility

- Upgrade the hub first, then the Mac: the hub's assistant tools learn the
  helper's new refusal codes `daemon_disconnected` and `helper_quitting`.
  Neither the hub's database nor the Mac's store changes format. The
  helper's new `audio_engine_stopped` event stays inside the app.

## [0.18.1] - 2026-12-22

### Changed

- Dependencies are up to date. The app moves to Tauri 2.13 with its
  clipboard 2.5 and dialog 2.9 plugins, and the Mac's local store to
  rusqlite 0.44 (SQLite 3.55) and chacha20poly1305 0.11; a store written by
  0.18.0 still opens and reads back. The hub takes the latest compatible
  packages, among them FastAPI 0.168, Starlette 1.11, uvicorn 0.58, MCP 2.4
  and cryptography 51.
- The interface uses Kimen 0.14.0. Its default look changes a little:
  reading text is heavier, buttons darken on hover, checked menu rows take
  the selection tint and the select's trigger dips when pressed. The
  declarative interface agents can send gains a few optional properties
  (a compact chart, hidden labels, a textarea limit mode).
- The interface's tooling is up to date: Vite 8, Vitest 5, ESLint 10 and
  TypeScript 6, with CodeMirror, React and the other libraries on their
  latest compatible releases.

### Fixed

- The real test's check 25 no longer stops when an app's audio process ends
  while the remote speaker checks the route: macOS 27.2 answers such a read
  with `'who?'` instead of `'!obj'`, and can answer before the process leaves
  CoreAudio's list. A failed read is skipped only when its object leaves that
  list within 50 ms; one still listed fails as before.
- A call, a meeting or a voice note no longer loses its microphone when
  macOS stops the audio engine without a change of device (the hardware's
  rate or channels changed, as a call's voice processing did 0.3 s into its
  start): nobody started the engine again, so a call was cut as
  `voice_processing_state_lost` and a meeting's or a note's microphone stayed
  stopped. The same stream now starts again in its mode, with a hole named
  `audio_engine_restarted`, and a voice note goes on across it instead of
  being cancelled as a change of device. Only a loop ends it: a fourth stop
  in a row, each within 5 s of the restart before it, ends it as
  `audio_engine_stopped_again`, so a rate change and its return 2 s later
  no longer cut a meeting. The watchdog's other cuts say whether voice
  processing was off, bypassed or lost its playback reference.
- The real test's check 12 no longer hangs up a call the moment it listens:
  it waits until the daemon has heard a frame (`call_heard_audio`, new in
  the assistant topic), so an engine macOS restarts as the call starts
  (2.3 s measured) no longer reads as a call that heard 0 frames, and it
  says when the engine restarted. The helper's diagnostics name a
  microphone without a declared purpose, a call's, `none` instead of
  `unknown`.
- A call whose engine macOS stops as it starts is no longer cut as
  `no_audio` while the helper restarts it (3.29 s measured, over the 3 s
  rule): the helper now says `audio_engine_restarting`, the call waits for
  the restart's audio and stops only after 10 s without a frame, as
  `audio_engine_restart_unfinished`. The helper's `no_capture_frames` no
  longer counts a slow start or a stream it is stopping or restarting.

### Compatibility

- Upgrade the hub first, then the Mac. Neither the hub's database nor the
  Mac's store changes format. The helper's new `audio_engine_restarting`
  event stays inside the app.

## [0.18.0] - 2026-12-05

### Added

- Each API assistant can choose its own provider and tools-capable model
  from Orbit's AI catalogue. Claude Code and Codex offer their runtime
  models and a runtime default in the assistant's settings.
- Anthropic is available as a meeting processing provider. The hub reads its
  model catalogue, encrypts the API key and adapts structured output schemas.
- External assistants can claim turns, stream text, save replies and receive
  Stop requests through [agents-v1](contracts/agents-v1.md). With permission,
  they can attach a Kimen surface to their reply, receive validated clicks as
  new turns, and discover and call authorized Orbit tools. Native approval
  and clarification cards show when the assistant receives the user's
  decision. Assistants can look up the recorded outcome of a Mac action if
  its response was lost. The contract kit exercises the API with an
  [echo agent](integrations/example-agent/echo.py).
- [Hermes Agent](docs/hermes-orbit.md) and [OpenClaw](docs/openclaw-orbit.md)
  connect through `agents-v1` plugins. An existing Hermes assistant can use
  the plugin for new conversations while earlier conversations keep their
  WebSocket sessions. Its name, wake phrase and Orbit voice carry across.
- Settings › General saves a response language, tone and notes about the
  person on the hub. Add, edit or remove instructions from the chat header.
  Claude Code, OpenAI-compatible agents and compatible `agents-v1` connectors
  receive the current settings with each new turn. Set Codex instructions
  before the first message. Codex reads the settings when its thread opens
  and keeps them when it resumes. Hermes WebSocket sessions keep their own
  system context.

### Changed

- Settings › AI chooses the listening provider and model for dictation. With
  no selection, the hub uses its meeting transcription service. Read-aloud
  uses the assistant's selected Orbit voice, with the default as a fallback.
  Each assistant can preview an Orbit voice in its settings.
- Avatars, status badges, progress cards, radio lists and matching icons use
  Kimen. Orbit's theme provides stronger text and control contrast in light
  and dark appearances and applies Orbit's colors to generated chat surfaces.
- The add-assistant dialog, attachment viewer and reply editor use the same
  dialog controls.
- [Hub-v1](contracts/hub-v1.md) documents the voice, preference and conversation
  instruction APIs. [Hub storage v1](contracts/hub-storage-v1.md) describes the
  new records for external agents, voices and conversation settings.

### Fixed

- With `claude-haiku-5-5`, including through an OpenAI-compatible provider,
  vault distillation automatically budgets 12,288–32,768 output tokens based
  on public transcript size. An explicit `max_completion_tokens` overrides
  that default. `max_distillation_completion_tokens` takes precedence for
  distillation and can be set for any model.
- Vault distillation asks for exactly one meeting note, an explicit frontmatter
  type on new notes and cited property patches when stored values change.
  Anthropic's response schema enforces required non-empty text. Distillation
  supports up to 32 transcript quotes per text patch and 20 per property
  patch for review and Markdown citations.
- Vault review refusals identify the schema field and rule, with measured
  values and limits where available. A proposal with the wrong number of
  meeting notes reports the count. A truncated answer reports the tokens
  used and the output ceiling.
- Orbit records a command blocked by the local privacy stop as an intentional
  stop and still offers local rearm where it explains the refusal.
- When a completed transcript is empty, the hub skips the notes model and
  records a terminal `failed` note with cause `no_speech`, logged at `INFO`.
  Orbit shows a no-speech notice in the meeting and the list. The user can
  retry note generation or transcription.
- macOS packaging requires the pinned pnpm version and reports the cause of
  third-party license listing failures.
- The hub answers parked external-agent mailbox polls during graceful
  shutdown and preserves cursor replay after restart.
- Selects in generated chat surfaces use native controls on macOS 15 when
  WebKit lacks CSS anchor positioning. They submit the same action and values.
- Escape finishes closing dialogs before focus returns.
- The hub includes the provider HTTP status in processing and AI discovery
  logs. When processing fails and a note will not be retried, the hub reports
  the cause and attempt count to the operator, including to Sentry when
  configured, without meeting or provider response text.
- The Mac real-test harness selects audio devices by ID and falls back when a
  previous device disappears during restoration. If another process is
  reading a fixture input, the remote playback refusal names the process and
  the devices it is reading.
  Its voice-note report keeps the captured duration and transcript when word
  recall falls short. The test hub configures transcription, listening, note
  and vault models and a default Orbit voice from the test server's
  environment, with Anthropic support for notes and vault distillation.

### Compatibility

- Upgrade the hub first, then the Mac. A Mac 0.17.x can keep using chat with
  the 0.18.0 hub and use calls and voice notes once hub audio is configured.
  The [contract kit](contracts/kit/test_external_agent.py) simulates Mac 0.17.1
  audio requests and verifies that an assigned Orbit voice works across
  Hermes transports.
- After activating the 0.18.0 hub, check `orbit_voice_startup` for any agent
  that used Hermes speech on 0.17.2. The code `hermes_voice_retired` means
  Orbit has retired Hermes speech. If `voice_id` is null, add a provider
  with an OpenAI-compatible `/audio/speech` endpoint, choose a speech model
  and save the provider's voice name as an Orbit voice. Set it as the default
  or assign it to the agent. On Mac 0.18.0, add the voice and set the default
  in Settings › AI, or select it in the assistant's settings.
  You can also use the [paired settings API](contracts/hub-v1.md) as soon as the
  hub is upgraded. Until a voice is assigned or a default is set, read-aloud
  for that agent returns `speech_not_configured`. The same event also flags
  retired `[agents.speech]` and AI speech settings. See
  [voice setup](docs/self-hosting.md#dictation-and-orbit-voices).
- In Settings › AI or through the paired API, choose the models for meeting
  notes and vault distillation independently. To use Anthropic, add it as a
  provider with an API key and select a model from its catalogue for either
  function.
- To enable an external agent, use `orbit-hub agents add-external` with the
  permissions it needs and give the connector the resulting credential. For
  an existing Hermes agent, use `orbit-hub agents attach-external`. Verify
  that the plugin connects, then set `hermes_agents_v1_agent` and restart
  the hub to route new conversations to it. Keep the WebSocket service for
  existing conversations.

## [0.17.2] - 2026-12-03

### Added

- Codex agents can use `emit_ui` and `ui_components` to put an interface in
  the chat. The hub binds each emission to the current Codex conversation
  and turn.

## [0.17.1] - 2026-12-03

### Fixed

- The first Shift+Tab in a dialog with buttons at its foot, such as «New
  recording», reaches its last button. Kimen's dialog opened before the foot was
  shown, so the key was swallowed and the focus stayed on «Close».

## [0.17.0] - 2026-12-02

### Added

- Assistants can put an interface in the chat. With the MCP tools `emit_ui`
  and `ui_components`, an OpenAI-compatible agent or Claude Code sends a small
  declarative document (cards, lists, tables, statistics, charts and form
  controls from Kimen's catalogue) with its answer. The hub checks it against
  the allowed components and its limits (16 KiB, 64 nodes, depth 12, one
  interface per answer, no outside links), stores it encrypted and answers a
  refusal with the path and rule to fix; Orbit draws it under the answer.
  Codex and Hermes refuse it for now (`ui_turn_binding_codex`,
  `ui_turn_binding_hermes`). See `docs/generated-chat-ui.md`.
- A button or form in such an interface sends what the person did back to the
  agent as a new turn in the same conversation (`chat.ui.action`): the hub
  checks it against the stored interface, keeps it in the history as the
  person's action and queues it like a message. Every kind of agent receives
  it.
- Clients opt in with `X-Orbit-Chat-UI: 1` and hubs announce `ready.chat_ui`;
  older Macs keep seeing the answer's text.

### Changed

- Orbit's controls use Kimen 0.9.0 inside its own components, with Orbit's
  look: spinners and placeholders, checkboxes, switches, segmented controls,
  dropdowns, dialogs, popovers, the new-skill menu, notices, the turn's work,
  plan and reasoning, attachments and code blocks. Buttons, tabs, text fields,
  the edit menus and the conversation list keep Orbit's own, because Kimen's
  changed how forms or the keyboard behave.
- The hub's message table gains the columns for interfaces and actions; it
  migrates on start.
- Losing the connection to the hub is a warning, not a failure: an order that
  cannot leave says there is no connection and that Orbit reconnects by
  itself, background reads cut by it are not reported, and it never reaches
  error reports. The top bar keeps saying «No connection to the hub» while it
  lasts. An operating-system timeout counts as a lost connection.
- Error reports say what failed: `upstream_failed` carries the service and the
  HTTP status, and a timeout carries the deadline that fired.
- Assistant names are compared in Settings as the hub compares them, so a name
  that differs only in spaces, accents or letter forms is caught before saving.
- The shared native modules declare iOS 18 support, with a Mac-only compile
  check for the shared Rust and Swift code; the privacy latch uses the app's
  Application Support directory on iOS.
- The code moves without changing what it does: the daemon no longer uses the
  HTTP library directly, agent routes live in the hub client, the page shapes
  and event names of the Tauri channel are generated from Rust, the interface's
  views stop importing each other and a lint rule refuses import cycles, and
  the updater carries its own dependencies.

### Fixed

- After a recording closed, the daemon checked its closure with the store on
  every turn; a slow store then stalled the daemon and the notes list failed
  to load. The closure is now checked once, and a slow store job is logged
  with where it was asked for.

### Removed

- The hub setting `hermes_ws_auth` has been removed. Delete that line from
  `orbit.toml` before starting the upgraded hub.

## [0.16.0] - 2026-11-09

### Added

- Settings › AI adds a third kind of provider, an OpenAI-compatible API, with
  the models you name and what each can do.
- A hub no longer needs Hermes: it can offer only Claude Code, Codex or an
  OpenAI-compatible model. Without Hermes, dictation uses the model chosen in
  Settings › AI or the hub's meeting transcription.
- Each device says what it is and which groups of orders it handles; what it
  does not handle is refused with `device_capability_missing`, its kind and
  the group. A device that says nothing is a Mac that handles everything.
- The hub has its own id, and each installation of Orbit sends its own when it
  pairs. `GET /health` and `ready` carry `hub_id`.
- The hub numbers each meeting change; `GET /v1/recordings/changes?since=N`
  answers what changed after a number.
- `contracts/plugin-v1.md` describes the plugin contract. The hub keeps a
  registry of its plugins, with Notes as the first; the assistant's Notes tools
  come from that registry; and the hub answers `POST /v1/plugins/{id}/call`
  with Notes's nine calls behind it. The engine and the app can carry a plugin
  call to the hub and back (`orbit_plugin`), with their own refusals. No view
  uses it yet: Notes still goes through `/v1/vault/*`.
- Under an assistant turn, the Mac shows the hub's warnings for it (a question
  withdrawn with its cause, an unreadable frame, a trimmed history, an
  unconfirmed turn), up to three.
- `contracts/hub-v1.md` names every route the hub serves, the hub's database
  format is written down, and a contract kit reads a sample database through
  the hub's address alone, including signed requests, meetings, notes,
  distillation, conversations and attachments.

### Changed

- What you say while the assistant is still answering waits for its turn
  instead of being refused, up to four messages per conversation
  (`too_many_waiting_turns`). Interrupts and answers reach the turn they name.
- Dictation belongs to the hub: it is never refused for want of a voice of the
  default agent.
- The hub reads values sealed with or without a key mark and still writes
  today's form, which earlier hubs read.
- The code moves without changing what it does: the interface to
  `packages/orbit-ui`, the hub client to `orbit-hub-client` and the Mac's own
  effects to `orbit-mac`. The computer-control client and the updater are
  Cargo features, on by default, and the helper's path leaves the settings: an
  older `config.toml` that names it still loads.

### Fixed

- Hermes's approvals and clarifying questions (and `sudo` and `secret`
  prompts) reach Orbit again as cards, and the answer goes back to Hermes. A
  newer Hermes sent them as server-to-client requests that the hub did not
  accept, so they were withdrawn and the order was not run.
- Real daemons started by tests die with their test.
- The app no longer ships nine dependencies it did not use.
- The call card no longer counts down an absurd number of hours; it says
  whether Orbit sees your screen and how long the call has lasted.
- The open note is read again when the hub comes back.
- Onboarding no longer takes an iPhone for a Mac.

## [0.15.0] - 2026-11-06

### Added

- Notes distills a meeting into the vault, as a proposal you review first. It
  shows what has to be decided, the notes that change (each can be left out),
  the meeting kept as a source, and each change with its properties, its text
  by section and what was said. You can edit a change before applying it, and
  apply, discard or undo the proposal. When a note and the meeting disagree,
  you choose: the new value, the old one, or both, marked as under discussion.
- Proposals to review appear in the Notes column and home and on the meeting,
  and macOS says when a new one is ready. Orbit asks the hub only after a note
  is ready or a proposal is asked for, and while one is being prepared.
- The hub prepares proposals with the model of Settings › AI, with quotes from
  the transcript, and writes only what you applied. It checks that no note
  changed since the proposal was prepared, keeps the meeting as an unchanging
  source, and writes to a server folder or to Fast Note Sync. See
  [the API and connector guarantees](docs/architecture/distillation.md).
- `SCHEMA.md` may name the vault's `owner`: reviewed changes are verified by
  `human:<owner>`, and Orbit shows them as «Reviewed by you».
- The real test on the Mac has a 26th check: it distills the first meeting
  into an invented vault on the test server, decides its contradiction on
  screen 53, applies, reads the notes, source, index, log and reviewer back
  from disk, and undoes. It does not judge what the summary says.

### Fixed

- A distillation proposal is no longer lost whole over one detail. A small
  local model wrote Obsidian links (`[[Note]]`) and task dates the vault
  cannot read, and each failed the whole proposal. The hub now turns a
  `[[Note]]` or `[[Note|label]]` that names one note of the vault, or one the
  proposal creates, into a Markdown link with its vault path, leaves one that
  names no note as plain words, and removes an unreadable date from a task
  while keeping its text. A new note whose file name has a character the
  vault refuses, such as the colon of «Meeting 10:30», gets a hyphen for it
  (links to it follow); absolute, hidden and `..` paths are still refused.
  A quote the model invented is removed, never shown, and a note whose
  change rests only on invented quotes is left out with
  `quote_not_in_transcript`. A note that still does not validate is left out
  with its cause, which the review shows, and the rest is proposed; links to
  a new note that was left out become plain words. The proposal fails only
  when no valid meeting note is left, with the cause of the first note left
  out.
- «Oye Deimos» opens its question again in Spanish on macOS 27.2. Its
  Spanish transcriber says nothing while it is fed live (its first result
  came 5.4 s after the voice ended), so the phrase was heard late and the
  question sent only at its thirty-second ceiling. In Spanish, when the
  transcriber has said nothing for 3.5 s of voice, Orbit asks it to finalize
  at the pause; a volatile result also stops counting as voice once its final
  result has come. English, whose transcriber speaks live, is unchanged.
- Secret discovery for assistant jails searches every depth. The 16-level
  bound left secret files deeper than that, such as in container layers and
  package trees, readable by assistants. The search now goes outwards folder
  by folder, so the 2,000,000-entry bound, when reached, leaves only the
  deepest folders unread.
- The hub says an incomplete secret scan once, and again only when a later
  scan's result differs, instead of every ten minutes.
- A failed Hermes dictation is logged with the HTTP status Hermes answered, or
  the time limit that fired, as numbers.
- The meetings list is read again by itself, twice within four seconds, when
  it fails for a cause that passes: the hub answering 5xx, a cut answer, or a
  page slower than the app's ten-second call to the daemon after the Mac
  wakes. Only a list that does not recover says it failed, and its report now
  carries the cause's code (`upstream_failed`, `daemon_call_timeout`…).
- Opening a conversation the hub does not keep for this Mac (one from the
  other Mac, or one from before the hub was restored or this Mac paired
  again) says «That conversation isn't on this Mac» instead of a generic
  failure, and it can still be read.
- A read that timed out reports which wait it was (`operation`, such as
  `session_list`) with how long it waited and its deadline.
- The meetings list is read when the app starts even if the daemon published
  every topic before the app began following them; it could stay unread until
  the next change.
- macOS says a meeting's proposal is ready even when the note was ready before
  the hub had started the proposal. Orbit reads again every ten seconds, for
  at most five minutes, until the hub lists it.
- The distillation copy credits Orbit, which prepares it with the model of
  Settings › AI, instead of the assistant's name.
- The app no longer calls the hub's transcription model «Whisper»: it says
  «Your hub's model», and Settings › AI names it as the operator configured it
  in `[meeting_transcription] model`. The wire value stays `whisper`.
- Quitting Orbit while a meeting records now delivers it before Orbit
  leaves: its last audio and its closure reach the hub within the ten-second
  closing budget, so the hub writes its note without waiting for the next
  launch. The meeting ends at the moment of the quit. A hub that does not
  answer in time keeps the rest queued on the Mac for the next start, as
  before. Nothing goes up after the privacy stop, and a quit while the hub is
  offline does not wait for it.

## [0.14.2] - 2026-10-30

### Fixed

- The release verifier accepts the app's permission texts in English and
  Spanish (`en.lproj`, `es.lproj`), which the bundle carries since the app
  speaks both languages. It refused every Mac build since then; 0.14.1's was
  the first to reach it. The app is 0.14.1's.

## [0.14.1] - 2026-10-30

### Fixed

- ⌘Z undoes typing in the Assistant composer again. Edit › Undo and Redo are
  always macOS's own; restoring the last deleted note template has its own
  Edit item, «Recover deleted template», with no shortcut. The deletion toast
  keeps its Undo.
- The hub no longer reports a client that hangs up mid-request as an internal
  error, in its log or to Sentry. The privacy shortcut cuts an upload that
  way. It is an info line now.

### Added

- The real test checks the other side of a meeting (check 25): remote speech
  played only into BlackHole 16ch is captured as an application source, kept
  on its own side, and kept while the microphone is muted. Nothing reaches
  speakers or headphones.
- The real test's real keys come from «Orbit Pruebas Teclas», a helper signed
  with Orbit Pruebas's identity that holds its own Accessibility permission.
- A disposable-calendar acceptance script checks EventKit writes through the
  daemon on a «Cedar fixture» calendar, and reports nothing of any other.

## [0.14.0] - 2026-10-30

### Added

- Orbit › Settings… opens Settings with ⌘,. The application menus offer
  recording, a new conversation, transcript search and «Stop everything»,
  disabled when they cannot run.
- View › Hide Sidebar (⌃⌘S, or the button in the top area) and View › Bigger,
  Smaller and Actual Size for reading text, up to 200 %, both remembered on
  this Mac. The recording stays reachable from the panel and the menu bar.
- Appearance offers System again, beside Light and Dark.
- Settings › Permissions shows the notification permission with its System
  Settings pane. «Open at login» shows whether macOS has it enabled, needs
  approval or has it unregistered.
- A layered Icon Composer app icon for macOS 26, from the two-moons symbol;
  the existing ICNS stays for macOS 15. Packaging needs Xcode 26 or later.
- Orbit Pruebas has an owner-only local test bridge for presses, typing,
  visible elements, native menus and window numbers. The released app does not
  contain it.

### Changed

- «Mute» on a recording says it leaves the person's voice out of Orbit's
  recording and that the video call is unchanged. The welcome says how
  assistants act on the Mac and on the hub, and that stopping everything cuts
  them off.
- Notifications go through macOS's own notification center and report
  failures; «Open at login» uses SMAppService. Orbit's old login file is
  retired. Orbit Pruebas has its own identity for both.
- Screen recording and Accessibility are requested from macOS first, then the
  System Settings pane is offered.
- Less work while idle: the helper's stall watch, the recording topic's
  refresh and the floating panel's pointer watch sleep when nothing needs
  them. Each desktop feature is projected once per publication.
- After a hub restart, the first assistant uses the last secret scan when it
  is less than ten minutes old, and otherwise waits up to 126 s for a new one
  instead of refusing after 30 s.
- The real test drives Orbit Pruebas through its bridge, runs in English with
  `run --language en`, and checks the real privacy shortcut, quitting during a
  recording and native editing shortcuts.

### Fixed

- An unreadable CoreAudio query no longer reads as a call ending, so it can no
  longer finish a call's recording.
- Resampling after a microphone route change keeps every frame: upsampling
  44.1 to 48 kHz lost about 3.5 % of the audio.
- One global shortcut taken by another app no longer disables the others,
  privacy stop included; Settings names the one that failed.
- «Hey {name}» in English opens its question again: the recognizer's final
  result starts later than its volatile ones, and the phrase now follows it.
- Closing the answer or skill editor keeps the draft; the floating panel keeps
  a question that was not accepted; meeting-question refusals say their cause
  and limits.
- The floating recording panel takes the height its content needs.
- Hovered filled buttons keep their label contrast; meeting tabs are kept per
  recording; «End without saving» manages focus; the platform scrollbars are
  back; meeting titles collapse repeated spaces everywhere; the hub's remaining
  Spanish diagnostics are in English.
- A stray child process can no longer hang a gate step, and the privacy-stop
  test no longer jams.

## [0.13.0] - 2026-10-29

### Added

- The interface speaks English and Spanish. Settings › General chooses the
  language; by default it follows the first of macOS's preferred languages that
  is English or Spanish, else English. Dates, times, numbers and plurals follow
  its locale, and the choice applies at once. The menu bar, the application
  menus, the macOS notifications, the floating panel, the permission texts and
  what Orbit says aloud follow it too: the wake phrase is «Oye {name}» in
  Spanish and «Hey {name}» in English, with its recognizer in that language.
- A vault's `SCHEMA.md` frontmatter defines its own types, each with a role
  (person, project, meeting, topic, source, journal, note) and an optional
  folder, and renames the project fields Orbit reads (`stage`, `start`).
  Without it, English defaults apply. The app decides by role, not by name.
- macOS notifications say when a recording is cut, comes back or is closed on
  its own.

### Changed

- The vault format is English. Tasks and dependencies use the Obsidian Tasks
  syntax, with a subset of its query blocks. The reader follows OKF 0.2:
  `status` is the lifecycle, the last change is `generated.at`, review is
  `verified`, unknown keys are kept, `index.md` and `log.md` keep their reserved
  shapes, and a note without a `type` is read but marked not conformant. Update
  the hub before the Macs.
- Refusals and failures from the hub and the daemon travel as codes with their
  numbers, and the interface writes them in the chosen language. Their English
  text remains for logs and for an older Mac.
- The assistants' tool descriptions, results and refusals, the instructions to
  models, logs, internal errors and comments are in English. Meeting notes stay
  in the meeting's language.

### Fixed

- A hole in the audio, a damaged frame or a frame in another format never cuts
  a recording: the gap is counted and the capture goes on. A real cut resumes
  with no limit on tries, waiting 1, 2, 5, 10 and then 30 s; only a capture gone
  for two minutes closes it.
- A freshly started capture task counts as running from its start, so the loop
  waits for the frames queued for it under load.
- The meeting list no longer shows voice notes, whose deletion as a meeting the
  store refused forever; a permanent refusal is not retried.

## [0.12.9] - 2026-10-28

### Fixed

- The macOS build compiles again: the app's capability test builds Tauri's
  test context instead of embedding the Info.plist a second time. 0.12.8
  was tagged but never built for the Mac; 0.12.9 carries its fixes.

## [0.12.8] - 2026-10-28

### Fixed

- Texts outside the «Asistente» view name the primary agent, who answers
  them: the floating panel, «Preguntar» in a meeting, «Oye…», Ajustes and the
  palette. Before, they named the agent of the conversation left open. The
  palette's question now goes to the primary too; inside a conversation,
  every text still names its agent.
- «Ajustes › Notas» and the «Notas» section reach the hub again: the main
  window's capability now allows the vault order, which it refused before
  the request left the app. A test checks every order each window's
  interface sends against the real capabilities.

## [0.12.7] - 2026-10-28

### Fixed

- Secret discovery skips folders the hub's user can neither list nor enter,
  such as database volumes owned by another user, instead of failing the
  whole scan and refusing every official assistant. A folder that can be
  entered but not listed still refuses, since its secrets could be opened by
  name without being masked.

## [0.12.6] - 2026-10-27

### Added

- «Ajustes › IA» and the «Tu IA» onboarding step: encrypted hub provider
  credentials, bounded OpenAI-compatible discovery and editable capabilities,
  independent model choices for meetings, listening, speech, meeting notes,
  future vault maintenance and compatible assistants, and explicit off-hub
  privacy notices. Existing OpenRouter credentials migrate on hub startup;
  operator defaults and assistant subscriptions remain available.
- Read-only «Notas»: connect a hub folder or Fast Note Sync, browse the vault,
  read fiches and original Markdown with sources and backlinks, inspect tasks
  and dependency/link maps, and choose the link style and future hub-job model.
  Credentials and the hub working copy are encrypted. Assistants get three
  read tools behind the new `notes` access group. No note writes or model jobs run.
- Choose hub Whisper or MAI-Transcribe-2 through OpenRouter in AI settings,
  with an encrypted, validated hub credential, an explicit audio privacy
  notice, and per-meeting model comparisons.

### Fixed

- Meeting voice separation uses the linked calendar's invitees, excluding the
  owner, as its remote-speaker ceiling. «Volver a transcribir» also separates
  voices again and preserves user names by matching earlier word times; merged
  voices keep the larger named voice and retain the other names as aliases.
  Existing meetings are left alone until retranscription is requested.
- Official assistants mask secret files discovered by name under optional
  `[assistant_tools.jail] secret_roots`, including secrets in a working folder
  within a configured root. Discovery skips dependency and cache trees, bounds
  depth and visited entries, and reports partial scans in Spanish while
  preserving startup and ordinary neighboring files.
- Secret discovery runs in the background at hub startup and every ten minutes,
  caching readable files per root. The first assistant start waits up to thirty
  seconds for discovery and refuses if it is unavailable; warm starts use the
  cache and skip deleted files. Registered discovery bounds now accommodate the
  measured service tree with room for growth.

## [0.12.5] - 2026-10-27

### Added

- Mac action history keeps the requesting assistant's hub-authenticated identity
  and display name. Settings shows the author on each attributed action when
  more than one assistant appears in the history; older hubs and stored entries
  remain readable without a name. Retention fits both the existing row count
  and file size budgets, evicting the oldest entries as needed.

### Fixed

- Capture task restart exhaustion preserves audio already accepted by its
  channel and hands it to the daemon loop before later fallback events.
- The installer log parser test isolates its shell, tools, environment and
  scratch directory; failed fixture installs report status, output and log.
- Every paired Mac sees the personal hub's meetings, notes, transcripts and
  previous-meeting tasks, including meetings recorded by revoked devices.
  Renaming, deleting, retranscribing and correcting them works from any Mac;
  recordings keep their original device storage keys. Reuniones names the
  recording Mac when the hub has several, and explains where pending audio
  must be uploaded. Assistant reads share the same history and preserve
  meetings that start together across paginated results.
- Assistant sign-in distinguishes an explicit subscription requirement and names
  the eligible ChatGPT or Claude plans in Spanish.
- Reopening a handed-over conversation restores its continuation line from the
  hub's message read, without enlarging the conversation list. Paired Macs can
  list and read the owner's conversations across devices.

## [0.12.4] - 2026-10-26

### Changed

- Calls and meeting recordings have no four-hour ceiling or ten-minute warning.
  Calls ask after 30 seconds without conversation or assistant work and hang up
  after 15 unanswered seconds; short presence replies stay local. Recordings
  ask after two minutes of quiet on both sides and finish and save after 30
  unanswered seconds. Voice or «Seguir» keeps them going; missing observations
  keep a recording open. Muting the microphone counts only the meeting audio.
  Recording silence uses the call speech threshold (500 RMS S16), so ordinary
  room noise does not keep a forgotten recording open. Mac real-test check 19
  verifies an unanswered question saves the meeting and its hub chunks.

### Fixed

- Pending silence questions survive missing or stale audio without repeating or
  restarting their answer window. Recordings close only on fresh quiet after
  expiry; positive voice or «Seguir grabando» keeps them going. Call questions
  likewise wait for usable observations, and noise cannot answer them. Their
  notices are waiting questions, rather than failures.

- Meeting transcripts keep each track's utterances whole during overlapping
  speech and short interjections, including in already recorded meetings.
  Pauses longer than one second start a new turn only when another voice
  speaks during the gap; monologues retain the minute paragraph window even
  through long pauses. Saved corrections, voice names and named-turn
  intervals remain attached to their words in the app and assistant reads.
- Conversations can be opened or started while another assistant turn continues
  on the hub. Returning restores its live answer, pending permission or question;
  the conversation list marks turns waiting for their owner. Voice notes still
  being recorded or transcribed explain the wait without an error code. Vendor
  retries appear as waits instead of «está pensando…».
- «Nueva conversación» starts without notes from earlier new-conversation
  views. Unsent notes stay on this Mac and reach their own hub conversation
  when delivery becomes possible, without changing the open view.
- Joined call fragments leave no failed note; their audio remains in the
  next turn. Refused or empty clips shorter than three seconds disappear
  silently, while longer refused notes keep «Descartar». Loading saved state
  removes old session-less fragments of these kinds and their local audio.

## [0.12.3] - 2026-10-26

A hub-only release: the Mac app stays at 0.12.2.

### Fixed

- Hub Codex assistants disable account plugins/connectors, browser/computer
  integrations, external hooks, automatic installs and approval reviewers at
  startup and every thread start/resume. Cached plugins are ignored, ancestor
  project configuration stays untrusted, and connection retries are finite.
  Codex and Claude turns can remain silent while reasoning without a hub
  inactivity deadline.
- Claude assistants explicitly disable claude.ai connectors, exclude user and
  project settings/plugins/hooks, and retain only Orbit's configured MCP and
  its SDK permission hook, while preserving subscription sign-in.
- Codex provider connection failures retain their structured cause and HTTP status.

### Upgrading

- Republish the hub to install the complete pinned official Codex CLI package,
  including `codex-code-mode-host`, package metadata, bundled paths and resources.
  Publication verifies its checksum and every file before sealing the release.
  Upgrade the hub first; the Mac protocol is unchanged.

## [0.12.2] - 2026-10-26

### Fixed

- Short Mac actions can return their durable result in the first tool call.
  The hub waits up to 2.5 seconds, configurable with
  `device_bridge.action_inline_wait_seconds`; slower actions keep their
  operation id and the existing result lookup.
- Speaking over a call answer pauses its reading at detected speech onset.
  Words cancel that reading; noise resumes it without creating a turn. Short
  candidates preserve carried audio, including the start of a joined turn.
- Long answers are read in sentence parts, advancing on playback receipts.
  Interruption cancels the remaining parts and the next answer stays audible.
  The daemon and bundled native helper must be upgraded together for pause/resume.

### Changed

- Assistants added from Orbit use Anthropic's official Python Claude Agent
  SDK and the official Codex app-server. Streaming, activity, approvals,
  clarifications, stop, account sign-in and the plan-limit handover keep the
  existing hub/Mac contract. Third-party ACP adapters are removed.
- Claude and Codex assistants can be added from Orbit without hub tool tables.
  Claude uses the CLI bundled with Claude Agent SDK 0.2.174; hub publication
  ships official Codex 0.164.0 after checking its pinned SHA-256. The hub
  generates MCP configuration and private bridge keys; existing tool overrides
  still work. Missing tools name their path and cause and suggest republishing.
- Official assistants work on the hub with their own tools, in a working
  folder chosen on their page in Orbit, inside a required bubblewrap jail.
  - Host files are read-only. Hub and owner credentials and control sockets
    are hidden, and `/tmp` and `/proc` are private. Only the working folder
    and the vendor home can be written.
  - Startup and hub publication fail closed if the jail cannot be created.
  - Each assistant has separate read-only MCP bridge credentials, bound to
    its authenticated identity.
  - Commands and edits request Mac cards (Codex `untrusted`, with its
    internal sandbox disabled). Claude's local reads and searches, and its
    own to-do list, tasks and subagents, don't.
  - Working folders reject protected paths, the owner's home and the
    installed hub code.
  - **Trabajó…** keeps the commands and the edited filenames.
  - The self-hosting guide documents the remaining limits: vendor approval,
    credentials, network and later execution.
- Hermes setup copy explains that assistants are created on the hub from a
  Hermes profile and then appear in Orbit.

### Upgrading

- **Self-hosters: upgrade the hub first.**
  - `[acp_adapters]` becomes optional `[assistant_tools]` overrides.
  - Publishing the hub supplies the official tools; Node ACP packages are
    no longer needed.
  - Existing `orbit_mcp_config`, `env`, agent ids and account folders keep
    working.
  - Manually configured vendor agents use `kind = "claude-code"` or
    `kind = "codex"` and drop `agent`. Adapter-specific flags must be removed.
  - Some old adapter conversation ids can't be resumed by the vendor; their
    stored Orbit history stays available.
  - See the self-hosting guide.
- **The hub host needs bubblewrap.** It must be able to create unprivileged
  user namespaces. On Ubuntu, that is the `bwrap-userns-restrict` AppArmor
  profile.

## [0.12.1] - 2026-10-25

### Upgrading

- **Upgrade the hub first, then the Macs.** Nothing in the hub's schema or
  wire changes; a 0.12.0 Mac keeps working with a 0.12.1 hub and the other
  way round.

### Changed

- **Every file and function is within the gate's limits**: no production
  file over 500 lines of code and no function over 80, in Rust, Python and
  Swift, and no domain of the daemon touches another's fields. The split
  changes no behaviour, wire, text or generated TypeScript.

- **A call lasts what a recording lasts, however it began.** From the app or
  with ⌃⌥D, a call with the assistant may last up to 4 h, and ten minutes
  before it hangs up it says so as a recording does («La llamada se colgará
  en 10 min: lleva 3 h 50 min, el máximo es 4 h…»). The call view and the
  sidebar card say the hours left («quedan 3 h 59 min»), and «Cuánto dura
  cada cosa» shows one length for both.
- **Words, not sound, keep a call going.** A turn the hub finds no words in
  (a fan, a television) no longer counts as you speaking, so a forgotten call
  in a noisy room hangs up a minute after your last words. A turn still being
  heard holds the hang-up for one turn at most; muted time and the time the
  assistant works or speaks still never count.
- **One notice per meeting, from its end to its note.** «Reunión guardada»
  now stays while the note is written, then becomes «Tu nota está lista ·
  Abrir», or says «No se pudo escribir la nota» or «No se pudo transcribir»,
  until you close it. «Grabación guardada.» and «Llamada terminada: grabación
  guardada.» are no longer said beside it.
- **The assistant's requests to the Mac wait only for their own kind.** A
  slow read of your folders no longer makes a screenshot asked from another
  conversation fail as busy: the folders, the screen, the computer's tools and
  actions, and the calendar each serve one request at a time on their own.

### Fixed

- **A voice note sounds only when you press it, and the same button stops
  it** («Reproducir nota de voz» turns to «Parar nota de voz»). Opening a
  conversation again no longer plays the last note you heard, and leaving it
  stops the note.
- **An answer no longer begins with a `MEDIA:` line naming a file on the
  hub.** When the assistant made audio with Hermes's `text_to_speech`, its
  answer carried Hermes's tag for a messaging platform; the hub now takes
  Hermes's delivery markers (`MEDIA:` tags, `[[audio_as_voice]]`,
  `[[as_document]]`) out of the answer before it stores it or sends it to the
  Mac, and its log says only how many. A voice note's turn tells the
  assistant that Orbit reads its answer aloud, so that it answers in text.
- **«Escuchar» says «Parar» while Orbit reads an answer aloud by itself**
  after a voice note, as it does when you asked to hear it, and «Parar» stops
  that reading.
- **Tooltips stay inside the window.** At an edge they move in or go to the
  other side of their control, and no panel or header hides them, as «Añadir
  asistente» next to «Tus asistentes» was.
- **A request the Mac's helper refused because its previous order passed its
  deadline** (`native_command_stalled`) reaches the assistant as a busy Mac it
  can ask again, not as a reply it could not read.
- **«No entendí bien «Oye …»» no longer flashes** when the recognizer revises
  the phrase and hears it again at once: the line waits 1.5 s, and appears
  only if the phrase was not heard again. The daemon's log keeps every
  abandonment as before.
- **A short call no longer says it is about to hang up as soon as it
  starts.** The notice ten minutes before a call's 4 h ceiling is now said
  only to a call longer than those ten minutes; a call asked for two minutes
  hangs up at its end without it.

## [0.12.0] - 2026-10-24

### Upgrading

- **Upgrade the hub first, then the Macs.** The hub's changes are additive: a
  0.11 Mac keeps working with a 0.12.0 hub, and a 0.12.0 Mac with a 0.11 hub,
  without what needs both: deleting meetings, the personal reminder on both
  Macs, each answer's «Trabajó…» and the muted stretches in the transcript.
- **The hub's schema gains tables and columns and loses nothing**, so going
  back with `activate.sh anterior` keeps working.

### Added

- **«Silenciar»** in the «Grabando» card, the floating panels, the call view
  and the menu bar. In a recording only the microphone goes silent and the
  other side keeps recording; in a call the assistant stops hearing you. The
  helper replaces the samples with silence before they leave it, so nothing
  said is stored, transcribed or heard by «Oye Deimos», and the recording
  keeps its time. The note marks each stretch («Micrófono silenciado · 12:04
  – 12:30»); muted time never hangs a call up.
- **A new brand: the two-moon symbol.** The app icon, the menu bar mark (a
  template at rest, a red moon with the time while recording, an amber one
  while an assistant waits for you), the sidebar's logo, whose moon turns
  while an assistant works, and the README's logotype. The Orbit name, logo,
  app icon, menu bar icons and assistant avatars are not covered by the MIT
  License.
- **«Terminar sin guardar»**, next to «Terminar» in the «Grabando» card, the
  floating panel and the menu bar, while it records or is paused: after
  «¿Terminar sin guardar? Se borra lo grabado y no se escribe nota.» and
  «Borrar y terminar», the recording stops, nothing of it is kept on the Mac
  or the hub, no note is written, and «Reunión descartada» says so. With the
  hub away it is deleted there when the hub returns, also after a restart.
- **«Borrar reunión»** in a note's «Más» menu, after «¿Borrar esta reunión?»:
  the audio, the transcript and the note leave the Mac and the hub, with its
  tasks, speakers and corrections; the series' dictionaries stay. A meeting
  still closing says «Se borrará al terminar de cerrarse». The hub must be of
  this version (`DELETE /v1/recordings/{id}`): an older one deletes nothing
  and the Mac says «Actualiza el hub para borrar reuniones». A meeting that
  no longer exists says «Esta reunión ya no existe».

### Changed

- **The final pass keeps the better of the two transcripts, span by span**,
  instead of keeping the live draft whole when the final pass lost a span;
  voices are always separated, so the other side reads «Persona 1» and
  «Persona 2».
- **The floating panel's answer stays while the pointer is over it**, and
  goes five seconds after it leaves.
- **The personal reminder is kept in the hub**, so both Macs show it: «Solo
  lo ves tú. No va a la nota.» Without the hub it stays on the Mac and is sent
  later.
- **Each answer keeps its «Trabajó…» summary** after later messages and after
  reopening the conversation.
- **Wording from the brand guide:** «Todo está parado» and «Reactivar»
  instead of the privacy stop and rearm; «Rehacer el resumen» and «Rehacer la
  transcripción».
- **Inside, Orbit is split by domain.** Recording runs apart from the
  daemon's loop, on its own task and clock: with the loop held for 15 s a
  recording keeps sealing and uploading. Calendar work leaves the helper's
  main thread. The core's state and decisions, the daemon's runtime, its
  bridge, its catalogues of refusals and notices, and the hub's storage and
  runtime each have one module per domain. A panic in one of the daemon's
  actors relaunches only that actor. The gate holds 500 lines per file and
  80 per function, with a ratchet for what is over, and the boundaries
  between domains.

### Fixed

- **An update was blocked by a recording an older version left open.** Only
  a live capture blocks it now, and such a recording is closed when Orbit
  starts, at its last audio, so its note is written.
- **Audio that arrives late after a stall keeps its real times.**
- **A failed seal says its cause**; an unconfirmed close or a refused start
  has its own words.
- **Headphones connecting while a voice note runs and a meeting starts**
  cancel only the voice note, not the meeting.
- **«Oye Deimos» is heard when the recognizer joins earlier words** to the
  phrase, and when a question is still abandoned the panel says why.
- **A helper whose main thread is held no longer drops its channel** and cuts
  the recording: past 64 waiting commands they are refused as busy.
- **Stop, approve or clarify no longer wait for another conversation**, a
  slow agent no longer holds the others, and an agent that fails to start
  shows it.
- **A hub restart in the middle of an answer no longer closes that
  conversation for ever**, and a transcription group left running by a
  stopped worker is transcribed again.
- **«Pendiente de la última vez»** also finds the previous meeting by its
  title when the recording had no calendar link.
- **A question asked about a meeting keeps its form until it is taken**, a
  new event refused with the view closed gives its text back, and «Reiniciar
  Orbit» restarts it.

- **A voice note that waits on the Mac shows only in its own conversation.**
  0.11.0 showed every waiting note at the end of every conversation with the
  assistant, days-old ones included, and could send one into the conversation
  open when the hub came back. A note spoken in a new conversation belongs to
  the conversation that new one becomes; notes kept by 0.11.0, whose
  conversation is unknown, show only in a new conversation.
- **«Descartar» on a voice note that was not transcribed**, next to
  «Reintentar transcripción», with a question in place: the note leaves the
  conversation and its audio leaves the Mac.
- **Noise during a call no longer cuts the assistant off or leaves failed
  notes.** While the assistant answers, what the microphone hears stops him
  only once its words are known; a clip with no words leaves nothing. A turn
  in which the hub hears no words is dropped without a word in any case, and
  in a call it goes on in what the user says next. The hub answers a clip
  under 3 s that the speech-to-text behind Hermes refuses as no speech; a
  longer one refused says «El servicio de transcripción no aceptó este audio»
  and is not offered «Reintentar», which could not work.
- **A note that could not be transcribed says so calmly**, with what to do;
  its codes and numbers are its detail, not the line.

## [0.11.0] - 2026-10-23

### Upgrading

- **Upgrade the hub first, then the Macs.** A 0.10 Mac keeps working with a
  0.11.0 hub, and a 0.11.0 Mac with a 0.10 hub, without the new features that
  need both: several dictionaries, assistants added from Orbit, the hub's
  storage numbers and a declared missing chunk.
- **`activate.sh` now copies the database and its key before it activates a
  release**, under `$ORBIT_HUB_BASE/backups/activation`. Going back with
  `activate.sh anterior` puts that copy back when the schema changed, and sets
  the newer database aside without deleting it. The copy needs room for one
  more database on the same disk, and `python3` 3.11 or newer on the server.
- **The hub's storage limit is no longer a fixed 10 GiB.** Without
  `storage_quota_bytes`, it is what the disk allows: half of the database and
  the disk's free space together, after keeping 5 GiB for the rest of the
  server, so a copy of the database always fits beside it. Set
  `storage_quota_bytes` to cap it lower. Nothing is ever deleted on its own.
- **A nightly copy of the database ships** as `orbit-hub backup` with a
  systemd service and timer; it is not installed by the upgrade. See
  `docs/self-hosting.md` («Backups»).
- **Assistants added from Orbit need `[acp_adapters]`** in `orbit.toml`, with
  the adapters' installed paths. See «Assistants added from Orbit».

### Added

- **A new interface.** A sidebar with names (Hoy, Calendario, Reuniones,
  Asistente, Ajustes) replaces the rail; while recording or in a call, a card
  with its clock and controls takes the button's place. The top bar shows
  Orbit's notices one at a time, each with its fix. Every screen is redrawn:
  Hoy, the calendar's day, three days, week, month and agenda, Nueva
  grabación and the floating panel, Reuniones with its list column and the
  note, the Asistente, Ajustes in five sections, the first run and the command
  palette. Nothing is shown blank while it loads.
- **«Notas» is now «Reuniones».**
- **One Markdown editor for every note:** private notes, the summary's
  sections, «Editar la respuesta», an assistant's personality and a
  template's context. It stores exactly what was typed and shows it
  formatted on every line but the cursor's, with «/», «[[», «@», a format bar
  and ⌘/ for the raw text.
- **Correcting a word under the pointer**, in a menu beside it, every time it
  is heard, into several dictionaries at once, with «Deshacer».
- **Several dictionaries for a meeting or a series**; the first one wins when
  two disagree, and the hub says so.
- **«Rehacer transcripción» asks first and shows its progress**, and no
  longer rewrites the note by itself; «Rehacer resumen» sits in the summary.
- **Several assistants:** «Tus asistentes» in the Asistente's column, each
  with its own page, a pencil for its name, description, colour and whether
  it is the primary, and a gear for the rest. Claude Code and Codex
  assistants can be added from Orbit, signed in through the vendor's own
  tool (the token stays on the hub), and removed. A plan's limit keeps the
  question and offers to go on with the primary. «Oye {nombre}» calls each
  assistant; «Oye» alone calls nobody.
- **Answers:** icons under each one (Copiar, Escuchar, Volver a preguntar,
  Editar y copiar), code blocks with their language and file, and shell
  commands copied without the `$`.

### Changed

- **No recording stops because of the calendar.** Every recording runs to one
  safety ceiling of four hours, announced ten minutes before.
- **A command that deletes files is approved once at a time**; the hub
  refuses a wider choice before the agent hears it.

### Fixed

- **A recording is no longer cut by a silent daemon:** the helper keeps
  capturing and holds up to five minutes of audio for it; the daemon's
  heartbeat runs on its own thread; a late watchdog tick is the helper's own
  stall. macOS no longer naps Orbit.
- **A declared gap no longer cuts the recording**; a meeting cut by anything
  but the person resumes by itself as a new segment, or is closed at its last
  audio so its note is written; «Terminar» with a late drain still closes; a
  daemon that falls relaunches Orbit and the recording goes on.
- **One track's failure stops only that track**, and a device change under a
  voice note during a meeting cancels only the note.
- **Delivery:** a chunk the hub refuses is said with its code and, if it
  cannot be delivered, declared missing so the meeting still closes and the
  note says which part is missing; a hub out of space is said with its
  numbers and retried, keeping the audio on the Mac; the backlog uploads in
  capture order.
- **Voice notes** spoken with the hub away, or whose transcription failed,
  wait on the Mac, survive a restart and are sent when the hub is back; they
  no longer block the next recording.
- **What is written is not lost:** the chat box empties only once the message
  is accepted; drafts survive leaving the view, ⌘Q and a crash; Orbit hands
  over pending saves before it quits; the personal reminder says «Guardado»
  only when it was; capture failures say their cause instead of a generic
  text.
- **The hub:** a full disk is said as `storage_full`; a refused chat message
  can be sent again with its id; `init` refuses an existing database; a
  second regeneration keeps the corrections the first set aside; the hub
  refuses to start with more than 32 agents.
- **A slow turn of the daemon's loop, or a held helper main thread, is logged
  with its cause.**

### Compatibility

- The hub migrates its dictionary assignments to lists and adds a progress
  column; `activate.sh anterior` restores the pre-activation copy for that.

## [0.10.1] - 2026-10-22

### Fixed

- **Voice notes in the chat could not be started after opening Orbit:** the
  microphone waited for read-aloud to be known, which it only is once something
  has been read aloud. It now depends only on the daemon, the pairing and the
  hub, and a note started from the shortcut also shows in the composer.
- **Claude Code, Codex and the generic assistant could not read attachments**
  with `orbit_attachment`; each agent now reads the files of its own
  conversations only.
- **What an agent says never reaches a log**, also when the ACP SDK cannot
  read an update; and an interrupt, an approval or a clarification no longer
  waits for another agent to open its session.
- **Conversations of the implicit agent continue** when the hub moves to
  `[[agents]]`, and a conversation keeps its agent when the hub changes its
  default.
- **Each agent's voice is known on its own**, and «Escuchar» is only offered
  where a voice can read.
- **A failed turn's work, or the previous turn's, no longer stands for the
  next one**, in the chat and in the macOS notification.
- **Attachments:** a «Ventana» chip removed while uploading no longer comes
  back with the window's text; a hub drop during «Adjuntar ventana» frees it;
  a HEIF photo is recognised by its content, also pasted or misnamed; files
  never sent are deleted after an hour; a stopped hub is named as such.
- **The assistant's folders:** a removed folder is no longer read by a request
  under way; a path outside the folders no longer reveals whether it exists; a
  missing file in another letter case is "missing"; a folder that cannot be
  kept says why; the 20 s bound counts the whole request; nested folders are
  searched once.
- **Texts and refusals that misled:** ACP agents are named as the user knows
  them, the hub's messages and orbit-mcp no longer say «Deimos» or «Hermes» for
  any agent, a skill name with «/», deleting a Hermes skill, a PDF past the
  turn's budget, an image for an agent without vision, «de el fichero».
- **The status and assistant topics** fit up to 32 agents and a turn at its
  ceilings with the agent's work.

### Changed

- The hub's administrator commands start in about 0.4 s: the ACP SDK, like
  the generic assistant's libraries, loads only when such an agent is built.

### Compatibility

- Going back to 0.10.0 works as it is: the hub only adds an index, and the Mac
  writes nothing 0.10.0 does not read.

## [0.10.0] - 2026-10-22

### Upgrading

- **Upgrade the hub first, then the Macs.** A 0.10.0 Mac works with a 0.9.0
  hub, and a 0.9.0 Mac with a 0.10.0 hub, as one agent without attachments;
  the new features need both.
- **A 0.9.0 `orbit.toml` loads unchanged** as one Hermes agent. Several agents
  are configured with `[[agents]]` (see the self-hosting guide); with them,
  `profile` and `assistant_name` move into each entry and are refused at the
  top level.
- Claude Code and Codex agents need their Agent Client Protocol adapters
  installed and signed in on the hub's server; Orbit never handles those
  credentials.

### Added

- `CONTRIBUTING.md`, `SECURITY.md` and this changelog.
- A GitHub Actions workflow that runs the whole Linux gate on every pull
  request and every push to `main`.
- «Carpetas del asistente» in Ajustes: «Añadir carpeta» opens the macOS panel
  (folders only) and the assistant can then list, search and read, never
  change, what those folders hold — text and Markdown, the text of a PDF and
  images — through the new `orbit_files_list`, `orbit_files_search` and
  `orbit_files_read` tools. Nothing outside them is read, also through links
  or `..`; a refusal names the path and the folders.
- The hub can offer several agents: `[[agents]]` in `orbit.toml`. `ready`
  lists them, `chat.send` takes an `agent_id`, and each conversation keeps its
  agent. A 0.9.0 `orbit.toml` is still one agent. Three kinds: `hermes` (a
  Hermes profile); `openai`, a model the hub runs itself against any
  OpenAI-compatible API or Anthropic's, with Orbit's tools and, with
  `[agents.speech]`, read-aloud; and `acp`, Claude Code or Codex through their
  Agent Client Protocol adapters, locked to Orbit's tools and signed in by the
  hub's operator. Dictation is the default agent's. Read-aloud is in the voice
  of the conversation's agent (`agent_id` in `POST /v1/audio/speech`), or the
  default agent's for an agent without one of its own; with no voice at all
  it is refused with `speech_not_configured` and the agent asked for.
- With two or more agents the Mac shows a «Hablar con» selector for a new
  conversation; each conversation keeps and names its agent, and «Oye
  <nombre>» asks the agent named. The agents a hub lists are kept in
  `hub-agents.toml`, so `config.toml` stays readable by 0.8.0 and 0.9.0.
- What the agent does shows in the chat as it happens (`chat.item`): a line
  per running tool, in Spanish for Orbit's own, the plan's steps, its
  reasoning folded, and how long it worked. Approvals and clarifications
  offer the agent's real choices, one question at a time, also from the
  floating panel, and a macOS notification says when a long answer is ready
  or the agent needs an answer while Orbit is in the background.
- Attachments in the chat: «Adjuntar», drag and drop, pasted images,
  «Adjuntar ventana» (the window behind Orbit) and a long paste as «Texto
  pegado.txt». The hub keeps each one encrypted and bound to its
  conversation, within ceilings per file, message and conversation; every
  refusal names the file and its numbers. Images reach the agents that take
  them, a PDF goes as its text and page images, and any other file through
  `orbit-mcp`'s new `orbit_attachment`. The chat shows thumbnails, a viewer
  for images and PDFs, and «Abrir» or «Mostrar en Finder» for the rest.
  «Adjuntar ventana» sends the window's text beside its capture, as a `.txt`
  read through Accessibility (never a secure field, at most 128 KiB). A HEIC
  or HEIF photo chosen on the Mac is attached as a JPEG, upright and without
  its metadata, so without its location.
- Answers in full Markdown: code with its language and «Copiar», tables that
  scroll and copy as Markdown, no raw HTML, images never fetched. Each answer
  can be copied, retried, read aloud («Escuchar»), opened in a Markdown
  editor or quoted in part into the composer; the whole conversation copies
  as Markdown and ⌘⇧C copies the last code block.
- Each agent's personality, skills and access groups can be read and changed
  from Orbit (`/v1/agents/{agent_id}/config`, `…/personality`, `…/access`
  and `…/skills/{name}`). Skills are agentskills.io `SKILL.md` files,
  validated by the standard's rules on `name` and `description`, at most
  64 KiB each and 128 per agent; a personality is at most 16 KiB. An `openai`
  or `acp` agent is told its personality and each enabled skill's name and
  description (an `openai` agent at every turn, Claude Code in its session's
  system prompt, Codex in its folder's `AGENTS.md`) and loads a skill's
  instructions with `orbit-mcp`'s new `orbit_skill`, which belongs to no
  access group and refuses a skill not enabled with the enabled ones; a
  `hermes` agent's are its profile's `SOUL.md` and skills, through Hermes's
  panel API, and it is not offered `orbit_skill`. The five access groups
  (screen, control, calendar, meetings, files; all on by default) are
  enforced by `orbit-mcp`, which no longer lists or runs a tool of a group
  that is off, and by the hub, which refuses that group's bridge requests
  with `agent_access_disabled`, the agent and the group. They configure an
  agent's tools and are not a boundary against a hostile local process.
- Ajustes › Agentes: each agent's personality (in the Markdown editor), its
  skills (switch on or off, view, edit, create, paste or import a folder's
  `SKILL.md`, delete) and its access groups («Pantalla», «Control del Mac»,
  «Calendario», «Reuniones y notas», «Archivos»), each switch naming the
  tools it opens. What an agent's kind does not let Orbit change is shown
  disabled with its cause; every refusal of the hub says its cause and its
  numbers. The Mac keeps none of it: it is read from the hub and changed there.

### Changed

- Developer tooling is in English. The gate's `--instalar` option is now
  `--install`; the macOS scripts moved to `scripts/macos/` (`bundle.sh`,
  `check-sdk.sh`, `smoke-native.py`) and the release scripts to
  `scripts/release/`; the real-test harness is `scripts/e2e-mac/real_test.py`
  with the subcommands `prepare`, `run` and `dry-run`, and Orbit Pruebas is
  built with `scripts/e2e-mac/build-test-app.sh`.
- The `orbit-update` crate is now a module of `orbit-app-core`.
- The hub's messages name the conversation's agent («Se perdió la conexión
  con Vega…»), or «el asistente» when it has left the configuration, instead
  of «Hermes».
- The hub's administrator commands (`pair-code`, `devices`, `revoke`) start
  in about 0.6 s instead of 2.5 s: the generic assistant's libraries load only
  when an `openai` agent is built.

### Fixed

- A Claude Code or Codex turn that fails ends with its cause and numbers:
  `agent_auth_required`, `agent_rejected` (`acp_code`), `agent_stopped`
  (`exit_status` or `max_bytes`), `agent_protocol`, or `agent_turn_unfinished`
  (`stop_reason`), instead of a completed message with status `error`.
- A failed turn says why in the chat, naming the conversation's agent and
  what to do, with its numbers: every `assistant_*` and `agent_*` cause and
  `upstream_turn_failed`. Before, all but the attachment refusals showed «Algo
  ha fallado. Contacta con el administrador (código …)».
- A live approval is pending as soon as it arrives: the Mac compared the
  agent's request id with the turn's, so every approval looked stale until
  the next snapshot of the state.
- Voice notes in the chat: a click on the microphone starts a note and the next
  click, or «Enviar nota de voz», sends it; holding the button still talks while
  held, and releasing it outside the button now counts. Esc cancels the note
  without sending it. While it records, the composer says «Grabando nota de voz»
  with its time. A note shorter than 160 ms is not sent, and the composer says
  its length and that minimum. A note whose transcription failed shows
  «Reintentar transcripción», which sends the audio this Mac kept again.
- When a meeting note is queued for a retry, the refusal the assistant gets
  now says how long until that retry, instead of a fixed 45 seconds.
- Three hub refusals now carry their numbers (fields added, codes unchanged):
  every storage-quota refusal says the bytes of the write, what admission
  reserves for it, what the hub uses and the quota; an HTTP body over its
  ceiling names what it was (`capture`, `recording`, `audio` or
  `hub_request`) instead of always `ipc_request`; and `speech_too_large` says
  the clip's size and its ceiling.
- On a fresh machine the gate prepares the hub's environment before the guards,
  whose hub publish tests build a release with `uv` offline from its cache.
### Compatibility

- The 0.10.0 hub adds an `agent_id` column to its conversations and tables for
  each agent's settings and for attachments. A 0.9.0 hub cannot create
  conversations in that database («table sessions has 8 columns but 7 values
  were supplied», measured on a synthetic database). To go back, stop the hub
  and run `ALTER TABLE sessions DROP COLUMN agent_id` on its database (SQLite
  3.35 or newer): 0.9.0 then works, every conversation belongs to the default
  agent, and attachments and agent settings are no longer read.
- The Mac's saved state only gains optional fields that 0.9.0 ignores; the
  hub's agent list goes in a new file, `hub-agents.toml`, and `config.toml` is
  written as 0.9.0 reads it. To go back, quit Orbit and install 0.9.0. It does
  not show the assistant folders, which 0.10.0 finds again.
- Downgrading the Mac has not been tested.

## [0.9.0] - 2026-10-21

The first open beta.

### Upgrading

- **Upgrade the hub first, then the Macs.**
- **The hub's default Hermes profile is now `default`** (it was `deimos`). Set
  `profile` in `orbit.toml` to the profile your hub uses before starting 0.9.0.
  The assistant name is set separately with `assistant_name` and still defaults
  to Deimos.
- **Orbit now installs in `/Applications`** (previously the user's
  `~/Applications`). The copy in `~/Applications` is removed once the new app
  has opened your data. macOS permissions carry over when the new build has the
  same signature.

### Added

- **Transcribe again** («Volver a transcribir»): in the Transcription tab of
  any closed meeting, the hub repeats the final pass with separated voices and
  rewrites the note. This is meant for meetings recorded before 0.8.0. The
  previous transcript stays visible meanwhile, with whether the pass is queued
  or transcribing.
- **Dictionaries.** Select a mistranscribed word and type the right one: it is
  corrected in every meeting that uses that dictionary, without changing what
  was transcribed (removing the correction undoes it). The note receives the
  terms, and the transcription service receives them as a hint. Each
  dictionary has a name and is chosen per meeting series; one dictionary can
  serve several series. Settings lists them.
- **Update notice.** Orbit checks for a new version at startup and every six
  hours. When there is one, it shows a notice with «Actualizar» and a line in
  the menu bar menu. It never installs by itself, nor during a recording or a
  call.
- **The assistant's name is configurable** on the hub; it defaults to Deimos.

### Changed

- **Previous copies of the app are cleaned up:** the previous version is kept
  until the new one starts correctly, and is then removed.
- **Meeting audio leaves the Mac once the hub has it.** Audio already uploaded
  is removed gradually; voice notes stay on the Mac.
- **If audio drops in the middle of a meeting** (for example, wireless
  headphones that disconnect and come back), the recording continues and says
  how much was lost. A voice note is cut once, with its cause.
- **Quitting Orbit by name** (AppleScript, Shortcuts) closes it in order with a
  single command, also while the control engine is running.

### Fixed

- Renaming a speaker turn that the transcript no longer has now says which
  turn and how many there are now.
- When the “Oye Deimos” wake phrase abandons a question, the log says why.
- «Orbit sigue guardando. No lo cierres todavía.» (“Orbit is still saving.
  Don't close it yet.”) appears only when closing, and a repeated notice no
  longer stacks.
- A voice note no longer waits up to 5 seconds for the transcription service.
- If uploading a screenshot fails, the assistant is told that the screenshot
  was the cause.

### Compatibility

- The 0.9.0 hub only adds the two dictionary tables to its database, which
  0.8.0 does not read, so a 0.8.0 hub can open it again; corrections are then
  hidden (the transcript underneath is intact) and transcribing again is not
  available. Meetings already transcribed again keep the new transcript.
- The Mac's data format does not change in 0.9.0, so 0.8.0 can open it. To go
  back, quit Orbit, delete `/Applications/Orbit.app` and install 0.8.0 with its
  installer, which places it in `~/Applications`. Audio that 0.9.0 already
  removed from the Mac is not restored: it is on the hub.
- Downgrading has not been tested.
