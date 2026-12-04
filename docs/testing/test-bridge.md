# Orbit Pruebas test bridge

Only `orbit-desktop/pruebas` compiles this listener and its DOM code. That
feature also enables `orbit-core/pruebas`, so the app uses the test identity,
data directory and Keychain service. `ORBIT_PRUEBAS=1 scripts/macos/bundle.sh`
selects both features. The normal build has neither the listener nor the DOM
script, and requires no extra Tauri command, permission or capability. The
gate inspects the normal executable for the bridge's protocol and socket
markers, and checks their presence in the test executable as a positive control.

The app owns `orbit-test-bridge.sock`, beside `orbit.sock` in its own data
folder, with mode 0600. The daemon's instance lock protects startup. An existing
live bridge or non-socket path is refused. Orderly exit removes the socket;
startup removes a stale owner-local socket after a crash. Stopping an old
instance twice cannot remove the next instance's socket.

## Requests and replies

One UTF-8 JSON object and newline per connection, one reply and newline. The
request and reply share `MAX_IPC_LINE_BYTES` with the daemon (1 MiB including
the newline). No credentials or conversation data are logged. Examples use the
English interface; names must match the language currently visible in the app.

```json
{"command":"press","window":"main","role":"button","name":"Record meeting"}
{"command":"type","window":"main","role":"textbox","name":"Message","text":"Hello"}
{"command":"read","window":"panel"}
{"command":"menus"}
{"command":"windows"}
```

Only `main` and `panel` are accepted. DOM roles use web names (`button`,
`textbox`, `heading`, `link`, `radio`, etc.). Names come from ARIA labels,
labelled-by references, HTML field labels or visible text. Reads and actions
follow open shadow roots and slots in rendered order. A label ID is looked up
in the control's own DOM root. Hidden and inert subtrees are excluded across
shadow boundaries. A press/type requires exactly one visible role/name
match; refusal returns `cause: "match_count"`, the role, name and count.
Disabled elements and non-writable fields are refused. Typing replaces an
input/textarea's value with the native prototype setter, then sends bubbling
input/change events. The input event crosses shadow boundaries as a native
input event does, so a React wrapper can see it.

A press calls the matching element's `.click()` in the web view. Its existing
React handler issues the application's ordinary command. It never invokes
that command directly. A successful bridge reply acknowledges DOM dispatch;
it does not prove the daemon completed the action. Read the resulting UI or
state separately. A lost receipt is never retried automatically.

Rust queues work on the main thread and evaluates the included DOM function
with `eval_with_callback`. Its returned object comes through that callback,
a oneshot, and the socket reply. Reads return `elements` with `role`, `name`
and `text`, plus `tree_markdown` in the harness parser's AX notation. This is
a DOM projection, not macOS accessibility acceptance. Menus return `tray`
(`title`, `rows`, row names and enabled flags) and `application` (nested rows).
Snapshots follow successful native writes, including the one-second tray
clock. Application responder items reflect their state when Rust built them,
not later automatic AppKit validation as focus changes. No system Apple menu,
Recent Items or other application's content is read.

Windows return each app window's `label`, `window_id` (AppKit `windowNumber`,
usable by `screencapture -l`), `visible` and `frame`. Frames use AppKit screen
points with a bottom-left origin, explicitly identified in `coordinates`.
Non-macOS adapters refuse window-number requests with their platform cause.

The view budget is two seconds, including waiting for the main thread. A view
that does not answer returns `view_timeout`, its `bound_ms`, command, window
and `outcome: "unknown"`. Evaluations queued past their deadline refuse before
clicking or typing. Read and write budgets are four seconds each. Four
connections/evaluations may be in flight; additional peers get `bridge_busy`
with the counts. Each window retains at most one pending evaluation until
its callback returns or is dropped, even after a socket timeout; another
evaluation of that window returns `view_busy` with its counts. Oversized requests/replies refuse with observed and maximum
bytes. The Mac-side client imposes a twelve-second overall deadline and the
same byte ceiling. These are engineering budgets, not Mac latency measurements.

Check 25 uses the bridge for application selection and microphone mute, with
independent silent sources described in [remote audio](remote-audio.md).
Check 26 uses it to open screen 53 from the meeting's pill, decide each
contradiction, apply and undo; see [meeting distillation](meeting-distillation.md#real-test-check-26).

## Harness scope and reviewer acceptance

Ordinary web-view presses, typing and reads use the bridge through `interface.py`;
check 24 alone uses real keys to test native editing.
Each reading is saved under the run's `trees/` folder with its original query
and byte count. The semantic tree retains headings, text leaves, editable
values and descriptions, list hierarchy and transcript order. Queries retain
matching rows and their ancestors; a size refusal never becomes an empty view.
The original twenty checks keep their evidence and meaning. Check 16 still
reads the last native menu state through `mac.py bridge-menus`.

A reading also returns an opaque `target` for each semantic element, alongside
its exact role and accessible name. The driver preserves existing explicit
first-match choices (for example, the sidebar before a duplicate breadcrumb),
then sends that chosen target with the full role/name guard. The view still
requires exactly one match. Targets use document nonces and weak node references,
so another node taking the same position cannot receive a stale press. Only
connected nodes are retained; reloads/relaunches invalidate old targets. A
request without a target still searches the whole view and refuses duplicates.

`mac.py bridge-call JSON` opens a fresh socket per request. After the Dock's
quit, `drafts_panel.py` waits for the relaunched app's bridge, refreshes the pid
and window number, and reads the recovered composer. The Mac-side draft step
still types, reads the value back from the named field and immediately sends
the Apple Event in a single remote call. It never starts/restarts CuaDriver.

Check 18 retains `pointer.swift` and the daemon's held/released facts. Its
panel readings now use the bridge. The Dock's quit, BlackHole, `say` and
`SwitchAudioSource` retain their original native paths. Checks 22–24 below add
real keyboard delivery and a scoped Dock-tile press; CuaDriver remains read-only.

Check 21 independently reads macOS accessibility through CuaDriver, with no
input tool granted in its manifest. The sidebar replaces «Grabar reunión» with
the recording card, so a single simultaneous snapshot cannot see both it and
«Terminar». The check takes exactly one AX sample before recording and one
during it, within one short CuaDriver session surrounding recording start.
Before each AX sample the bridge waits for the intended button to render;
there is no native AX polling. Both samples require the sidebar links «Hoy»,
«Calendario», «Reuniones», «Notas», «Asistente» and «Ajustes». The AX trees are
stripped of the system menu bar before being saved as `accessibility-*.txt`.
A `finally` block uses the strict stop that waits until no CuaDriver answers;
cleanup retries an interrupted stop only for the driver's recorded pid.

`dry_bridge.py` replays the app-view boundary from `screens/` and
`transitions.json`; the fake CuaDriver can read only the independent
`accessibility-*.md` fixtures and refuses every input tool. The good example
passes all 26 checks; `bad-21` removes an AX button name without changing DOM
behavior or any of the original checks. The original spoiled examples still
fail their own checks. Cross-language tests run the actual injected DOM code
and pass its trees to the existing list, transcript and recovered-draft checks.

Expected runtime is shorter because per-action CuaDriver subprocesses and AX
walks, the panel's WindowServer lookup, and the CuaDriver restart after quitting
are removed. One SSH round trip per bridge request and all audio, pointer-hold,
silence, hub and relaunch waits remain. The two new AX samples cost one scoped
CuaDriver session. No Mac timing improvement is claimed until the reviewer
measures complete runs under the same conditions.

Linux verifies the protocol, injected DOM, public driver and dry-run checks.
The UI gate checks real colors and geometry inside Kimen's shadow roots in
Playwright WebKit. Prepare the browser with `bash scripts/check.sh --install ui`.
On Linux, Playwright can install the required system libraries with
`pnpm exec playwright install-deps webkit` from `apps/desktop` after installing
the locked npm dependencies. CI runs that command before the gate.
WebKit delivery, AppKit behavior and real AX visibility need a consented, idle
Mac with the isolated Orbit Pruebas fixtures. The reviewer must:

1. Rebuild Orbit Pruebas with the current bridge and run the full Spanish
   harness. All 26 checks must pass, including the native cases below.
2. Inspect saved bridge trees for the transcript's times/speakers/text, meeting
   titles and day groups, editable title values, muted spans and draft recovery.
   Confirm every web-view press/type is a DOM action. Repeated controls must
   target the intended sidebar/list/tab element, and stale targets must refuse.
3. Verify `accessibility-idle.txt` and `accessibility-recording.txt` contain
   the real macOS AX trees, the expected buttons and all sidebar names, without
   the system menu bar or Recent Items. Confirm CuaDriver has one short session,
   only two `get_window_state` calls and no click/type/key call. It must be gone
   before the script's first half and stay stopped through the Dock relaunch.
4. Confirm the panel is held by the real pointer and releases after it leaves;
   bridge reads must show both states. The Dock's quit must close the process;
   the next process must supply a fresh pid/window number, recover the exact
   typed draft and show «Recuperado…» without restarting CuaDriver.
5. Confirm audio input is restored and no CuaDriver remains after a failure or
   interruption, including one during check 21. Measure whole-run time against
   the previous run under comparable conditions; do not shorten audio or hold
   waits to claim a speedup. Keep only necessary synthetic evidence outside
   the public repository.

## Language passes

`real_test.py run` keeps the Spanish pass. `real_test.py run --language en`
selects one English pass; it does not run both. `dry-run --language en` follows
the same path with synthetic boundaries. The report records `language` and the
Mac's selected voices and locale; the checks, evidence and native-input scope
remain the same.

`harness_copy.py` reads `ui-copy.json` and `native-copy.json`, generated from
Orbit's executable TypeScript catalogues/formatters and compiled Rust tables.
The native export also includes the core's owner-name fallback (currently
language-independent). Active labels are looked up by key, including buttons,
links, first-run actions, notices, note tabs, silence, panel title, wake phrase,
menu rows and busy/recovery states. Operator messages quote the active pass's
labels. Conversation dates and clocks are evaluated by the app’s `sessionWhen`
formatter, including en-US AM/PM, rather than a second month-name table.

The app's Vitest and Rust tests compare both exports with current catalogues;
a stale export fails the gate. The harness tests validate literal key references,
including refusal branches, and resolve alias collections in both passes. A
missing key is a refusal, never fallback to another language. To intentionally
refresh the exports after changing copy, from the repository root:

```sh
ORBIT_UPDATE_TEST_CATALOGUES=1 cargo test -p orbit-desktop real_test_native_catalogue_export_is_current
(cd apps/desktop && ORBIT_UPDATE_TEST_CATALOGUES=1 pnpm exec vitest run ../../packages/orbit-ui/i18n/harness-export.test.ts)
```

Then run the normal gate without that update variable. The updater is explicit;
ordinary tests only compare. `legacy_ui.py` deliberately retains removed Spanish
wording as negative regression assertions; those strings have no current
catalogue keys and must never return. Invented meeting speech, model-response
fixtures and text the harness itself types are content, not copied app labels.
The English replay translates UI strings by catalogue key and pairs the two
meeting scripts line by line, with a small separate dictionary for invented
model/note prose. It does not duplicate the screens.

The English Mac needs two voices listed by `say -v '?'` with an `en_` locale;
the harness prefers `en_US`. Fewer than two refuses before preparation changes
the input or opens the app, naming the count and requirement. The Spanish pass
retains its existing one-voice fallback. Both parts use the same two assigned
voices throughout. Preparation writes the selected language into only Orbit
Pruebas's `presentation.toml`, and pins only that test bundle's `AppleLanguages`
to `en-US` or `es-ES` so WebKit and the helper agree on region. It does not
change the Mac's global languages or Orbit's released identity.

For English wake recognition, macOS 26 on-device speech must support en-US and
have its model installed before the run (a download still in progress at the
60-second live-meeting listening bound fails with its observed progress). Unsupported/unavailable/failed recognition fails check 7 with
the helper's cause and expected locale. A download that never becomes listening
fails within the bound and reports the last trigger state/progress. No typed
question substitutes for the voice question. The English script says “Hey
Deimos”; the voice note and assistant message are English too. The isolated hub
transcribes in English, and its existing note pipeline follows that meeting
language.

On the Mac, run the default Spanish pass and a separate English pass with the
same isolated fixtures. Both must pass 24/24. For the English run inspect:

1. `report.json`/`report.txt` say `en`; `mac.locale` says `en-US` and two voices
   were selected. Confirm the helper uses en_US and hears “Hey Deimos”. Verify
   first-run skip (if shown), sidebar, tabs, panel and recording controls are
   English; CuaDriver remains scoped to check 21.
2. The transcript contains both voices' English script content with the account's
   microphone name, relative times, no repeated/empty entries and none of the
   three muted lines' exclusive words. Its header says English. The summary and
   actions are English, with owners/dates and the decision retained.
3. The ready notice opens that note; busy text disappears. Assistant history,
   the voice note's English transcription/answer, the completed panel answer,
   discard/delete confirmations and the silence question all work in English.
   Native tray rows read “Mute” and “End without saving…” and show recording time.
4. The Dock relaunch recovers the exact English draft and the English recovery
   notice, with fresh bridge targets. Inspect saved bridge and native AX trees;
   check 21 must see the English button/sidebar names. Audio routing restores.
5. On an isolated fixture without enough English voices, verify refusal before
   audio switching. With unavailable English speech, verify check 7 reports its
   cause (or bounded download progress), rather than passing or substituting a
   typed question. Confirm global language preferences and the released app
   remain untouched.

## Native acceptance after check 21

The run now has 24 numbered checks in either language. Checks 22–24 add real
CGEvent key delivery, with Orbit Pruebas's exact pid and frontmost identity
checked before posting; ordinary navigation, field focus and observations stay
on the bridge. CuaDriver still has only check 21's two read-only AX samples.
The system Accessibility permission must allow the harness process to post keys.
A lost input receipt is never retried.

- **22:** First read an invented passage through the native playback path with
  the default output temporarily routed to BlackHole. Press the real ⌃⌥Esc;
  require native playback to stop. Restore the output, locally rearm using
  Settings › Privacy & Permissions, then start a separate microphone recording.
  Keep synthetic speech on BlackHole and press the same shortcut. Observe the
  helper's actual microphone, system-audio, playback and latch flags. Watch five
  seconds with fresh fixture speech, quit/relaunch and watch five more; the hub
  chunk count must stay unchanged across both watches. Local rearm must leave
  audio idle. Active playback is a separate phase because Orbit refuses to start
  read-aloud during a meeting. Expected added cost: roughly 25–45 seconds plus
  voice synthesis, cold Swift compilation and relaunch time; provisional.
- **23:** In another recording, keep unique synthetic speech running, send real
  ⌘W, require a hidden main window and increasing sealed chunks for the same
  recording. Press only Orbit Pruebas's Dock tile using its exact bundle URL;
  require a visible main window. Send real ⌘Q while speech remains live. Both
  the app and its exact helper must exit without forced signals or a relaunch.
  The isolated hub must hold the closure and all declared sequences/frames;
  read/decrypt every WAV, verify its checksum, PCM byte length and manifest
  totals. No audio is exported or played. Expected added cost: 15–25 seconds
  plus Swift compilation, upload drain and relaunch; provisional.
- **24:** Focus an empty Assistant composer through the bridge. Real Unicode
  typing, ⌘Z, ⇧⌘Z, ⌘A/⌘C, end-of-line and ⌘V must yield respectively
  `Maple budget`, empty, `Maple budget`, and `Maple budgetMaple budget`.
  Read each value through the bridge; never send the fixture. The test replaces
  the clipboard with its invented text and clears it afterward; it never reads
  or saves the owner's clipboard. Expected added cost: 5–15 seconds plus cold
  Swift compilation; provisional. This tests responder shortcuts, not every
  focus-dependent Edit-menu enabled state.

Only Orbit Pruebas logs `acceptance_audio_state`, four booleans from actual
native state events. The harness filters these by the current app pid; a missing
or old-process observation is unknown, not stopped. This is the sole daemon
change needed by these checks. No helper command or product UI was added.
Good and independently spoiled examples for 22, 23 and 24 use the same public
orchestrator on Linux. They verify harness decisions, never real macOS input.

Check 7 first waits at most ten seconds for a voice question to open after the
phrase. `abandoned`/`not_listening` immediately names the daemon's cause. Only
an opened question gets the answer wait. Live listening and answer waits are
at most 60 seconds, below the two-minute silence question; install on-device
speech models before the acceptance run. A model still downloading fails with
its observed state/progress, not a substitute typed question. While the panel
is deliberately held, the run speaks the next unique script lines, once. The
route check follows the rest of the spoken script. An abandoned wake phrase
fails check 7, leaves 18 unchecked and permits the remaining independent checks.
The harness never waits out a speech-model download in a silent meeting.
After check 19 saves the silent recording, it waits for the note's terminal
`no_speech` reason with zero words and verifies that the same meeting's row
explains the outcome. Check 10 still treats an error-level log as a failure.

On the reviewer Mac, rebuild Orbit Pruebas and run separate Spanish and English
passes. Require 24/24 for each, inspect the four native-state flags and unchanged
chunk counts in `report.json`, verify the Dock tile operation and both process
exits, compare the read-back frame totals, and inspect each native editor value.
Confirm no fixture sound reaches hardware, all routing restores after a failure,
and the privacy latch survives relaunch until the bridge presses the local UI
rearm. Exercise an abandoned wake phrase and confirm check 20 and later checks
still run. Both passes use the listening model the isolated hub selects in
Settings › AI from `ORBIT_TEST_WHISPER_URL` and `ORBIT_TEST_WHISPER_MODEL`.
Before check 11, the English pass reads that choice into `listening_choice`
in `report.json`. Verify its provider and model against the hub's selection.
On a recall failure, compare the synthesized phrase, recorded PCM duration and
returned transcript in `report.json` under `voice_note`. The time spent
sending the phrase includes both harness pauses. If the first words are absent,
read the fixture note's WAV with `voice_note_audio` on Orbit Pruebas's local
socket before the next run replaces its data. Compare its first second with
the synthesized input on BlackHole. Submit that same captured clip through
the isolated hub's listening route and compare its response with the Orbit
transcript. Keep the fixture audio outside Git.
For notes and vault distillation, set `ORBIT_TEST_PROCESSING_KIND` and
`ORBIT_TEST_PROCESSING_MODEL` as described in the
[provider variables](../../CONTRIBUTING.md#the-real-test-harness-and-orbit-pruebas).
When running with Anthropic, verify both functions use the `anthropic`
provider and the selected model, then check the saved notes and vault results
in both language passes.
Measure added/whole-run time; the estimates above are not Mac measurements.

Independent remote audio remains blocked on the prerequisite in
[remote audio](remote-audio.md). Calendar writes have a separate
[manual disposable-calendar procedure](calendar-writes.md): do not automate or
run it without the owner's explicit yes. Neither is represented as passed by
the 24-check harness.
