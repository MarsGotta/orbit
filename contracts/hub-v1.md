# Orbit Hub protocol v1

TLS is mandatory except explicit localhost development. Tokens are device-scoped;
server-side settings choose the Hermes profile. Never trust a client device ID.

**Route blocks.** Some routes are written as a block: a heading
`` `METHOD /path` `` with the hub's own parameter names, then two tables. The
first, `in`/`field`/`type`, says what the request carries (`path`, `query`,
`body`) and the top-level fields of what the route answers (`reply`), every
variant of the answer together. The second, `status`/`code`/`numbers`/`cause`,
lists every refusal of that route by the answer's `code` (`refusal.code` may
name its family instead: `busy`, `not_found`, `too_large`); its numbers are the
fields of `refusal` besides `code` and `retry`. A row whose field or code is a
link takes the rows of that section, and a shared shape names its fields as
`field` rows. A block does not repeat the refusals any route can give, said here once:
`401 unauthorized` (no credential, an unknown one, or a signature that does
not verify), `403 revoked`, `403 tls_required`, `403 origin_forbidden`,
`500 internal_error` (whatever the route did not foresee, without its text),
and `507 storage_full` and `507 quota_exceeded` (see «A refusal travels as…»
in [Choices and questions](#choices-and-questions)).

`POST /v1/pair` accepts `{code,name,kind?,capabilities?,installation_id?}` and
returns `{device_id,token}`. Codes are one-use and short-lived; create/revoke
through the hub's local admin CLI. `kind` is `mac` or `phone` (absent: `mac`).
`capabilities` lists, without repeats, the device groups it handles (below,
[Device groups](#device-groups)); absent is every group, whatever the kind, and
`[]` is none. `installation_id` is the Orbit installation's own canonical UUID
(36 lowercase hexadecimal characters with hyphens); absent is unknown. The hub
keeps it and reads nothing from it: the same installation pairing again is
another device. An unknown kind or group, a repeated group or a malformed
installation id is `400 invalid_request`, checked before the code is spent. A
hub before these fields ignores them, and the device is a Mac that handles
every group.

`GET /health` is anonymous and answers `{"ok":true,"protocol":1,"hub_id":<uuid>}`.
`hub_id` is the hub's own id, made the first time it opens its database and
never changed (a restored copy keeps it); it is no secret, it only says which
hub answers at that address. `ready` says the same `hub_id`. Absent from an
older hub, in both: the Mac keeps none.
`GET /health/deps`, anonymous too, says whether the services the hub uses
answer; see [Dependency health](#dependency-health).

`GET /openapi.json` is anonymous: FastAPI's description of the hub's HTTP
routes, without the signed `/internal/v1/*` routes and the WebSocket.
Of it only `info.version` is contract: the hub's installed version, or
`unknown` for a checkout that was never installed. The hub's activation reads
it to check which version answers, because `/health` does not say.

`GET /v1/sessions?before=&limit=` uses the device bearer token and returns
`{"sessions":[{"id":string,"agent_id"?:string,"created_at_ms":integer,"last_at_ms":integer,
"message_count":integer}],"total":integer,"next":string|null}`, newest first,
at most 128 rows per page. `next` is the next page's `before`. `last_at_ms` is
the last message's creation time, or the session's if empty. The app renders
the date as the visible title. Every paired Mac lists and reads the person's
conversations, whichever Mac started them, and carries any of them on: see
[Conversations across Macs](#conversations-across-macs).

Codex drafts whose thread has yet to start are excluded from `sessions` and
`total`. A draft ID is not a valid `before` cursor and returns `404 session_not_found`.

`GET /v1/sessions/{id}/messages?before=&limit=` returns
`{"messages":[{"id":integer,"role":"user"|"assistant","text":string,
"at_ms":integer|null,"kind":"text"|"voice","duration_ms"?:integer,
"audio_stored"?:boolean,"client_id"?:string,"attachments"?:[attachment],"work"?:{"started_at_ms":integer,
"ended_at_ms":integer,"tools":integer,"subjects":[string]}}],"next":integer|null,
"total":integer,"agent_id"?:string}` in order. `attachments` lists a user message's files; see
[Attachments](#attachments). `audio_stored`, on every `voice` message, says
whether the hub keeps its audio; see [Voice notes](#voice-notes). A hub from
before it leaves it out, which a Mac reads as not kept. `work` is an answer's summary of its turn, kept
with it when the turn ends: tool steps that ended (each once) and what they
used (each once, at most 8, `MAX_WORK_SUBJECTS`), from the turn's `chat.item`s.
`devices`, only when the turn used a Mac, is `[{"id","name"}]`: the Macs its
steps reached (`chat.item.device`), each once, in the order first used, at
most the same 8 (`runtime.work.MAX_WORK_DEVICES`: a line read at a glance;
it bounds the stored summary, not which Macs a turn may use).
The Mac folds it into «Trabajó…» after later turns and when the conversation
is opened again. Answers stored before it, and user messages, have none.

`GET /v1/reminders/{key}` → `{"key","reminder":{"text","edited_at_ms"}|null}`
and `PUT /v1/reminders/{key}` `{"text","edited_at_ms"}` → the same, with the
reminder kept: «Recordatorio personal» in Hoy, the owner's on every paired Mac,
never put into a note. `key` is the meeting's `title_digest` (see
`/v1/series/previous-meeting`); the hub keys its row by an HMAC of it and
encrypts the text. The latest `edited_at_ms` wins: an older edit is answered
with the newer one kept, and an emptied reminder is an edit. `null` is the
hub's fact that nobody wrote one. A key that is not 64 hexadecimal characters,
a text over 1000 characters (`MAX_REMINDER_CHARS`, with `chars,max_chars`) or a
negative time yields `400 invalid_parameters` `{field,…}`. A hub before these
routes answers 404; the Mac keeps its own copy and sends it again later.
`agent_id` is the session's agent; see [Agents](#agents).
Pages allow 200 messages and 512 KiB of JSON without cutting a message; `next`
reads older messages. A message unable to fit alone yields
`413 session_message_too_large` with `bytes`/`max_bytes`; a conversation the
hub does not have yields `404 session_not_found`.

### Conversations across Macs

A conversation lives in the hub, and any paired Mac of the person carries it
on: the agent runs on the hub or on its own server, never on the Mac, which
only lends its tools. The hub keeps one owner per conversation, the Mac that
sent its last turn. A `chat.send` with the `session_id` of another Mac's
conversation, revoked Macs' included, moves the conversation to the Mac that
writes, in one transaction, and reopens the agent's session there the way a
hub restart does (its history is the hub's or the agent's own); the Mac it
came from keeps no live state of it. Its answer, its `chat.item`s and its
questions go to the Mac that wrote. Writing again from the first Mac moves
it back.

- While a turn is under way (`submitting`, `streaming` or `interrupting`, or
  a send of the owner still being admitted), the other Mac's `chat.send` is
  refused with `session_busy`, whose `refusal` adds `device_name`, the Mac
  that has the turn: `{"code":"busy","operation":"chat","retry_after_ms":null,
  "device_name":"…","retry":{"kind":"after_fix"}}`. That turn goes on.
- A turn of this run of the hub whose outcome is unknown is refused as
  `turn_outcome_unknown` with `device_name`, as it is on its own Mac. One a
  restart cut, or one left in flight by a Mac since revoked (revoking cancels
  its turns), does not hold the conversation: the next turn is told the
  previous answer was cut.
- A Codex draft (no first message yet) stays its Mac's: another Mac gets
  `404 session_not_found`.
- What belongs to the turn stays with the Mac of the turn: `chat.interrupt`,
  `approval.respond`, `clarify.respond` and `chat.ui.action` from another Mac
  are refused (`404 session_not_found`).
- The agent's questions reach only the Mac that has the conversation. The
  connection of the Mac it came from stays attached to the agent's session,
  and Hermes asks every attached connection and takes the first answer, an
  error included: that connection does not answer an `approval` or `clarify`
  the Mac that has the conversation shows. When that Mac can no longer answer
  it (its connection to Hermes is lost, or it is revoked), the hub refuses it
  at once from the connection still attached, naming the cause (see
  [Choices and questions](#choices-and-questions)).
- `chat.observe` reads any Mac's conversation: its live turn as the owner
  holds it (status, turn, preview and pending questions, read only).
- `handover_from` may name any Mac's conversation; the conversation handed
  over stays where it is.
- The conversation's instructions (`/v1/sessions/{id}/instructions`) are read
  and written from any paired Mac.
- A file attached from one Mac is read with `orbit_attachment` in a turn of
  another: it belongs to the conversation.

A Mac from before this ignores the `device_name` it does not know.

`POST /v1/recordings/{uuid}/transcript/retry` uses the same authentication and
returns `{"requeued":nonnegative-integer}`. The recording ID is a canonical UUID.

### Voice notes

A voice note is a user message with `kind:"voice"` (`chat.send` with `voice`
and `client_id`); its audio follows it. The hub keeps the audio with the
message, for good, and any paired Mac of the person sends or reads it: a note
recorded on one Mac plays on another. It is never a recording: no chunk, no
transcription, no meeting. Agents have no route or tool to it. The note's
`message_id` is the message's `client_id`, a canonical UUID (lowercase, with
hyphens).

`PUT /v1/voice-notes/{message_id}`, with `Content-Type: audio/wav`,
`X-Orbit-SHA256` (64 lowercase hexadecimal characters) and the WAV as its body
(16-bit PCM, at most 24 MiB, `max_audio_bytes`), keeps it and returns
`{"message_id":string,"sha256":string,"stored":true}`. The same WAV again
returns the same and writes nothing. It is refused with:

- `404 voice_note_unknown`, `refusal.message_id`: the hub has no user's voice
  message with that `client_id` (a text message, an answer or none);
- `409 voice_note_conflict`, `refusal.sha256` (sent) and
  `refusal.stored_sha256`: the hub keeps other audio for it, and keeps it;
- `400 hash_mismatch`: the body is not what `X-Orbit-SHA256` says;
- `400 invalid_audio`: not a 16-bit PCM WAV;
- `400 invalid_voice_note`: an id that is not a canonical UUID, or a missing
  or malformed `Content-Type` or `X-Orbit-SHA256`;
- `413 too_large`, `refusal` `{resource:"audio",bytes,max_bytes}`;
- `401 unauthorized` for a credential unknown or already revoked, `403
  revoked` for a Mac revoked while its upload was under way, and the storage
  refusals (`quota_exceeded`, `storage_full`) with their numbers.

`GET /v1/voice-notes/{message_id}` returns the WAV as it was sent,
`Content-Type: audio/wav`, with `X-Orbit-SHA256`. `404 voice_note_unknown`
(`refusal.message_id`) is a message the hub does not have;
`404 voice_note_audio_missing` (`refusal.message_id`) is a voice message whose
audio the hub does not keep, such as one a Mac before these routes sent.

A hub before these routes answers both with 404 and no `code`: a Mac keeps its
copy and the note plays only there.

### Generated chat UI

`ready.chat_ui: true` announces that the hub can validate and persist generated
surfaces. A client opts in with `X-Orbit-Chat-UI: 1` on its WebSocket upgrade
and on each `GET /v1/sessions/{id}/messages` that wants surfaces. The opt-in is
per connection and per read, including when two clients share a device token.

An opted-in read may include a `ui` object on an assistant message with
`{id, catalog_version, spec, revision, fallback}`. `id` is a UUID,
`catalog_version` is the Kimen catalog schema version, `spec` is the neutral
document, and `revision` is initially 1. `fallback` is plain text supplied by
the agent or derived by the hub. Every client sees the fallback in `text`,
following any separate final text from the assistant. An answer with only a
surface still has a durable message and a textual completion.

Once the surface is stored, opted-in sockets for that device receive
`chat.ui` with `{session_id,message_id,surface_id,revision}` and the
original `chat.send` UUID as the event id. Read the history to obtain the
spec or to recover after disconnect. A legacy client receives the usual
`chat.completed` and text history, with no `chat.ui` event or `ui` field.
The version of the device is independent of this negotiation.

An opted-in socket can send `chat.ui.action` with
`{session_id,message_id,surface_id,revision,action,node_id?,path?,values}`.
The frame's UUID is the submission and new turn ID. `message_id` is the
assistant message's decimal row ID as a string, and exactly one of `node_id`
(the authored ID) and `path` (Kimen's `root.slots.<slot>[<index>]` path,
starting at `root`) identifies its control. Kimen's default slot has an
empty name, e.g. `root.slots.[1]`. The hub verifies the device's session,
the assistant message and surface, the revision, and that both the spec and
the named control declare the action. The values object contains exactly
the control's `collect` keys, with text, finite numbers or booleans.
The action parameters' compact UTF-8 JSON has a maximum of 4096 bytes.

The action waits in the same FIFO and shares the same ceiling as
`chat.send` in that conversation. Once stored, the requester receives
`chat.ui.action.accepted` with the submission UUID in `id` and
`{session_id,message_id}` in `data`, where `message_id` identifies the new
user row. Repeating the same frame and UUID returns this receipt without
another turn. Reusing the UUID with different content is
`operation_conflict`. The hub sends its conversation's agent a normal user
turn with English text such as `UI action "confirm" on surface <id>: {"bay":"Four"}`.
The original turn may already be over. Native approval controls alone can
respond to requests for permission.

The encrypted user row has `kind: "ui_action"`, `client_id` equal to the
submission UUID and the English text for older clients. Opted-in history
also includes `ui_action: {message_id,surface_id,revision,action,node_id?,path?,values}`
with the original assistant row ID. The Mac displays this structured part
using its catalogue. Action fields and text are conversation content and
are excluded from diagnostics.

Refusals before storage include `ui_action_opt_in`, `session_not_found`,
`ui_action_surface`, `ui_action_revision` (`revision`, `current_revision`),
`ui_action_undeclared`, `ui_action_unbound`, `ui_action_fields` (`missing`,
`extra`), `ui_action_value_type` (`invalid`), `ui_action_bytes` (`bytes`,
`max_bytes`) and `too_many_waiting_turns` (`count`, `max`).

## Dependency health

For a monitor that cannot reach the hub's own services, such as one in a
container network or on another machine. It is anonymous, so it says nothing
but fixed names: never a URL, a host, an error text or anything a dependency
answered; why one failed goes to the hub's log (`dependency_unavailable`).

The hub probes, in parallel, at most 3 s each (`PROBE_TIMEOUT_SECONDS`):
`whisper`, the meeting speech-to-text (`[meeting_transcription]`), whose
`GET /health` must answer 2xx; `hermes`, the Hermes the hub's Hermes agents
use, only when one is configured, where any HTTP answer below 500 to `GET /`
counts; and `processing`, the notes model, only when `[processing]` is
configured, with any answer below 500 to its endpoint. One round answers
every caller for 10 s (`CACHE_SECONDS`), so the route cannot be used to
hammer those services. An answer says the service is up and answering HTTP,
not that a transcription or a turn would succeed.

### `GET /health/deps`

`200 {"ok":true}` when every probed service answered; otherwise
`503 {"ok":false,"failing":["whisper"]}`, an answer, not a refusal: it
carries no `code`.

| in | field | type | |
|---|---|---|---|
| reply | `ok` | boolean | every probed service answered |
| reply | `failing` | [string] | only with `ok:false`: the names that did not, in the order above |

It has no refusals of its own.

## Local daemon IPC

The same-user IPC envelope remains `{"v":1,"id":string,...}`. These additive
commands are available to the app; unknown or repeated fields remain invalid:

```json
{"command":"pair","hub_url":"https://hub.example","code":"one-use-code","device_name":"Example Mac"}
{"command":"setup","hub_url":"https://hub.example"}
{"command":"session_open","id":"Orbit-session-id"}
{"command":"transcript_retry","recording_id":"11111111-1111-4111-8111-111111111111"}
{"command":"voice_note_audio","message_id":"30000000-0000-4000-8000-000000000003"}
{"command":"speak","message_id":"30000000-0000-4000-8000-000000000004","text":"Texto de la respuesta"}
{"command":"speak_stop"}
{"command":"chat","text":"¿Qué ruta marca?","attachments":[{"id":"…","name":"mapa.png","kind":"image","mime":"image/png","bytes":120}]}
{"command":"attachment_add","source":{"from":"path","path":"/Users/example/mapa.png"}}
{"command":"attachment_add","source":{"from":"bytes","name":"Imagen pegada.png","data_base64":"iVBOR…"}}
{"command":"attachment_add","source":{"from":"window"}}
{"command":"attachment_fetch","attachment_id":"…"}
{"command":"attachment_save","attachment_id":"…"}
{"command":"meeting_question_hold","id":"turn-uuid","held":true}
{"command":"reminder_write","key":"<title_digest>","text":"Reservar la sala","edited_at_ms":1800000000000}
```

`meeting_question_hold` says the pointer entered (`held:true`) or left the
floating panel showing question `id`: while held the question has no
`shown_until_ms` and is not let go; once released it stays until its own time
or 5 s after the release (`HOLD_GRACE_MS`), whichever is later. Another or a
gone question is not an error. `reminder_write` runs off the loop and answers,
as any order, once the hub kept the edit (or a later one) with
`PUT /v1/reminders/{key}`, or with the refusal; the interface keeps its copy.

The `attachment_*` orders run off the daemon's loop and answer outside `State`
with `{"v":1,"id":…,"ok":…,"error":…,"refusal"?:…,"attachment"?:…,"content"?:
{"name","mime","bytes"},"path"?:string}` (`content.bytes` is base64 on the
socket; the app takes it in process). The app waits 100 s for one: the hub
request's own 90 s and 10 s for the daemon. See [Attachments](#attachments).

`pair`/`setup` validate the hub origin and restart only the daemon's hub
connection. The UI never stores its own credential/configuration.
`remote_switch` is retired: macOS permissions decide, and the daemon rejects
that command as unknown. `session_open` changes the selected conversation without
disturbing the engine or its activity. Messages are read later through
`session_messages` from the hub. `transcript_retry` publishes `requeued` in
the transcript detail. Retired `activity`/`activity_revert` are unknown commands.

`speak` («Escuchar» on an answer) fetches `text` through `POST /v1/audio/speech`,
in the voice of the open conversation's agent (the default Orbit voice when the agent
has no selection), and plays it on the Mac; a new
one replaces the one being read. The assistant topic names the answer as
`speaking` until the helper reports that playback played or cancelled, or
`speak_stop` stops it. It is refused with its cause while privacy is stopped,
without the helper, unpaired, during a recording or a call, or for empty text
or text over 32 KiB (`text_length` with both sizes).

`voice_note_audio` is local-only. The daemon finds the encrypted WAV recording
bound to `message_id` and replies outside `State` with additive envelope fields:

```json
{"v":1,"id":"request-uuid","ok":true,"state":null,"error":null,"message_id":"30000000-0000-4000-8000-000000000003","format":"wav","bytes_base64":"UklGRg..."}
```

Decoded WAV is at most 8 MiB. Missing audio yields `voice_note_missing`; oversize
yields `voice_note_too_large`. Only this response permits Base64 expansion within
a 12 MiB frame budget; other IPC requests/replies retain the general 1 MiB bound.
This read never requests or sends audio to the hub.

Response `State` adds `remote:{observation:boolean,action:boolean,meetings:boolean}`
and `helper_connected:boolean`. `daemon_version` is retired because the daemon
runs inside the app at its version; older snapshots containing it are read
without it. Missing fields decode to empty/false for v1 compatibility; empty
additive fields may be omitted on reserialization. Credentials never appear in
state, notices or logs. `session_messages` adds `audio_available` to voice notes
when this Mac still has their encrypted audio, found by `client_id`.

`GET /v1/ws`, header `Authorization: Bearer <device token>`, exchanges JSON:

Client: `{v:1,id:<uuid>,method:<method>,params:{...}}`.
Methods: `chat.send` (`text`, empty only beside `attachments`, the ids of the
turn's files (see [Attachments](#attachments)); `session_id` optional Orbit ID, `call_active`
optional boolean defaulting to false; also optional are `client_id`, the
Mac's id for the message, `voice:{duration_ms}` for a voice note, and
`meeting:{recording_id,minutes,title}` for a question about a meeting, and
`agent_id` for the agent the turn is for (see [Agents](#agents)): the hub
adds the meeting's last `minutes` of transcript and keeps only the question and
«[Durante «título» · últimos N min]»; a recording this device does not hold is
`meeting_not_found`), `chat.ui.action` (see [Generated chat UI](#generated-chat-ui)),
`chat.interrupt` (`session_id`,`turn_id`), `approval.respond`
(`session_id`,`request_id`,`approved`,`turn_id`, and optionally `choice`: one of
the request's `choices`; see [Choices](#choices-and-questions)), `clarify.respond`
(`session_id`,`request_id`,`answer`,`question_id` optional), `chat.observe`
(`session_id`, read only), `ping`.
`calendar.ask` and the routes of the hub's copy of the agenda are retired;
since 2026-10-15 the hub no longer keeps a notice for them and refuses
them like any other method or route outside this contract. The only way
anything reads the Mac's calendar is the live `calendar_read` below.
`turn_id` is the UUID of the original `chat.send` or `chat.ui.action`, never a newly generated control
ID. Interrupt and deny require it; the new client also sends it for approval.
The server rejects a control for another device, session or stale turn. Legacy
positive approvals may omit it but still require an exact live pending request.

Server: `{v:1,id:<request uuid or null>,event:<event>,data:{...}}`.
Events: `ready` (`device_id`, `hub_id`, `assistant_name`, `agents`, `default_agent_id`,
`attachments`, `storage`, `change`: see [Changed meetings](#changed-meetings)),
`storage.status`, `chat.session` (`session_id`), `chat.delta`
(`session_id`,`text`), `chat.completed` (`session_id`,`text`,`status`,
`persisted`,`warning`), `chat.ui.action.accepted` (see [Generated chat UI](#generated-chat-ui)), `approval.required`
(`session_id`,`request_id`,`description`), `clarify.required`
(`session_id`,`request_id`,`question`), `chat.item` (see
[What the agent does](#what-the-agent-does-chatitem)), `devices` (see
[The person's Macs](#the-persons-macs-devices)), `error` (`code`,`message`), `pong`,
`revoked`. Unknown fields/methods and oversized messages are rejected.

Asynchronous turn events carry the original `chat.send` or `chat.ui.action` UUID in `id`. A command
acknowledgement carries that command's UUID. A failed completion does not persist
its text as an authoritative assistant history message. Terminal Hermes errors
without completion become `error.code:upstream_turn_failed` on the same turn;
ambiguous errors remain warnings unless read-only reconciliation proves no agent
is running. Neither path resubmits a prompt.
An assistant run inside the hub (`kind = "openai"`) names why its turn ended
without an answer: `error` on the same turn with `session_id`, a Spanish
`message` and a `refusal` carrying the numbers. Codes: `assistant_unreachable`
(`connect_timeout_ms`; the message names the provider URL without secrets),
`assistant_connect_timeout` and `assistant_timeout` (`connect_timeout_ms` or
`timeout_ms`), `assistant_connection_lost`, `assistant_unauthorized` and
`assistant_http_error` (`provider_status`), `assistant_rate_limited`
(`provider_status`, and `retry_after_ms` when the provider said),
`assistant_context_exceeded` (`history_chars`, `max_history_chars`, and
`max_tokens`/`tokens` when the provider gave them), `assistant_tool_failed`
(`timeout_ms` when an Orbit tool never answered; its outcome is unknown),
`assistant_turn_too_long` (`max_requests`), `assistant_provider_error` and
`assistant_failed`.
Official Claude Code (`kind = "claude-code"`) and Codex (`kind = "codex"`)
agents keep the same causes: `agent_auth_required` (sign in from Orbit),
`agent_limit_reached` (the plan's limit, with `resets_at_ms` when supplied),
`agent_rejected` (`rpc_code` for a rejected Codex protocol request),
`agent_stopped`, `agent_protocol`, and `agent_turn_unfinished` (`stop_reason`).
Diagnostics and credential-bearing vendor output are never relayed. Text
streamed before failure is not stored as a final answer. The Mac's existing
save-question and main-assistant handover flow still handles plan limits.
Any agent's start (its connection, or a session opening or reopening) that has
not finished after 300 s is refused as `agent_start_timeout` (`agent_id`,
`timeout_ms`) and what it had started is stopped; a slow or broken agent holds
only the turn that asked for it, never another agent or another conversation.

When persisting the assistant's final reply fails inside `message.complete`
(`append_message`, session status update or quota), the turn still ends with
`chat.completed`: the frame adds `persisted:false` and `warning:"<HubError code>"`
(additive, both absent when persistence succeeded). The session leaves
`streaming`, only this session is affected, and the Hermes connection stays
open; a subsequent `chat.send` is rejected only by the original cause, never by
`session_busy`. A payload that is not a JSON object is ignored with a
`chat.status` warning (`kind:"warning"`), never propagated to the transport
reader, and leaves the session in its current state.

`ready.chat_observe:true` advertises `chat.observe`. Opening a conversation reads
its turn without starting, resuming or interrupting a vendor session. This read
is answered directly in the socket reader, bypassing mutation receipts and
conversation lanes. Any paired Mac reads any conversation this way; its turn
is read from the runtime of the Mac whose conversation it is. Older
hubs omit the flag; Macs keep reading their stored history without this method.

`chat.observe` returns `state.snapshot` with the read's UUID, one session and
`omitted:true` (other sessions are outside that read). A live session optionally
carries `turn:{user,answer}`: messages with `id`, `role`, `text`, `at_ms`, `complete`
and optional `attachments`. The user is read from the stored history; the answer
is a preview of up to 96 KiB of UTF-8. The final answer stays in history without
that preview limit. The pending interactions use the same snapshot shape below.
Navigation only detaches the Mac's selected request; late frames count only for
the selected conversation and original turn UUID. No chat interrupt is sent.
The Mac reads history again when the selected session's hub revision changes,
including when completion races its opening history read.

Retry notifications use `chat.status.kind:retrying_openai|retrying_anthropic` and
an optional `retry` of the same value in session snapshots. Codex emits `error`
with `willRetry:true`, `threadId`, `turnId` and `error` ([app-server source](https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/src/protocol/v2/notification.rs)).
Claude emits `system` / `api_retry` with `attempt`, `max_retries`,
`retry_delay_ms`, `error_status`, `error`, `uuid`, `session_id` and optional
`no_response` timing; its Python SDK forwards this as a `SystemMessage`
([retry events](https://code.claude.com/docs/en/headless#handle-api-retries)).
Claude can omit the first two credential-helper retries for HTTP 401/403;
Orbit labels a retry only when its event arrives.
Both remain in progress. Orbit shows a fixed Spanish wait, never raw provider
diagnostics; text, tool activity or an owner question clears the retry state. A terminal refusal still
ends the turn with its structured cause. Pending approvals and clarifications
are shown as waiting for permission or an answer and marked in the session list.
The Mac shows, untranslated, the `chat.status` warnings of the open conversation's
turn in flight (or without a turn id) under that turn: the newest three, each up
to 500 characters, until the next turn or another conversation.

`state.snapshot` has `id:null` and data:

```json
{"revision":1,"sessions":[{"session_id":"Orbit-session-id","turn_id":"original-chat-UUID","status":"streaming","pending":[{"request_id":"Hermes-request-id","kind":"approval","state":"pending","expires_at":null,"description":"bounded description","choices":["once","deny"]}]}],"omitted":false}
```

The snapshot is scoped to the authenticated device's live runtime and follows
pending-request, resolution, expiry and completion events. Reconnection receives
one before new events if the runtime has sessions. Revisions are monotonic within
that runtime; clients reset revision tracking on a new WebSocket connection and
reconcile only their selected session, never pick an arbitrary session or resume.
Opening a conversation reads its selected live state through `chat.observe`. Snapshots include at most 64 sessions and 128 pending items
per session, approximately 100 KiB combined data; `omitted:true` exposes bounds.
Unknown expiry stays null. Clarify items use `question`, `choices`, and optionally
bounded `questions` with qids; answered qids leave the next snapshot.

### The person's Macs: `devices`

```json
{"v":1,"id":null,"event":"devices","data":{"devices":[{"id":"…","name":"Mac de prueba A","connected":true,"last_seen_ms":1798000000000}]}}
```

The paired devices not revoked, the receiving Mac included, in pairing order:
`connected` is whether a socket of it is open now, `last_seen_ms` when the hub
last heard it (null when unknown). The hub sends it right after `ready`, and
to every connected Mac whenever a Mac connects (its first socket), disconnects
(its last), pairs or is revoked. The hub has no rename: a renamed Mac pairs
again. At most 64 devices (`DEVICES_EVENT_LIMIT`, `runtime.macs`): the frame
reaches every connected Mac on each change, and 64 entries stay under 16 KiB,
far below the Mac's 1 MiB frame; it does not limit pairing. More are counted in
`"omitted":<count>`. A Mac from before it ignores the event.

### What the agent does: `chat.item`

Each step of the agent's work in a turn is an item. It travels as `chat.item`
with the turn's `chat.send` UUID in `id`; it is live only, neither stored in
the conversation nor carried by `state.snapshot`, so a Mac that reconnects in
the middle of a turn sees the steps that follow.

```json
{"v":1,"id":"original-chat-UUID","event":"chat.item","data":{"session_id":"Orbit-session-id","item_id":"call-1","kind":"tool","phase":"started","label":"Mirando la pantalla","subject":"la pantalla"}}
```

- `item_id`: stable across one step's phases within the turn (a tool call's
  id; `plan` for the turn's plan; a reasoning or subagent id).
- `kind`: `tool`, `reasoning`, `plan` or `subagent`.
- `phase`: `started`, `progress`, `completed` or `failed`. A `failed` item
  carries `cause`, the agent's words on one line, at most 300 characters
  (`sin causa declarada` when it gave none).
- `label`: one line of at most 500 characters (`activity.MAX_ITEM_LABEL_CHARS`):
  Hermes's own reasoning preview is 500 characters, and past that it is no
  longer a line one reads in passing. It protects the frame and the Mac's
  assistant topic from upstream text of any length; it limits neither what
  the agent does nor its answer. For Orbit's seventeen orbit-mcp tools it is
  Spanish («Mirando la pantalla», «Leyendo el calendario», «Pulsando en
  Notas», «Escribiendo» — never the text typed); any other tool keeps its own
  name. For reasoning it is the summary, when the agent sends one; for a
  subagent its goal; for a plan «Plan · N de M pasos».
- `subject` (tools): what the step used, at most 80 characters («la
  pantalla», or the tool's own name), for the summary of the turn's work.
- `device` (tools that reach a Mac: windows, screenshots, a look, the selected
  text, control and actions, the calendar and the folders), optional:
  `{"id","name"}` of the Mac the call names in its `device` argument, resolved
  as orbit-mcp resolves it, or else the Mac of the turn. Absent for any other
  step and for a name the hub does not have. A Mac from before it ignores it.
- `steps` (plans): the whole plan on each update, at most 20 steps of
  `{text,status}`, `status` one of `pending`, `in_progress`, `completed`,
  `cancelled`; the label counts every step.

Hermes: `tool.start`/`tool.complete` (`is_error` is `failed` with the
result as its cause), `todo.updated` and the `todo` tool's result,
`reasoning.available`, `subagent.start`/`progress`/`tool`/`complete`.
`reasoning.delta` is the thought itself and `thinking.delta` a spinner's
text: neither is relayed. Official vendors: SDK tool blocks and thinking, app-server items and plans (a streamed thought is one reasoning item, completed with
its whole text when anything else arrives). The OpenAI-compatible assistant
(`kind = "openai"`): each tool call is an item from the call to its result
(`failed` with the cause when the tool refused or the model must retry it),
and a streamed thought is one reasoning item, completed with its whole text
when the next part starts or the turn ends; it never asks for approval (if it
did, it would offer `once` and `deny`). A Mac without `chat.item`
(0.9.0) decodes it as an unknown event, records its name once and changes
nothing.

### Choices and questions

`approval.required` and `clarify.required` travel under the turn's `chat.send`
UUID in `id`; their `request_id` names the request (the backend's own id, or
one the hub made unique on this device) and is never the turn's. A client
takes a question as current by the turn in `id`.

`approval.required` carries `choices`, the answers the agent offers, in
the hub's vocabulary: `once`, `session` (this conversation), `always`,
`deny`. Hermes offers `once` and `deny` and, when allowed, `session` and
`always`; official vendor agents offer `once` and `deny`. `choices`
absent means `once` and `deny`. A request whose command deletes files
(`server/orbit_hub/assistant/deletion.py`: `rm`, `unlink`, `rmdir`, `shred`,
`trash`, `git rm`/`git clean`, `find -delete`, also behind `sudo`, `xargs`,
`sh -c` or in a chain) is approved
one at a time: the hub offers only `once` and `deny` of what the agent
offered, refuses `session` and `always` with `approval_not_allowed`, and adds
`deletes` to `approval.required` and to its snapshot item, with `paths`, the
number of files, when the command is one plain `rm` or `unlink` that names
them (`{"paths":2}`; `{}` when not known). A 0.10 Mac ignores `deletes` and
shows the two choices. The Mac answers with `approval.respond`
`choice`; `approved` must agree with it (`deny` is the only refusal, since
`approved:false` is what reaches the safety ledger), else the frame is
refused with `approval_choice_mismatch` before anything else. A choice the
request did not offer is `approval_not_allowed`, naming the choice and what
was offered. Without `choice` the hub answers `once` or `deny` by `approved`,
as a 0.9.0 Mac does; a 0.9.0 hub ignores `choice` and does the same.

`clarify.required` carries `choices` (suggestions; the answer is free text
too) and, for several questions at once, `questions` of
`{qid,question,choices?,multi_select?}`. The Mac answers each with its own
`clarify.respond` naming `question_id`; `remaining` lists the qids still
open, which the next snapshot keeps.

`interaction.resolved` or `interaction.expired` replies use the response-command
UUID, `session_id` and `request_id`. Approval success requires
`status:"ok",resolved:1,applied:true`; zero returns
`status:"expired",resolved:0,applied:false`. Other counts/types are protocol
errors, not permission grants. Clarify uses its separate
`status:"ok"|"expired",remaining:[qids],applied:boolean` contract. Clients must not
clear a pending interaction optimistically. The result precedes its updated
snapshot; the snapshot is authoritative when several requests are pending.

An RPC acknowledgement can arrive after an interaction expires, its turn ends,
or another request replaces it (even with an identical request ID). Such replies
include `stale_interaction:true` and the historical `turn_id`. Their `applied`,
`resolved` and `remaining` describe the prior RPC receipt, not current pending
state. Clients consume that response without clearing or restoring any current
interaction; the current snapshot remains authoritative. Deduplicated responses
retain this marker and never repeat the upstream action.

Hermes asks the person with JSON-RPC requests from server to client
(`approval`, `clarify`, `sudo`…), sent only to a client that declared it
answers them. On every connection to Hermes, after `gateway.ready` and before
any session, the hub sends `client.capabilities {"server_requests":true}`. A
Hermes older than these requests answers -32601 and keeps asking with its
events (`approval.request`, `clarify.request`), answered as before by
`approval.respond` and `clarify.respond`. Any other refusal fails the
connection, and the turn that opened it, with `hermes_capabilities_refused`
(`upstream_code`, Hermes's code): without the declaration Hermes withdraws
every approval at once. An `approval` request becomes `approval.required` and
a `clarify` request `clarify.required`, as above; their `request_id` is
Hermes's request id (`srq-…`). An approval is answered with `request.answer
{id, result:{choice}}` (`ok` is `applied:true`, `expired` is
`applied:false`); a clarification one question at a time with `clarify.lock`
(`remaining` as above). A clarification of several questions answered without
`question_id` is refused with `clarify_question_required` (`questions`), a
question Hermes does not know (4002) with `clarify_question_unknown`. The
single question of an older Hermes (`{question, choices?}` without
`questions`) is shown the same way and answered with `request.answer
{id, result:{answer}}`. What Orbit does not show is refused at once with an
error whose message names the cause: Hermes's window requests (`preview.read`,
`preview.act`, `terminal.read`, `window.read`, `tour`) with 4404, Hermes's
"not shown here", which leaves them to a Hermes window that shows the session;
`sudo`, `secret` and any other method with -32601 and a `chat.status`
`kind:"warning"` naming the method; an `approval` or `clarify` that no Mac
can show with -32000 and a message naming the cause (no connected Mac has
the conversation, the Mac was revoked, or no turn of it is under way), while
one that another Mac's conversation shows is left to that Mac and not
answered on this connection (up to 64 per connection; past that the oldest
is forgotten, never refused); any other request for a session this
connection does not hold with an error; and a request beyond 64 open on one
connection with an error carrying the count and the ceiling, and a warning.
Every refusal is logged (`hermes_request_refused`) with its method, the
device, Hermes's session and the cause, never what was asked. When Hermes
withdraws a request (`request.cancel`), its card leaves with
`interaction.expired` and a `chat.status` warning carrying Hermes's reason (up
to 64 characters); a later answer is `interaction_not_found` and nothing
reaches Hermes; one left to another Mac goes without a word. When the
connection drops, its open requests are forgotten and the turn is
`outcome_unknown` as before; nothing is answered or repeated on the next
connection, and the open requests a `session.resume` returns are not shown
again: Hermes withdraws them at its deadline.

Interrupt and explicit deny use a separate encrypted durable safety ledger that
does not consult content admission quota. It deduplicates by bound target, with
128 active targets per device; new retry UUID aliases do not create more rows.
Resolved/obsolete receipts retire only when another valid control is admitted;
removed targets cannot pass live turn/request validation. Uncertain targets are
not reapplied automatically. Physical disk exhaustion remains a deployment
constraint requiring reserved metadata capacity; revocation is still local.

A `chat.send` that finds its conversation's turn under way waits for it, in arrival order, and is then sent; past the conversation's ceiling of waiting messages it is refused with `too_many_waiting_turns` (`count`, `max`).

A `chat.send` id is reserved when the frame is admitted, so a resend after a
lost receipt never resubmits (`outcome_unknown`). A send the hub refuses before
it stored the message (a refusal such as `meeting_not_found`, or a full disk)
gives its id back: sending the same frame again is a new attempt. Once the
message is stored, the id stays reserved whatever follows.

A hub restart cuts the turns it was answering, and those whose outcome was
already unknown: nothing can reconcile them once the hub stopped. Their
conversations take the next `chat.send` (never `turn_outcome_unknown`), and
that turn first gets a `chat.status` warning saying the previous answer was
cut. The cut turn itself is never resent.

The hub persists Orbit→Hermes bindings per authenticated device and never allows
access to a Hermes session ID supplied by the client. Reconnecting does not
resubmit a prompt automatically. Uncertain completion must remain visible.
When it opens an upstream session, the hub sends `source:"orbit"` and a title
`Orbit · <device name>` in `session.create`. A `chat.send` with
`call_active:true` uses `llamada de voz en curso` as the private Hermes header;
the stored message and public events retain only the original text.
`prompt.submit` omits `source` unless support was established earlier on that
same connection; the current adapter performs no destructive prompt probe and
therefore submits once without the field.

Every `device.request` event includes optional `agent: {id, name}` metadata.
The hub resolves it from the authenticated bridge credential and its agent
registry, never from a caller-supplied display name. The operator's key keeps
its configured agent selection (the default when omitted). The Mac preserves
this identity and the name at request time in action history. Events from older
hubs omit `agent`; Macs treat that absence as an unknown author, not as the
current default assistant. Older Macs ignore this additive field.

An answered or refused `POST /internal/v1/device/request` updates the active device's
durable `last_seen`; a timeout does not fabricate activity.

A refusal travels as `{"refusal":{"code":<code>,"retry":<policy>,…}}`. The code
identifies the cause and fields preserve its numbers. The UI and translator
render those fields in Spanish. `code` remains 1–64 characters `[a-z0-9_]` and
`retry` retains its four values. An HTTP request body over its ceiling is
`413 too_large` with `resource` (`capture`, `recording`, `audio`, or
`hub_request` for any other body), the `bytes` received when it was cut and
`max_bytes`. The storage limit refuses with `507 quota_exceeded` and `bytes`
(the write), `reserved_bytes` (what admission reserves for it), `used_bytes`,
`max_bytes`, `remaining_bytes` and `limit` (`quota` when `storage_quota_bytes`
sets it, `disk` when the disk does). A write the disk itself refused is `507
storage_full` with `used_bytes` and `free_bytes` (the disk's free space).
Both are `retry:{"kind":"after_fix"}`: the same write is admitted once someone
frees room or raises the quota; the Mac keeps its copy until then. The
hub/translator no longer accept the old
0.6.x `refused` + `code` response; connected Macs must upgrade together.
Historical journal receipts remain readable.

Typed refusals remain structured up to the caller. An already dispatched action
keeps `outcome_unknown` and `operation_id`; if authorization is withdrawn before
its receipt, the bridge adds `interruption` with the typed refusal. That cause
never turns an uncertain outcome into a safely repeatable action.

The parameters that
travel in the other direction are pinned by the shared fixture
`fixtures/device-bridge-request-v1.json`: the translator's suite asserts that
what leaves it is exactly that document and the Mac's suite feeds the same
document to its real handler, so a change of type on either side fails a test
instead of shipping a capability that refuses every call, as `calendar_read`
did throughout 0.3.11.

`POST /v1/audio/transcribe` accepts bounded WAV binary and returns `{text}`.
The `listening` model in Settings › AI hears it. With no choice, the hub uses
`[meeting_transcription]`. An empty `text` means the Mac drops the clip. A
provider HTTP 400 for audio under 3 s (`NO_SPEECH_REFUSAL_MAX_MS`) is treated
that way too. A longer clip refused with HTTP 400 yields
`502 transcription_provider_refused` with `provider_status` and `duration_ms`.
Other HTTP statuses keep `transcription_http_error` and `provider_status`.

`POST /v1/audio/speech` accepts `{text, agent_id?}` and returns a complete
clip of at most 4 MiB, with `Content-Type`, `X-Orbit-Speech-Kind: clip` and
`X-Orbit-Speech-Provider`. The hub reads in the Orbit voice chosen for
`agent_id`, or the default Orbit voice if that agent has no choice. A Mac
that omits the field selects the configured default agent's identity.
An unknown ID yields `404 agent_not_found` with `agent_id` and `agent_ids`.
Without a selected or default voice, `503 speech_not_configured` names the
agent. Provider failures keep their cause, including its HTTP status when
available. An oversized clip yields `speech_too_large` with `bytes` and
`max_bytes`. Credentials stay on the hub.

The paired Mac reads `voices` and `default_voice_id` from AI settings.
`PUT /v1/settings/ai/voices/{voice_id}` saves `{provider_id, model, voice}`
for a provider model with the `speech` capability.
`PUT /v1/settings/ai/default-voice` saves `{voice_id}` (or null for no
default). Both return updated AI settings.
`PUT /v1/agents/{agent_id}/voice` saves `{voice_id}` (or null to inherit)
and returns `204`. The agent's config includes the selection and available
voices. `ready` and `agents.changed` include `voice` when the agent has an
effective Orbit voice.

### Which Mac a tool uses

The rule is the same for every kind of agent. A tool that names no Mac (its
optional `device` argument) uses the Mac of the turn, the one the person writes
from. A named Mac is used when it is one of the hub's paired, unrevoked
devices, by name (case and accents aside, or a unique prefix) or by id. A named
device that is not connected is refused as `device_unavailable` with
`device_name`, `last_seen_ms` and `connected`, the names of the devices
connected now; a name the hub does not have is `unknown_device`, naming the
known Macs. Every result of a tool that reaches a Mac, refusals included, ends
with the line `From the Mac «<name>».` (`From the device` for a device that is
not a Mac), so the agent's own history keeps where a screen, a file or an
action came from; a `device_unavailable` refusal names its Mac instead.

How each agent knows the Mac of the turn:

- The hub's own agents (`openai`, `claude-code`, `codex`) start orbit-mcp for
  one Mac's connection and tell it that Mac's id (`ORBIT_MCP_DEVICE`).
- An agents-v1 agent (Hermes by plugin included) calls the tool route for a
  claimed turn, whose Mac the hub knows; `GET /internal/v1/devices` through it
  lists every paired device.
- Hermes over its WebSocket runs one orbit-mcp for its whole profile, which
  knows no turn: without `device` it still uses the Mac with an assistant turn
  in progress, else the only connected one, else `default_device`.

`POST /internal/v1/device/action-result` reads an operation where it ran: one
the named device's journal does not hold is read on the device whose journal
does, and the answer adds that device's `device_id`.

### Device groups

What a device handles, as it said when pairing. These are not an agent's
access groups (Settings › Assistants): those say what an agent may use, these
what a device can answer. The microphone is not a group; every device has one.

| group | what it is | refused by the hub for |
|---|---|---|
| `system_audio` | system and app audio | — (the device's own work) |
| `screen` | windows and screenshots | `screen_sources`, `screenshot` |
| `selected_text` | the selected text | `selected_text` |
| `folders` | the assistant's folders | `files_list`, `files_search`, `files_read`, `files_write`, `files_make_folder`, `files_move`, `files_trash` |
| `calendar` | local calendars | `calendar_read` |
| `call_detection` | microphone activity | — (the device's own work) |
| `shortcuts` | global shortcuts | — (the device's own work) |
| `control` | acting on the Mac | `control_tools`, `perform_action` |

`GET /internal/v1/devices` gives each device `kind` and `capabilities`, the
groups in the order of this table for a device that said none; never its
installation id. A translator reading an older hub, which says neither, takes
each device as a Mac that handles every group.

A device request whose order belongs to a group the device does not handle is
`403 device_capability_missing` with `device_id`, `kind`, `capability` and
`group`, `retry:{"kind":"never"}`. It is checked after the agent's access group
and the connection (an unknown device is still `device_unavailable`) and before
anything is opened, queued on the device or journaled, `perform_action`
included. An order of no group is relayed as before.

A device may refuse such an order itself, as its helper said (`native-v1.md`,
«What the device is»): its `device.reply` carries the refusal
`device_capability_missing` with `kind`, `capability` (the order's wire name)
and `group`, `retry:{"kind":"never"}`, and no `device_id`, since the device
speaks of itself. A Mac whose helper says nothing handles every group.

## Private meetings for the assistant

Meetings have no sharing switch. Retired `PUT /v1/meetings-sharing` is no longer
called by the daemon.

`POST /internal/v1/meetings/list`, `POST /internal/v1/meetings/transcript` and
`POST /internal/v1/meetings/note` use
`orbit_meetings_bridge_v1`, a dedicated key and `X-Orbit-Meetings-` headers.

A private request is signed the same way under both protocols, each with its
own key and headers. `orbit_device_bridge_v1` sends `X-Orbit-Bridge-Key-Id`,
`X-Orbit-Bridge-Issued-At-Ms`, `X-Orbit-Bridge-Nonce` and
`X-Orbit-Bridge-Signature`; `orbit_meetings_bridge_v1` sends
`X-Orbit-Meetings-Key-Id`, `X-Orbit-Meetings-Issued-At-Ms`,
`X-Orbit-Meetings-Nonce` and `X-Orbit-Meetings-Signature`. The key id is 1–64
characters of `A-Z`, `a-z`, `0-9`, `_` and `-`; the time is Unix milliseconds,
within 30 seconds of the hub's clock; the nonce is a UUID in its canonical form
(36 characters, lowercase hexadecimal with hyphens), never reused. Each of the
four headers is sent once, in ASCII, at most 256 characters long. The
signature is the HMAC-SHA256 of these seven lines joined by `\n` (no trailing
newline), with the 32-byte key, in lowercase hexadecimal:

1. the protocol (`orbit_device_bridge_v1` or `orbit_meetings_bridge_v1`);
2. `POST`, whatever the request's method: `GET /internal/v1/devices` is signed
   with `POST` too;
3. the route's path (a private route takes no query: one is refused, `401
   unauthorized` on a `GET` and `400 invalid_request` on a `POST`);
4. the key id;
5. the time, in decimal without leading zeros;
6. the nonce;
7. the SHA-256 of the exact body in lowercase hexadecimal (that of no bytes for
   a `GET`).

A header that is missing, repeated, not ASCII, too long or not in the form
above, an unknown key id, or a signature that does not match, yields `401
unauthorized`; a time more than 30 seconds from the hub's clock, `401
consumer_clock`; a nonce already used, `401 consumer_replay`; a request while
4096 nonces are still held, `429 consumer_busy`.

Each route checks its own signatures: one for a route cannot open another.
Some routes require additional context, such as a chat turn capability for
`emit_ui`.

Meeting reads cover the personal hub's whole history, including recordings
from revoked devices. The request's device identifies the assistant context,
not a meeting-visibility boundary. Stored rows and encryption contexts retain
the original recording device; pairing and device credentials are unchanged.

A recording is `capture:"open"` while the hub has chunks but no final manifest.
This does not assert that anyone is still speaking; include the last audio
receipt time.

`meetings/list` takes `{device_id,since_ms,limit,before_ms?,before_id?}` (`limit` 1–100) and
returns `{"meetings":[…],"more":bool}`, latest start first, including open
recordings. Rows contain
`{recording_id,title,started_at_ms,duration_ms,capture,transcript,note}`.
Open rows add `last_audio_received_ms`; duration is received audio and start
may be null (unknown, not zero). `transcript` is `ready|pending|partial|failed`.
`note` contains `state`:
`not_requested`, `not_configured`, `waiting_transcript` (`retry_at_ms`),
`queued` (`retry_at_ms,attempts,cause` and last-failure numbers),
`generating` (`attempt`), `failed` (`attempts,cause` and numbers), or `ready`.
Written notes also include the UI's `title`/`short_summary` and `revision`.
Rows optionally add `recorded_on:{device_id,name}` when the hub has paired
more than one Mac, including revoked ones. Continue `more:true` with
`before_ms` and `before_id` equal to the last start and recording ID. The
optional ID preserves meetings that started together on different Macs.

`meetings/transcript` takes `{device_id,recording_id,format,after_index?}` and
returns `{text,after_index,next_after_index,total_chars,incomplete_groups,
capture,speaker_names}`. Open recordings add `pending_chunks` and
`pending_audio_ms` (received untranscribed audio on the most delayed track),
rather than refusing `transcription_pending`.
`format:"text"` gives one `[hh:mm:ss] Name: text` line per turn;
`format:"segments"` gives a JSON object per transcribed nonempty group,
`{at_ms,track,speaker,first_index,last_index,text}`.
Names/times match the Mac's `GET /v1/recordings/{uuid}/turns`: relative start,
no empty groups, consecutive same-voice turns merged, local mic named after
the owner, explicit user renames, otherwise “Otra persona”.
`speaker_names:"profile"` means the owner is known; otherwise `"tracks"` with
“Micrófono local”. Pages allow 1 MiB; `after_index` continues within the chosen recording. Past-end requests yield `after_index_out_of_range`
`{after_index,total_chars}`.

`meetings/note` takes `{device_id,recording_id}` and returns the note as the
user sees it, the model's note with the user's edits applied; that is not the
shape of `GET /v1/recordings/{recording_id}/note`, which keeps them apart:
`{recording_id,state,revision,progress,note,edited,owner_name,
private_notes,superseded_edits,updated_at_ms}`. Owner is null until supplied;
private notes come from the hub. `note` reflects edited title/sections
(`edited:{title,sections}`) and each task's `done`. Regeneration keeps state and
progress visible. Unwritten notes refuse with their state/numbers:
`404 note_not_requested`, or 503 `note_not_configured`,
`note_waiting_transcript` (`retry_at_ms,capture,pending_chunks`),
`note_generating` (`attempt`), `note_queued` (`retry_at_ms,attempts,cause,…`),
`note_failed` (`attempts,cause` and numbers), or `409 note_no_speech`
(`words,segments`) when the completed transcript is empty. Unknown recordings yield
`404 recording_not_found`. Transcript/note content never enters logs.

`PUT /v1/captures/{capture_id}` accepts an authenticated device's `image/png`
body of at most 700,000 bytes. `capture_id` is a UUID; `X-Orbit-Request` binds
the upload to the outstanding device-bridge request and `X-Orbit-SHA256` is the
lowercase SHA-256 of the exact body. The hub retains at most `MAX_PENDING`
captures per device in memory for five minutes. A capture is delivered once:
when a `device.reply` result contains its `capture_id`, the private bridge route
removes that field and supplies the exact bytes as `data_base64`. A missing,
expired, already consumed, cross-device or differently bound capture produces a
`capture_missing` refusal.

Remote `screenshot`/`screen_sources`/`selected_text` depend on macOS Screen
Recording and, for text, Accessibility. There is no additional Orbit observation
permission or switch.

Screenshot replies from the Mac carry
`capture_id`, `application`, `title`, `width`, `height`, `mime_type` and
`sha256`, and never the image itself. This holds whichever side took the
picture: the native helper and Cua both upload the PNG by
`PUT /v1/captures/{capture_id}` and then name it, because a validated PNG may
be 700,000 bytes and a frame may be 131,072. A capture whose upload does not
complete is refused with `upstream_failed` (`service: hub`) rather than left unanswered; the translator names the screenshot using the requested capability.
`full_screen:true` is exclusive with `application` and
`title` and asks Cua for the complete desktop; ordinary window requests fall
back to the native helper when Cua is absent or cannot provide a valid image.
Selected-text replies carry `application`, `title` and `text` and never use
Cua.

Remote `calendar_read` depends only on full macOS Calendar permission. This is
the user's sole calendar consent, with no switch or second confirmation.

It takes `{"start_ms":<integer>,"end_ms":<integer>}`, milliseconds since the Unix
epoch, both required and `end_ms > start_ms`; any range, a month or a year. Any
other shape is refused with `invalid_parameter` naming what is wrong. The Mac
reads EventKit at that moment over **every** calendar, stores nothing, and does
not disturb the week the desktop app is showing.

The answer is paged, and the pages belong to one walk. A page's result is
`{"read_id":<string>,"requested":{start_unix_ms,end_unix_ms},
"read_at_unix_ms":<integer>,"system_timezone","provider_sync_status",
"enumeration","events":[…],"events_returned":<integer>,
"omitted":[{reason,count}],"next_after_ms":<integer>?,
"next_after_index":<integer>?,"next_after_invitee":<integer>?}`. The last page
carries no `next_*`. Every other page is followed by a request with the same
range plus `read_id`, `after_ms`, `after_index` and, when present,
`after_invitee` — the continuation `fixtures/device-bridge-request-v1.json`
pins in `continuations`. A page carries at most 96 KiB of events
(`MAX_CALENDAR_PAGE_BYTES`) so the reply clears the 128 KiB frame, and always
at least one event while events remain. One event whose own invitees do not fit
a page travels in fragments — the same event, each with the next part of its
invitee list, all but the last marked `invitees_continued:true` — and
`next_after_invitee` says where its list goes on. An event that cannot fit a
page even alone — without its guests, or with its largest guest — is left out
and named in the page's `oversized` list (its calendar, `calendar_item_id`,
dates, the `field` to blame and its `bytes` against the `limit` that fits), and
the rest of the read arrives; so does what the helper itself could not carry.
Nothing is trimmed and
nothing is reported as incomplete because of a ceiling of Orbit's: the
translator's `orbit_calendar` walks every page and joins them, so Deimos asks
once. A page the Mac takes longer than 10 s to fill is sent with what it has.

`read_interrupted` carries `calendar_read_restarted` or `capture_stopped` in
`cause.kind`; `privacy_stopped` is separate. The first means the reader restarted
or the read was replaced; `helper_restarted` identifies helper restart.
`capture_stopped` means a local macOS capture stop, such as lid closure/inactive
session. The translator restarts these reads from the beginning at most twice
and reports attempt counts on failure. Privacy stop is never retried: the user
must rearm locally.

Refusals remain distinct from empty results. `permission_denied`,
`permission_not_granted` and `permission_unknown` name the permission;
`calendar_backend_unavailable` names the absent reader; `helper_reply_invalid`
keeps field/expected shape; `helper_refused` keeps `helper_code`;
`calendar_read_limit` keeps limit/counts. `privacy_stopped` and
`invalid_parameter` retain typed causes. Current Macs send only typed refusals,
not loose restart codes. Historical `legacy.text` receipts remain readable with
bounded detail. Missing permission never becomes zero events.

A Deimos read decides nothing, asks nobody and leaves no local record: the
activity log that once showed it was retired.

Remote `control_tools` reads the Mac engine catalogue by page, without an
additional Orbit observation permission. `{}` starts; `{"after_index":integer ≥ 0}`
continues. Other shapes yield `invalid_parameter` naming the field. Its result

is `{"tools":[{name,description,input_schema}],"after_index":<integer>,
"total":<integer>,"next_after_index":<integer>?}`. `after_index` echoes the index
asked for, `total` is the number of tools in the whole catalogue, and
`next_after_index` is absent exactly on the last page. A page carries at most
96 KiB of tools so the reply clears the 128 KiB frame limit with its envelope,
and a page always carries at least one tool while tools remain. Nothing between
the engine and the caller removes a tool: the length of a tool's description is
not a reason to drop it, and a tool whose own detail cannot fit a page travels
with its name, a null `input_schema` and a notice in `description` naming why.
`total` is therefore the number the engine declares. The caller walks the pages and
assembles the catalogue; the tool `orbit_control_tools` does this walk itself,
so an assistant still asks once. `after_index` and `total` are required;
`next_after_index` may be absent on the last page. An empty catalogue is valid.
`perform_action` depends on macOS permissions and accepts
`{"action":{"tool":"<tool>","arguments":{...}}}`. `tool` must be declared by the
engine, 1–128 ASCII bytes (letters, digits, `_` or `-`);

the whole nested action is bounded to 16 KiB and the Mac validates the exact
typed arguments, then runs it: the macOS permissions are the only consent and
there is no confirmation on top ([control policy](control-policy-v1.md)). One
attempt only. The `{"adapter_id":"<uuid>","effect_id":"<uuid>"}` form went with
the native adapters.
The request route bounds how long it waits for completion: after
reserving the request in `operations`, it waits for the existing device-reply
receipt worker for up to `[device_bridge].action_inline_wait_seconds` (default
2.5, range 0–30). A result persisted within that bound returns HTTP 200 in the
same envelope as the action-result route below, including its operation id.
Otherwise it returns HTTP 202 with
`{"state":"pending","outcome":"in_progress","operation_id":"<uuid>"}`.
`in_progress` means the Mac has the action and it has not finished — it never
means somebody is being asked to permit it. The old `awaiting_approval` outcome
is no longer accepted from the hub.

`POST /internal/v1/device/action-result`, signed with the same bridge key over
`{protocol,device_id,operation_id}`, reads that operation without dispatching or
retrying it. It returns one of exactly six outcomes: `in_progress`,
`rejected`, `expired`, `performed` with its receipt, `unknown` after an attempted
send, or `failed` with a stable code, notice and next step. An `in_progress`
answer also says where to read the outcome, so nothing about it invites the
conclusion that a permission was needed. A device-side
admission refusal may still return synchronously before a human proposal exists.
The receipt keeps both IDs, `attempted` and `retry:"no_repetir"`; `unknown` is
never retried. Current refusals include `permission_denied`, `permission_unknown`,
`permission_not_granted`, `invalid_parameter`, `busy` and `privacy_stopped`,
with cause, numbers and retry policy.

The hub validates the envelope (`protocol`, identifiers, parameter/reply objects,
exactly one result or refusal), size and HMAC/nonces. It does not model each
capability's content or discard unknown/null fields. Capture storage, device
correlation, quotas/deadlines and the action journal remain hub responsibilities.
Delivering captures replaces `capture_id` with `data_base64`.
New replies/receipts include `device_version`, null if unreported. The translator
validates results and names the field, expected shape and version on violations;
the Mac receives envelope errors, not consumer result-validation errors.

Capability models live in `server/orbit_mcp/bridge.py` and the Mac.
`contracts/fixtures/bridge/` is generated from Rust and consumed by both.
`read_id` allows 128 bytes and travels only with `after_ms`/`after_index`.
Extra keys are rejected by MCP and the corresponding Mac boundary. MCP window
filters retain a 1024-character budget. Actions are measured as canonical JSON,
at most 16384 bytes. Uncertain outcomes never authorize repetition.

### Assistant folders

Remote `files_list`, `files_search` and `files_read` read the folders the
user chose in Ajustes with the macOS panel, at any level; `files_write`,
`files_make_folder`, `files_move` and `files_trash` change them only where the
user set the folder to «Leer y cambiar» (`change`; every folder starts at
`read`). That choice and that level are the only consent: there is no
confirmation, expiry or switch. No macOS permission is consulted; the privacy
stop refuses them and a missing helper is `helper_not_running`. Parameters of
the reads (pinned in `fixtures/device-bridge-request-v1.json`):

- `files_list`: `{}` lists the folders themselves, each entry named by its
  whole path, with its `level` (`read` or `change`) and
  `unavailable:{kind,…}` when its bookmark does not open;
  `{"path":<absolute>,"after_index"?:int ≥ 0}` lists one folder inside them.
  Result `{path?,entries:[{name,kind:"file"|"folder"|"link"|"other",
  size_bytes?,modified_ms?,unavailable?,level?}],total,after_index,next_after_index?}`,
  sorted by name, at most 200 entries (`MAX_LIST_ENTRIES`) and 96 KiB
  (`MAX_PAGE_BYTES`) per page. A link is listed, never followed.
- `files_search`: `{"query":<1–256 bytes>,"path"?:<absolute>,"content"?:bool}`.
  Names match ignoring case and accents; with `content` also the lines of
  UTF-8 files without NUL. Result `{query,path?,content,results:[{path,kind,
  size_bytes?,line?,snippet?}],visited,files_read,bytes_read,partial_files,
  stopped?:{cause,limit}}`. `cause` is `results` (50), `visited` (20,000
  entries), `files_read` (1,000), `bytes_read` (32 MiB), `deadline` (10,000 ms)
  or `page_bytes`; each file is searched in its first MiB, and
  `partial_files` counts those read in part. A search never follows a link.
- `files_read`: `{"path":<absolute>,"after_index"?:int,"after_page"?:int}`.
  Result `{path,size_bytes,modified_ms?,content,…}` where `path` is canonical:
  `content:"text"` with `text,after_index,next_after_index?` (48,000 bytes per
  page, `MAX_TEXT_PAGE_BYTES`, cut at a character); `content:"pdf"` with
  `pages:[{page,text}],page_count,after_page,after_index,next_after_page?,
  next_after_index?` (PDFKit text, at most 50 pages per answer); or
  `content:"image"` with `capture_id,width,height,mime_type:"image/png",
  sha256,source_width,source_height`. The image is fitted within 1280×1024 and
  700,000 bytes and uploaded by `PUT /v1/captures/{capture_id}` like a
  screenshot; the hub swaps `capture_id` for `data_base64`. A PDF over 64 MiB
  or an image over 32 MiB is refused before it is opened. Text has no file-size
  ceiling: it is read a page at a time.

Paths are absolute, at most 1024 bytes (macOS `PATH_MAX`). The Mac resolves the
path with `realpath` and admits it only when that canonical path is a folder or
lies inside one, by whole components; a link or `..` that leads out is refused
like any other path outside. Refusals: `no_folders`; `outside_folders`
`{path,resolved,folders}` (the path asked, where it led when the path as
written lies inside a folder — a link in it — and that differs, and every
folder); `folder_unavailable {path,cause}` with `cause.kind`
`bookmark_unresolvable {domain,code}`, `not_a_folder`, `access_denied {errno}`,
`path_too_long`/`bookmark_too_large {bytes,max_bytes}`;
`file_unavailable {path,cause}` with `cause.kind` `not_found`, `not_a_file`,
`not_a_folder`, `not_text`, `pdf_unreadable`, `image_unreadable`,
`image_does_not_fit {smallest_png_bytes,max_png_bytes}`, `changed`,
`read_failed {errno}`, `past_end {after_index,size_bytes}`,
`not_character_boundary {after_index}`, `past_last_page {after_page,page_count}`;
and `file_too_large {path,content,bytes,max_bytes}`. A path written outside
every folder gets the same `outside_folders` with `resolved:null` whether it
exists or not; a missing path written inside a folder, in any letter case, is
`not_found`. A request the helper has not answered within 20 s, both of its
steps counted from its arrival, is `timeout {operation:"files",waited_ms,deadline_ms}`;
a helper that restarts mid-request is `read_interrupted` (`helper_restarted`),
one that is gone `helper_not_running`. A folder removed meanwhile is not read
or answered from: the request is decided with the folders that remain.

The changes (`fixtures/bridge/requests/files_*.json`), each answered with
`{change,…}` and canonical paths:

- `files_write`: `{"path","text","mode":"create"|"replace"|"append"}`.
  `create` makes a new file and is refused when anything is there; `replace`
  writes the whole text of an existing file beside it and renames it over it;
  `append` adds to its end. `text` is UTF-8 without NUL or a control character
  other than tab, line feed and carriage return, at most 48,000 bytes
  (`MAX_FILE_WRITE_BYTES`, the read's page): a longer file is written with
  `create` and then `append`. Result `{change:"written",path,mode,
  bytes_written,size_bytes}`.
- `files_make_folder`: `{"path"}`, in a folder that exists. Result
  `{change:"folder_made",path}`.
- `files_move`: `{"from","to"}`, both in folders at `change` (two different
  ones allowed). Never over what is there, never between volumes. Result
  `{change:"moved",from,to}`.
- `files_trash`: `{"path"}`. To the Trash (`FileManager.trashItem`), never
  deleted outright. Result `{change:"trashed",path,trashed_to}`.

A change's path is resolved to its folder (links and `..` followed) and its
last name, not followed: not empty, `.` or `..`, at most 255 bytes
(`invalid_parameter` with `expected.kind:"file_name"`). Refusals, beside the
reads' `outside_folders`, `folder_unavailable` and `file_unavailable`:
`folder_read_only {path,folder,level}` (the folder holding it and its level;
the user can change it in Ajustes); `folder_root {path}` (a folder the user
gave is never moved, renamed or sent to the Trash); `file_unavailable` with
`cause.kind` `parent_not_found`, `already_exists`, `link`, `no_trash`,
`cross_volume`, `no_space`, `permission_denied {errno}`, `read_only_volume`,
`write_failed {errno}` or `partly_written {written_bytes,errno}` (an `append`
that stopped part way and could not be undone; `retry:check_outcome`); and
`file_change_unknown {path,cause}` with `cause.kind` `timeout
{waited_ms,deadline_ms}`, `helper_restarted`, `helper_gone`, `reply_invalid` or
`interrupted` (with `interruption`), `retry:check_outcome`: the change was with
the helper and may have been applied. The hub journals a change like
`perform_action` (reserved before the Mac hears of it, never sent twice) and
answers once the journal holds its outcome: `performed` with `result`,
`failed` with the Mac's refusal, or `unknown` (`device_reply_timeout`,
`receipt_lost`, or a refusal whose retry is `check_outcome`), which is never
repeated: the caller checks with a read first. A change's body is at most
103,089 bytes (`MAX_BRIDGE_FILE_CHANGE_BODY_BYTES`): the text at two bytes a
byte once escaped, a path at six, and the envelope. A Mac whose Orbit predates
the changes refuses them as `invalid_parameter` with `parameter:"request"` and
`expected.kind:"valid_identifier"`; orbit-mcp tells the assistant that Orbit on
that Mac has to be updated.

If encoded `device.reply` exceeds 131072 bytes (128 KiB, the outgoing WebSocket
JSON frame limit), the device sends a replacement with the same `id`/`request_id`
and a typed `too_large` refusal: `resource:"message"`, original `bytes` and
`max_bytes:131072`. It excludes the original result. Existing refusals and replies
without `request_id` are not replaced; the replacement must itself fit.
An oversized `chat.send` is reported locally with size/limit and neither it nor
a substitute is sent.

`PUT /v1/chunks/{chunk_id}` accepts bounded binary audio and headers
`X-Orbit-Recording`, `X-Orbit-Track`, `X-Orbit-Sequence`, `X-Orbit-SHA256`.
Returns `{chunk_id,sha256,durable:true}` only after durable persistence. Same
ID+same bytes is idempotent; same ID+different bytes is a conflict.

IDs are stable non-path ASCII strings of up to 121 characters. Audio is a
self-contained WAV PCM16, at most 8 MiB. Optional capture metadata must arrive
as a complete set: `X-Orbit-Started-At-Ms`, `X-Orbit-Monotonic-Ns`,
`X-Orbit-First-Sample`, `X-Orbit-Frames`, `X-Orbit-Sample-Rate`,
`X-Orbit-Channels`. Format/count must match WAV; repeated bytes with changed
metadata also conflict. Wall-clock start is estimated, not word alignment.
New clients additionally send optional `X-Orbit-Capture-Epoch-Id` (UUID), requiring
the complete capture metadata set. It identifies one native capture epoch, not a
server timestamp or session. The hub preserves it in encrypted metadata, group
manifests and each source, and never groups different epochs or an epoch with
legacy untagged audio. Absent legacy epochs stay absent: old audio, metadata and
receipts are not rewritten. An opaque keyed equality index supports scoped reads.

`POST /v1/recordings/{uuid}/finalize` accepts
`{tracks:[{track,chunk_count,last_sequence,total_frames}],gaps,started_at_ms,finalized_at_ms,title?,kind?,event?,muted_spans?}`.
`title` is optional for compatibility with older devices and, when present, is
a string of at most 256 characters. The hub stores it with the encrypted
recording manifest. `kind` is `meeting` (the default) or `voice_call`;
`event` is the calendar event the meeting was started from, in the shape of a
note's `event` (`{title,starts_at_ms,ends_at_ms,attendees,calendar_item_id}`).
The body is bounded to 512 KiB, the largest valid event escaped.
It verifies durable chunk counts, contiguous sequences and sample totals. The
same manifest is idempotent; a different one or new chunks after it conflict.

A track may add `missing_sequences`: chunks the device kept but the hub refused
for good, in increasing order within `0..last_sequence`, at most 1 024 per track
(`MAX_DECLARED_MISSING_CHUNKS`). Then `chunk_count` and `total_frames` count the
chunks the hub holds, `last_sequence` is the last one the capture produced, and
the hub must hold every other sequence up to it; anything else is
`manifest_mismatch`, and an unordered or oversized list `invalid_manifest`. The
hub transcribes around each hole. `GET /v1/recordings/{uuid}` then says, in
`transcript.missing_audio`, each hole's `track`, `at_ms` from the meeting's
start, `duration_ms` (each `null` when the chunks around it do not tell) and its
`chunks`; the note's transcript carries a line at that time saying the audio is
missing. The field is additive: a manifest without it (a 0.10.1 device) is
checked and stored exactly as before, so its retried closure still matches.

The manifest may add `muted_spans: [{start_ms,end_ms}]` («Silenciar»): where
the device sent silence for the microphone track, in milliseconds from
`started_at_ms`, each ending at or after it starts, at most 256
(`MAX_MUTED_SPANS`, the Mac's `orbit_core::microphone_mute::MAX_MUTED_SPANS`);
anything else is `invalid_manifest`. The system's audio is never muted.
`GET /v1/recordings/{uuid}` then says them in `transcript.muted_microphone`,
the note's transcript carries a line at each start («Micrófono silenciado ·
12:04 – 12:30»), and the final pass compares no draft group wholly inside one
with the final words and keeps no final microphone word that starts inside
one: what a model hears in that silence is not speech. The field is additive:
a manifest without it is stored as before, and a hub without it ignores it.

Finalizing a `meeting` asks for its note at once, with the manifest's title and
event and the series' template; a `voice_call` gets no note and is not listed.

`GET /v1/recordings/{uuid}/transcript`, paged `…/archive` and `…/live-transcript`
are retired and return 404: the Mac no longer copies hub meetings. The assistant
uses `POST /internal/v1/meetings/transcript`.

Finalized means capture ended. Complete requires both tracks and zero declared
gaps regardless of ASR state; ready additionally requires all chunks transcribed.

Pipeline v2 ASR uses immutable, non-overlapping groups of approximately 20 seconds
from one contiguous track, capped at 128 original sources and 20 MiB. Finalize,
source boundary or a 30-second durable receipt deadline flushes partial groups.
A sequence hole can be an upload still in transit: it waits for that same
deadline or finalization, rather than immediately declaring an audio boundary.
Adjacent sources with incompatible epoch, format, sample counter or native clock
still close a boundary immediately. No group crosses a sequence hole; a source
arriving after a group was sealed never rewrites that group's transcript.
Segments expose `group_id`, `track`, `sequence`, `last_sequence`, `frames`,
`source_chunk_ids`, `sources:[{chunk_id,sequence,sha256,capture_epoch_id?,first_sample,frames,sample_rate,channels,monotonic_ns,started_at_ms,wall_time_precision}]`,
`timing_precision:"group"`, `speaker:"unknown"`, `pipeline_version:2`,
`flush_reason`, `state`, `error_code` and `text` only when completed. One text
belongs to the whole group, never each one-second source. Multi-source segments
do not have a singular `chunk_id` or `source_sha256`. Legacy ASR remains a
one-source pipeline-v1 segment with `timing_precision:"chunk"`, without rerunning
the provider. Unassigned chunks have `state:"awaiting_group"` and no text.

### Note templates and assignment

All routes use a paired device bearer token and share the personal hub's
templates and series assignments. Existing storage keys remain unchanged.

- `GET /v1/note-templates` →
  `{"templates":[{id,name,context,sections:[{name,instructions}],builtin,forked_from,updated_at_ms}]}`.
  The six built-ins come first (`builtin:true`, null origin/time), then custom
  templates in creation order. `forked_from` is `{id,name}` or null.
- `PUT /v1/note-templates/{id}` with `{name,context,sections,forked_from?}` creates
  (201) or replaces (200) a custom template. Client-selected IDs
  (`^[a-z0-9][a-z0-9_-]*$`, up to 64; daemon uses UUID) make a lost-receipt retry
  idempotent. Bounds: 1–12 sections, names 1–80 characters, context 4000,
  instructions 2000. Invalid fields yield `400 invalid_note_template`
  `{field,max,actual?}`. Built-in PUT/DELETE yields `409 note_template_builtin`
  `{template_id}`; edit by forking, preserving `forked_from` on replacement.
  At most 32 custom templates (`409 note_templates_full`
  `{templates,max_templates}`) and 768 KiB total list, to fit the daemon's
  1 MiB response budget (`413 note_templates_too_large` `{bytes,max_bytes}`).
  Content is encrypted.
- `DELETE /v1/note-templates/{id}` → `{template_id,deleted,links_released}`;
  idempotent, `deleted:false` if absent. Assignments revert to General;
  existing notes retain template name/sections.
- `GET /v1/note-template-links` →
  `{"links":[{calendar_item_id,template_id,updated_at_ms}]}`.
- `PUT /v1/note-template-links` with `{calendar_item_id,template_id}` assigns or
  changes a series template. Unknown template: 404. At most 256 assignments:
  `409 note_template_links_full` `{links,max_links}`.
- `DELETE /v1/note-template-links` with `{calendar_item_id}` →
  `{calendar_item_id,deleted}`.
- A series' template and dictionary saved together, from one of its meetings:
  `PUT /v1/recordings/{uuid}/series` (Meetings for the Mac).

`calendar_item_id` is the stable calendar event/series identifier, 1–1024 UTF-8
bytes without control characters, matching core's `MAX_LABEL_BYTES`.

`POST /v1/recordings/{uuid}/note` takes `{template_id?}`, replacing the retired
`{inputs,regenerate}` shape. It regenerates or first creates an older note.
Absent template selects the manifest event series' assignment, otherwise General;
an explicit template wins. `note.template_source` is `requested|series|default`
(absent on older notes). Document `template_id` is the requested value or null
when the hub chose. Title/event come from the manifest; owner/voices/private
notes are read from the hub when generating.

The note's two other routes read it and keep the user's edits. Neither checks
that the hub holds the recording: an id it does not have reads as a note
nobody asked for, and an edit to it as a note not written yet.

#### `GET /v1/recordings/{recording_id}/note`

The note as the hub keeps it: what the model wrote and the user's edits apart.

| in | field | type | |
|---|---|---|---|
| path | `recording_id` | string | a canonical UUID |
| reply | [The note document](#the-note-document) | | |

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `invalid_note_request` | | `recording_id` is not a canonical UUID |
| 409 | `recording_id_ambiguous` | `matches_at_least` | a legacy UUID held by two recording devices |
| 404 | `note_not_requested` | | nobody asked for this recording's note, or the hub does not have the recording |

#### `PUT /v1/recordings/{recording_id}/note/edits`

The user's edits, on the revision they started from. `title` and `sections`
each replace the edited value whole when sent (absent or null keeps it); `done` marks
are merged task by task. Each edit adds one to `revision`, and the hub
announces `recording.changed`. The body is at most 512 KiB.

| in | field | type | |
|---|---|---|---|
| path | `recording_id` | string | a canonical UUID |
| body | `base_revision` | integer ≥ 0 | required: the `revision` the edit started from |
| body | `title` | string \| null | at most 200 characters; absent or null keeps it |
| body | `sections` | [{name,markdown}] \| null | at most 12; a name of 1–80 characters, markdown at most 16 KiB of characters; absent or null keeps them |
| body | `done` | {task id: boolean} | at most 60 marks |
| reply | [The note document](#the-note-document) | | after the edit |

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `invalid_payload` | | an empty body |
| 413 | `too_large` | `resource`, `bytes`, `max_bytes` | a body over 512 KiB (`resource:"hub_request"`) |
| 400 | `invalid_note_request` | `field`, `max`, `min`, `actual` | `recording_id` is not a canonical UUID or the body is not JSON (no numbers), or `field` (`base_revision`, `sections.0.name`…) breaks its bound |
| 409 | `recording_id_ambiguous` | `matches_at_least` | a legacy UUID held by two recording devices |
| 409 | `note_not_ready` | | the note has not been written yet, or the hub does not have the recording |
| 409 | `note_revision_changed` | | the note is at another revision: read it again and send the same edit |

#### The note document

| in | field | type | |
|---|---|---|---|
| field | `recording_id` | string | |
| field | `state` | string | `not_configured`, `waiting_transcript`, `queued`, `generating`, `failed` or `ready` |
| field | `revision` | integer | grows with each edit and each new note |
| field | `attempts` | integer | generation attempts |
| field | `next_attempt_ms` | integer \| null | when the hub tries again, while `waiting_transcript` or `queued` |
| field | `error` | object \| null | the reason and its numbers, including `status` for a processing provider's HTTP refusal |
| field | `template_id` | string \| null | the template asked for; null when the hub chose |
| field | `note` | object \| null | what the model wrote, without the user's edits; null until written |
| field | `edits` | {title?,sections?,done} \| null | the user's edits; null when none. After a regeneration only `done` stays |
| field | `superseded_edits` | object \| null | the edits the last regeneration set aside, with those of earlier ones under `earlier`, newest first |
| field | `updated_at_ms` | integer | |

When a completed transcript is empty, the hub ends the request as
`state:"failed"` with `error:{code:"no_speech",words:0,segments}`. Here
`segments` counts the draft groups read, including groups with empty text.
The hub records this outcome at `INFO`, makes no request to a notes model,
adds no generation attempt and schedules no retry. A previous note and the
user's edits remain available. The Mac can still request another transcription
or generation. Mac 0.17.1 reads the existing `failed` phase as terminal.

### Meetings for the Mac

Device bearer authentication; errors include `code`, numbered `refusal` and `op`.
All paired devices read and edit every meeting in this personal hub. The
original recorder remains the storage key, including after its revocation.
Pairing, upload and finalization remain device-specific. See the
[read-scope audit](../docs/architecture/personal-meetings.md).

- `PUT /v1/device/profile` `{owner_name}` (1–128 characters, one line) →
  `{owner_name}`. The local mic uses it, otherwise “Micrófono local”.
- `GET /v1/recordings?before_ms=&before_id=&limit=` (`limit` 1–50, default 50) →
  `{meetings:[{recording_id,title,started_at_ms,duration_ms,capture,
  transcript,note}],more}`. Newest start first, ties by recording ID; includes
  open recordings, excludes voice calls. Legacy unfinalized voice notes are
  excluded when their only chunk is microphone sequence 0 lasting at least two
  seconds. Shorter legacy notes cannot be distinguished from a meeting's first
  second and remain listed. Title uses the explicit override, then manifest;
  open recordings use requested note title or a dated “Reunión del…” fallback.
  `transcript` is `none|pending|ready|failed`; `failed` includes terminal partial
  failures. `note` is `{state,short_summary}` or null. For an empty completed
  transcript, the failed note also carries `error:{code:"no_speech",words:0,segments}`.
  Continue with both the
  last `started_at_ms` and `recording_id` to avoid dropping tied starts.
  Without `before_id` only strictly earlier starts are returned.
- `GET /v1/recordings/{uuid}` →
  `{recording_id,title,started_at_ms,duration_ms,capture,language,
  speakers:[{key,track,name}],transcript:{state,pending_chunks,
  failed_groups:[{track,cause,attempts}],retranscribing?},
  note,private_notes:{text,revision}}`.
  Language is explicit user selection, otherwise most frequent among groups
  with text, otherwise configured `[meeting_transcription] language`.
  Null means neither text nor configured language; never “auto”.
  During language change, `retranscribing:{language,done,total}` counts newly
  returned groups against those requested by that change.
  List rows and the document optionally add `recorded_on:{device_id,name}`
  when more than one Mac has paired, revoked devices included. Documents may
  also add `event:{title,starts_at_ms,ends_at_ms,attendees,calendar_item_id}`
  from the shared manifest. The app names the recording Mac and explains
  that pending audio must upload from there.
  `note` is null or `{state,revision,attempts,next_attempt_ms,error,
  template_id,note,edited:{sections},superseded_available,updated_at_ms}`.
  The `error` has the same shape as in [the note document](#the-note-document).
- `GET /v1/recordings/{uuid}/turns?offset=` →
  `{turns:[{at_ms,speaker_key,text}],next_offset,total}`. Names come from the
  document's `speakers`. Pages allow 256 KiB JSON turns and at least one turn;
  `offset > total` yields `400 invalid_parameters` `{field,actual,max}`.
- `PUT /v1/recordings/{uuid}/speakers` `{names:{key:name|null}}` → `{speakers}`.
  Null restores the default. Unknown keys yield `400 unknown_speaker`.
  Renames affect reads, assistant tools and future notes, not existing note text.
- `PUT /v1/recordings/{uuid}/title` `{title}` → `{title}`. Changes list/document/
  assistant list and future notes, not existing notes. Trimmed to one line;
  empty removes the override. Over 256 characters yields `400 invalid_parameters`
  `{field:"title",actual,max}`; controls yield the same code with `{field:"title",max}`.
- `PUT /v1/recordings/{uuid}/language` `{language}` → `{language,requeued}`.
  Requires two lowercase ISO 639-1 letters, not “auto” or “es-ES”:
  `400 invalid_parameters` `{field:"language"}` otherwise.
  Repeats groups with text in another language and recognition in flight;
  old text remains while `transcript.retranscribing` reports progress.
  If any repeat and a note exists, regenerate with its template after transcript
  completion, preserving edits in `superseded_edits`. A later regeneration
  keeps the sets an earlier one set aside under `superseded_edits.earlier`,
  newest first; the top-level `title`/`sections` are always the latest.
  Same language: `requeued:0`. Failed textless groups wait for explicit Retry,
  which uses the new language. Retained audio is never deleted; unreadable
  `invalid_group_audio` leaves everything unchanged and yields
  `409 meeting_audio_unreadable` `{groups,total,cause:"invalid_group_audio"}`.
- `PUT /v1/recordings/{uuid}/private-notes` `{text,base_revision}` → `{revision}`.
  At most 65536 characters. A stale revision yields `409 stale_revision`
  `{revision,base_revision}`. Generation reads these notes. Legacy note-request
  private text is preserved at revision 0.
- `GET /v1/series/previous-meeting?calendar_item_id=&before_ms=` →
  `{calendar_item_id,before_ms,previous}`: the latest closed meeting (not a
  voice call, not an open recording) across every device whose manifest event carries that series
  key and that started before `before_ms`, latest start then highest recording
  ID. Hoy shows its open tasks as «Pendiente de la última vez» for the next
  meeting of the series. `previous` is null when the series has no such
  meeting — a fact, not an unknown — or
  `{recording_id,title,started_at_ms,note}`. `note` is null when nobody asked
  for it, otherwise `{state,revision,short_summary,action_items}`; until the
  note is written `short_summary` and `action_items` are null (unknown, never
  an empty list). Each task is `{id,owner,text,due,done}`, as the note's Actions
  tab has it with the user's marks; marking one is the note's own
  `PUT …/note/edits` `{base_revision: revision, done:{id:bool}}`, which
  announces `recording.changed` for that recording. Both query parameters are
  required: a missing one, or a key that is not one (empty, control
  characters, over 1024 bytes with `bytes,max_bytes`), yields
  `400 invalid_parameters` `{field,…}`. A hub before this route answers 404
  without a code; the Mac reads that as unknown, never as «no earlier meeting».
  Optional `&title_digest=`: the SHA-256, in lowercase hexadecimal, of the next
  meeting's title words (lowercase, words made only of digits left out; see
  `contracts/fixtures/series-title-keys-v1.json`). When the series has no such
  meeting, `previous` is the latest of the same meetings whose own title, or
  the name the user gave it, has that digest: a meeting recorded by hand with
  the event's title carries no series. The title never travels as text. A
  value that is not 64 hexadecimal characters yields `400 invalid_parameters`
  `{field:"title_digest",chars,expected_chars}`; a hub up to 0.11 ignores it.
- `PUT /v1/recordings/{uuid}/series` `{template_id,dictionary_id:string|null}`
  or `{template_id,dictionary_ids:[string]}` →
  `{recording_id,calendar_item_id,template_id,dictionary_id,dictionary_ids}`:
  «Usar lo mismo en toda la serie». The meeting's series takes this template
  (the link of `PUT /v1/note-template-links`) and these dictionaries (`select`
  with `use_for_series:true`; null or `[]` leaves the series without one) in one
  transaction: either both are saved or neither. `dictionary_ids` in the reply
  is in the person's dictionary order and `dictionary_id` is its first, or null.
  The body carries one of the two fields, never both. The meeting's own dictionary
  choice is cleared so it follows its series; written notes keep their template
  until written again. Refusals name their cause and numbers, and nothing is
  saved: `404 recording_not_found`, `409 meeting_series_missing` (the meeting
  has no calendar series), `404 note_template_not_found` `{template_id}`,
  `409 note_template_links_full` `{links,max_links}`,
  `404 dictionary_not_found`, `400 invalid_dictionary_id`,
  `409 dictionary_series_full` `{series,max_series}`,
  `413 dictionaries_too_large`/`dictionary_too_large` `{bytes,max_bytes}`,
  `400 invalid_parameters` `{field}` (`dictionary_id` when neither field is
  sent, `dictionary_ids` when both are or the list names over 32, with
  `{ids,max_ids}`). The language is not a property of the
  series: it stays the recording's (`PUT …/language`). A hub before this route
  answers 404 without a code; the Mac names it `hub_route_missing`.
- `DELETE /v1/recordings/{uuid}` → `{recording_id,deleted:true}`: «Borrar
  reunión» and «Terminar sin guardar». See [Deleting a recording](#deleting-a-recording).
- WebSocket `recording.changed {recording_id, change}` reaches every connected Mac after closure, group completion/failure, note state/edit changes,
  names, private notes, title or language changes, or its deletion;
  retranscribed groups notify on return. `change` is the change's number:
  see [Changed meetings](#changed-meetings). Fixture: `contracts/fixtures/hub/events/recording.changed.json`,
  consumed as `HubEventKind::RecordingChanged`.

**Edits at the same time.** Two Macs may edit the same meeting; nothing is
merged but the task marks:

- The note (`PUT …/note/edits`): the last edit to reach the hub wins, not the
  one with the later Mac clock. An edit on an old revision is refused with
  `409 note_revision_changed`, and the Mac reads the note again and sends the
  same edit on the current revision. The note's title, and its sections as one
  list, are each replaced whole when sent; task marks (`done`) are merged task
  by task. The other Mac is not told that its edit was replaced.
- The private notes: the same, with `409 stale_revision`.
- The meeting's title (`PUT …/title`) carries no revision: the last one to
  reach the hub replaces it.
- Reminders: the latest `edited_at_ms` wins, as their paragraph says.

Merging edits made in two places is left for a later version.

Unknown recordings yield `404 recording_not_found`. A legacy UUID shared
by two recording devices yields `409 recording_id_ambiguous` with
`matches_at_least`, rather than selecting an arbitrary meeting.
Template content never enters logs.

#### Changed meetings

The hub numbers every change it announces as `recording.changed`, so that a
Mac that was away reads again only the meetings that changed.

- Each notice carries `change`, an integer that grows with every notice, in
  the order the notices are sent; `ready` carries `change` too, the latest
  number this start gave (its first, before any change, which no notice
  carried), read once that socket already listens, so a later change reaches
  it as a notice. A change is numbered just before its notice is sent, after it was
  saved.
- The numbers are this start of the hub's: each start begins at a random
  number below 2⁵² (every number stays exact in a JSON reader), and the log is
  kept in memory only. Nothing of it is written to the database.
- `GET /v1/recordings/changes?since=N`, with the device token →
  `{"latest": M, "recordings": [recording_id…] | null}`: the meetings that
  changed after `N`, each once, by its last change, the oldest first.
  - `[]`: nothing changed after `N`.
  - `null`: unknown, never «nothing»; read the list again. It answers a
    number from another start of the hub (a restart, or a restored database),
    one older than what the log still holds, and one above `latest` (another
    hub's, or one this hub never gave). A number from another start falls in
    this start's range with a chance of one in 2⁵² per change.
  - The log holds each meeting once, by its last change, up to 1,000
    meetings (`MAX_CHANGED_RECORDINGS`). With one more, the meeting changed
    longest ago leaves and a number from before its change is `null`. The
    longest answer stays well within the 1 MiB the Mac reads.
  - The token is checked first: without it, or with a revoked or unknown one,
    `401` whatever `since` says, and no `latest`. `since` missing, empty, or
    anything but ASCII digits (no sign, spaces, `_` or other digits), or more
    than 4,300 of them →
    `400 invalid_parameters` `{field: "since"}`.
- Absent from an older hub: its notices and `ready` carry no `change`, and the
  Mac reads the list as before. Such a hub answers this route
  `400 invalid_parameters` `{field: "recording_id"}`, so the Mac asks only a
  hub whose `ready` said `change`.

### Deleting a recording

`DELETE /v1/recordings/{uuid}` authenticates the caller, resolves the original
recording device, and deletes that recording and everything made from it in
one transaction: its chunks, their
transcription jobs and receipts, its transcription groups and their text, the
manifest, the final pass, its transcript and voices, the note with its tasks
and edits, the speakers' names and per-turn corrections, the private notes,
the title, the language and the meeting's own choice of dictionaries. The
person's dictionaries themselves stay, the series' among them, and so do the
templates, their links to series, device profiles and conversations. The hub
keeps meeting audio in its database, so no file is removed; the nightly copy
keeps the database from before the delete for its retention
([self-hosting](../docs/self-hosting.md)). The log line `recording_deleted`
carries counts only.

- Answer `200 {recording_id, deleted: true}`, also for a recording deleted
  before or never received: the Mac may have thrown one away before any chunk
  reached the hub. Repeated deletes resolve the original device from its tombstone.
- The hub keeps the identity (`deleted_recordings`: device, recording, time;
  no content), so nothing of it comes back: a later `PUT /v1/chunks/{id}` or
  `POST …/finalize` for it is refused `409 recording_deleted`, and the other
  meeting routes answer it `404`, as a recording the hub no longer holds. A
  final pass or a note that was being written when it was deleted ends
  without writing anything.
- Refusals: `400 invalid_parameters` `{field:"recording_id"}`,
  `401 unauthorized`, `403 revoked` (caller), or `409 recording_id_ambiguous`
  `{matches_at_least}` for a legacy UUID collision.
- Every connected Mac gets `recording.changed {recording_id}`, and
  read the list again without it.
- **`ready`** adds `recording_delete: true`. A 0.11 hub sends no such field
  and answers the route `405 invalid_request` (FastAPI's answer to an unknown
  method on a known path). A Mac that saw a `ready` without it refuses both
  orders at once and changes nothing; one that queued an order without
  knowing reads the 405, or a 404 without a code, as a missing route: it
  keeps everything of a saved meeting (the meeting is listed again) and says
  «Actualiza el hub para borrar reuniones»; a recording it already threw away
  keeps its order until a hub can take it.

On the Mac the order waits in the notes outbox (`NoteOrder::Delete`, one per
meeting, before the meeting's other orders) until the hub answers, also across
restarts; see [storage](../docs/architecture/storage.md).

### Recording context (retired)

`GET` and `POST /v1/recordings/{uuid}/context` were retired on 2026-10-15
with their only consumer, the terminal's context query. They answer
404. The index table a hub kept for them is left in place, unread.

Device revocation closes active sockets and rejects uploads. It does not
remove the person's meetings or stop processing audio already on the hub. Administrative
operations are local CLI commands, not exposed to the device transport.

## Meeting dictionaries

Both routes use a paired device bearer token and share the person's dictionaries.
Updates retain each dictionary's original device storage/encryption key.
A legacy duplicate dictionary UUID refuses mutation as `409 dictionary_id_ambiguous`
with `matches_at_least`, rather than overwriting an arbitrary copy.
Names, terms, wrong forms and series titles/keys share an AES-GCM body; neither
errors nor logs include that content.

A meeting, or a series, uses several dictionaries. Their order is always the
person's dictionary order, the order of `GET /v1/meeting-dictionaries` (oldest
first), whatever order a request names them in. When two of a meeting's
dictionaries correct the same heard form (case-insensitively) to different
words, the first in that order wins; adding such a word answers with a
`conflicts` warning. Hubs up to 0.10.1 took one dictionary per meeting and per
series: their stored choices read as lists of one, and the single-dictionary
shapes below keep working for Macs up to 0.10.1. A Mac knows a hub takes lists
when its meeting documents carry `dictionary.dictionary_ids`; with an older hub
it sends one dictionary.

- `GET /v1/meeting-dictionaries` →
  `{dictionaries:[{id,name,terms:[{id,correct,wrong:[string]}],
  series:[{calendar_item_id,title}]}]}`. A series can appear in several.
- `POST /v1/meeting-dictionaries/orders` takes one order:
  - `{action:"save",dictionary_id,name}` creates/renames. The client chooses a
    UUID; repetition preserves entries/series.
  - `{action:"select",recording_id,dictionary_ids:[string],use_for_series:false}`
    sets the meeting's own list; `[]` removes it and the meeting inherits its
    series' list. With `use_for_series:true` the series' list becomes exactly
    these (`[]` releases the series) and the meeting's own list is cleared.
    Reply: `{dictionaries:[…]}`, the chosen ones in the person's order.
    The single form `{…,dictionary_id:string|null,…}` is a list of one (null:
    `[]`) and replies as before: the dictionary, or `{dictionary_id:null}`.
  - `{action:"correct",recording_id,dictionary_ids:[string],wrong,correct,name?:string|null}`
    saves one correction in every listed dictionary in one transaction: all or
    nothing. `name` creates, under that name, the listed dictionaries that do
    not exist yet; without it an unknown one is `404 dictionary_not_found`. The
    meeting then uses every listed dictionary: those it did not use are added
    to its own list (an inherited list becomes its own). Reply:
    `{dictionaries:[…],conflicts:[…]}`.
    The single form `{…,dictionary_id,…}` behaves as in 0.10.1: it keeps a
    meeting choice, explicit or inherited, that already has that dictionary,
    and otherwise makes that dictionary the meeting's only one. It replies with
    the dictionary and `conflicts`.
    Wrong forms for the same correct form share an entry; the corrected entry
    moves to the most recent end; a form moves out of any other entry of the
    same dictionary.
  - `{action:"remove_correction",dictionary_ids:[string],wrong,correct}` is
    «Deshacer» a correction: in each listed dictionary, `wrong` leaves the
    entry of `correct`, and an entry left without forms goes. It does not give
    back a mapping the correction replaced. Repetition is harmless; an unknown
    dictionary is `404 dictionary_not_found` and nothing changes. Reply:
    `{dictionaries:[…]}`.
  - `{action:"remove",dictionary_id,entry_id}` removes the entry and all wrong
    forms; repetition is harmless.
  An order names its dictionaries with `dictionary_ids` or `dictionary_id`,
  never both: `400 invalid_dictionary_order` `{field:"dictionary_ids"}`; with
  neither, `{field:"dictionary_id"}`. A list over 32 is refused with
  `{field:"dictionary_ids",ids,max_ids}`, and `correct` or
  `remove_correction` with an empty list with `{field:"dictionary_ids"}`.
  Repeated ids count once.

Each conflict is `{wrong,correct,dictionary_id,other_dictionary_id,other_name,
other_correct,applied_dictionary_id}`: the correction just saved in
`dictionary_id`, another dictionary of the meeting that hears `wrong` as
`other_correct`, and the dictionary whose correction the meeting shows (the
first in its list). `[]` when there is none.

The series becomes known at finalization. Open drafts have no series hint;
after closure, retries and final-pass windows can use it. Chunk uploads carry
no dictionary or series data.

Meeting documents add `dictionary:{dictionary_id:string|null,
dictionary_ids:[string],source:"requested"|"series"|null,
series:{calendar_item_id,title}|null}`. `dictionary_ids` is the meeting's list
in the person's order (its own, else its series'), `dictionary_id` its first or null.
An empty list means no dictionary; an absent `dictionary` means unknown, for
example an older hub or a Mac without the hub read, and an absent
`dictionary_ids` a hub up to 0.10.1.

`turns.py` combines the meeting's dictionaries, the first winning each heard
form, and replaces whole words/phrases in one case-insensitive pass, longest
phrase first. App, notes, questions and `orbit_transcript` share this read.
Segment output applies corrections after final-pass words are joined.
Originals are unchanged; removing an entry reverses the correction.
Existing notes retain text until regenerated.

The note model receives the correct forms of all the meeting's dictionaries in
all parts and reductions. Draft groups and final windows send complete,
most-recent terms in a multipart `prompt` bounded to 160 characters including
`Glosario: `, separators and final period: `Glosario: term, term.`. The first
dictionary's terms count as the most recent. No terms means no prompt. This
conservatively budgets for Whisper's last 223 tokens without a tokenizer; it
does not guarantee a token count for arbitrary Unicode. Repeated recognition
rereads the hint.

Hub-only bounds: 32 dictionaries, 128 terms each, eight forms per term,
128 characters per form, 80 per name, 256 total series; 192 KiB per dictionary
(one item of the 256 KiB library read), 768 KiB per HTTP list, 16 KiB per order.
Refusals include `code`, a content-free message and numbers:
`dictionary_full {terms,max_terms,dictionary_id}`,
`dictionary_text_too_long {field,characters,max_characters}`,
`dictionary_forms_full {forms,max_forms,dictionary_id}`,
`dictionaries_full {dictionaries,max_dictionaries}`,
`dictionary_too_large {bytes,max_bytes,dictionary_id}`,
`dictionaries_too_large {bytes,max_bytes}`,
`dictionary_series_full {series,max_series}`. `dictionary_id` names which
dictionary of an order into several is full.
`dictionary_series_missing` means the series is unknown, not a zero count.
The Mac carries numbers to the UI, and a correction's `conflicts` too, by the
order's target, to show beside it. On order confirmation the daemon invalidates
all meeting/library reads once, as for templates, rather than one WebSocket event
per historical meeting. app-core does not reuse closed turns when a dictionary
exists or that fact is unknown. Unconfirmed orders retain the written correction
for resending and report the transport cause.

## Request transcription again

`POST /v1/recordings/{id}/final-pass` accepts any paired device's bearer token
and resolves the recording's original storage device.
The hub runs the pass; the Mac only asks for it and reads its state.
It creates a pass or requeues a terminal `completed`/`failed` pass.
An already `queued`/`running` pass is not duplicated.
Reply: `{recording_id,requested:true}`. It uses the selected meeting language
or configured fallback and all the meeting's dictionaries as the pass runs,
keeps prior text until a complete new publication, and reuses voices already
separated from the same audio.

Transcribing again does not rewrite the note, nor ask for one: the note and its
edits stay as they are. Hubs up to 0.10.1 requested an already-requested note
again after the pass. Rewriting it is its own order, `POST …/note` («Rehacer
resumen»), which keeps the version edited by hand as `superseded_edits`.

`recording.changed` announces queue, start, each window transcribed and end.
The document carries `transcript.final_pass:{state,error,progress?}`
(`queued|running|completed|failed`); absence means no registered pass. A
running pass carries `progress:{done_ms,total_ms,remaining_ms?}`: `done_ms` of
`total_ms` of audio transcribed (the fraction for a progress bar), and, once a
window is done, `remaining_ms`, the time taken so far scaled to the audio
left. `total_ms` starts from the closing manifest (each track at most the
recording's length) and becomes each track's measured length when the pass
reads it. A queued pass carries no progress: its wait depends on other
passes. Hubs up to 0.10.1 send no `progress`. A `completed` pass that kept
spans of the live draft, because the new text lost them or looped over them,
carries `kept_draft:{spans,duration_ms}`: how many draft spans it kept and their
summed length. Its absence means the new text was used throughout, as from every
earlier hub, which never mixed the two; a Mac that does not know the field sees
a normal `completed`. `transcript.unmatched_speaker_names`
lists names whose voices no longer exist; they are not assigned to new voices.
The microphone track name is retained.

Before queueing, refusals are `400 recording_still_open`,
`409 meeting_audio_unreadable` (`groups,total` for invalid audio), and
`409 diarization_not_configured`. Unknown IDs remain
`404 recording_not_found`. Failures retain prior text and carry code, phase and
the cause's measured numbers: `final_pass_timeout` `{timeout_ms}` (it took
longer than the hub allows), `final_audio_invalid` (audio the hub cannot read),
and any other code for a pass that could not complete. Hubs up to 0.11.0 also
failed `final_pass_incomplete` when the new text lost parts of the previous
one; this hub keeps those parts from the draft instead (below).

## Final pass and recording voices

HTTP finalization stores the manifest and `recording_final_passes` job in one
transaction. The block draft remains readable while queued/running.
`transcript.final_pass:{state,error}` errors contain `code`, `phase` and cause
numbers (`provider_status`, `timeout_ms`, `exit_status`, sizes, etc.).
Without local separation configuration, admission marks the job failed with
`diarization_not_configured` rather than simulating voices.

The pass reads retained hub audio, converts to mono 16 kHz and constant 24 kbit/s
Opus. Windows are at most 45 seconds, cut at the midpoint of the longest silence
between 15 and 45 seconds after the previous cut (−48 dB and 0.3 seconds with
`ffmpeg silencedetect`). Without eligible silence, cut at 45 seconds.
All audio is retained; both word endpoints shift into track time.
Provider size limits remain checked. Requests use `verbose_json`,
`timestamp_granularities[]=word`, `vad_filter=true` without VAD parameter overrides.
The service applies its own faster-whisper defaults.
Responses supply `words:[{start,end,word|text}]` in seconds relative to each
window; `segments` may accompany them. No `initial_prompt` is used.
Voices are never merged automatically.

Both tracks publish atomically, encrypted, after the whole job finishes:
`recording_final_transcripts` holds words/times; `recording_voices` holds only
`{start_ms,end_ms,voice}` intervals. The separator returns no stored embeddings.
Voices are immutable. Language changes repeat text and reuse voices; stale-language
results cannot replace current results. Audio is never deleted.
`mic_local` retains the owner's name. Remote keys `voice_1`, `voice_2`, etc.,
are numbered by first appearance and displayed as “Persona 1”, “Persona 2”,
even for brief voices. Only the user merges them by renaming.
A remote word uses maximum overlap, otherwise the nearest voice within 250 ms;
more distant words are discarded. This does not filter the local microphone.

Before attribution/publication, each track is compared with its own draft, span
by span (`meeting_transcript_integrity.choose`), including groups with text
awaiting retranscription. Timing matches `meetings/turns.py` (`started_at`,
`_length_ms` and group manifest start). Only groups with at least six words can
be lost: if word-start times within the group interval ±1000 ms inclusive
contain fewer than one quarter of its draft words, that span is lost. A span
loops when the new words starting inside it repeat over both 66 words and 223
permille of them; a repetition that runs on into the next spans loops over them
too. Loop counting ignores punctuation and case. Groups without text do not
count: absence is not proof of loss. Sound is not used to infer missing speech;
the pass does not retry ASR.

A lost or looping span takes its draft words, spread evenly over the span
(drafts carry no word times); every other span, and any word outside all draft
spans, keeps the new words. A track whose every span that can be lost is lost
keeps its whole draft. Voices are separated for `remote_app` whatever was
kept, and attribution applies to the words that remain, by their times, so
kept draft words get their “Persona N” too. The pass completes and reports
`kept_draft` (above). Windowing failures use `windows_<track>` and preserve
ffmpeg causes/numbers. These checks guarantee neither WER nor semantic accuracy.

The note waits for the final job. On failure it waits for the draft to finish and
uses it, including terminally failed groups, preserving `final_pass_error` and
its numbers for assistant reads. An unnamed “Persona N” is never invented as a
task assignee. Existing notes retain text until explicitly regenerated.

Older recordings are not queued by migration or repeated finalization. Use
`POST /v1/recordings/{uuid}/final-pass` to request or retry a pass.

`PUT …/speakers` still accepts `{names:{key:name|null}}` for an entire voice.
Naming one voice after another records `same_as` and merges them in reads.
Optional `turn:{at_ms,speaker_key}` applies the single supplied name only to that
turn. The hub validates the pair against current turns inside the write
transaction and stores `{track,start_ms,end_ms,speaker_key}`, never list position.
A disappeared turn yields `409 turn_no_longer_exists` with `at_ms` and current
`turns` count. Null restores the interval's original voice.

`meetings/transcript` adds `final_pass:{state,error}`. After a final pass,
`segments` adds `end_ms` and `speaker_key` and each segment is one turn with
word-measured endpoints. Draft/legacy formats are unchanged.
`first_index`/`last_index` are 0 in these segments and do not identify a turn.
Corrections use the `{at_ms,speaker_key}` pair from the device's **turns** page.
App, notes and assistant tools apply names, merges and corrections through
`meetings/turns.py`.

The hub selects `assistant_name` from configuration (default `Deimos`) and sends
it on every authenticated `ready`. It is independent of the Hermes profile ID.
The Mac retains the last learned name for offline use; an older hub omitting
this optional field does not erase it. Before learning any name it uses Deimos.
Invalid names are refused during hub configuration loading, before any socket
can advertise them; see the [self-hosting guide](../docs/self-hosting.md).

## Agents

A hub can offer several agents, each an assistant with its own backend: a
Hermes profile, a model the hub runs against an OpenAI-compatible or Anthropic
API, or Claude through the official Agent SDK or Codex through app-server. The addition is
optional on both sides: a 0.9.0 Mac keeps working against a hub with agents,
and a Mac with agents keeps working against a 0.9.0 hub.

**`ready`** adds `agents`, the hub's agents in its order, and
`default_agent_id`. Each agent is `{id, name, kind, capabilities}`: `id` is
stable, `[a-z0-9-]`, 1 to 32 characters; `name` is what the app shows and what
the wake phrase hears («Oye Atlas»); `kind` is `hermes`, `openai`, `claude-code` or `codex`,
and a Mac must accept any other text there;
`capabilities` lists what the agent accepts today, out of `images`, `voice`
and `resume`. `assistant_name` stays, with the default agent's name, for Macs
that do not read `agents`.

```json
{"v":1,"id":null,"event":"ready","data":{
  "device_id":"device-1","hub_protocol":1,
  "assistant_name":"Atlas",
  "agents":[
    {"id":"atlas","name":"Atlas","kind":"hermes","capabilities":["images","voice","resume"]},
    {"id":"vega","name":"Vega","kind":"hermes","capabilities":["resume"]}],
  "default_agent_id":"atlas"}}
```

A hub that omits `agents` (0.9.0) has one agent: the Mac calls it by
`assistant_name` (or the last name it learned, or Deimos) under the id
`default`, and never sends it `agent_id`, because that hub refuses unknown
`chat.send` parameters. A hub that omits `default_agent_id` has its first agent
as default.

The Mac keeps the last list it was given, with `assistant_name`, in
`hub-agents.toml` beside `config.toml` (never in `config.toml`, which older
Orbit versions must still load) and uses it to start without the hub; a `ready` without `agents` replaces it with the one agent of
that hub. The Mac does not take a list that is empty, has an agent with a blank
`id` or `name`, repeats an `id`, or whose `default_agent_id` is not one of its
ids: it logs `hub_agents_refused` with the cause (`agents_empty`,
`agent_id_blank`, `agent_name_blank`, `agent_id_repeated`,
`default_agent_unknown`) and its positions and count, never a name, and keeps
the list it had. It does not repeat the hub's bounds on an id's syntax or a
name's length; the hub refuses those when it loads its configuration, and the
hub frame bounds the list's size.

**`chat.send`** accepts `agent_id`. Without it the turn is for the default
agent. A session belongs to one agent:

```json
{"v":1,"id":"00000000-0000-4000-8000-000000000901","method":"chat.send",
 "params":{"text":"¿Qué tengo mañana?","client_id":"00000000-0000-4000-8000-000000000903",
  "call_active":false,"agent_id":"vega"}}
```

- A `session_id` of another agent's session is refused with
  `error.code:"agent_mismatch"` and
  `refusal:{"code":"agent_mismatch","agent_id":"vega","session_agent_id":"atlas","retry":{"kind":"after_fix"}}`.
- An `agent_id` the hub does not have is refused with
  `error.code:"agent_not_found"` and
  `refusal:{"code":"agent_not_found","agent_id":"orion","agent_ids":"atlas,vega","retry":{"kind":"after_fix"}}`,
  the ids there are in the hub's order, joined by commas.

A refusal's numbers stay integers, strings or booleans, so the ids are joined
rather than listed: the Mac's reader of a refusal drops an array. Neither
refusal runs a turn. The Mac sends `agent_id` on every `chat.send` to
a hub that listed agents: the open conversation's agent, or the default one
for a conversation opened without one. It refuses locally, before anything
changes, a new or opened conversation with an agent the last list does not
have, naming the id asked for and the ids there are.

**Sessions** say their agent: `agent_id` on each row of `GET /v1/sessions`
and on the page of `GET /v1/sessions/{id}/messages`. Sessions from before
agents are the default agent's; a row without `agent_id` (a 0.9.0 hub) is too.

**On the Mac.** A conversation is bound to its agent when it begins (the
agent the user picked, or the default one) or when it is opened from the list
(the row's `agent_id`); it never changes agent. With two or more agents, the
app offers the choice when a conversation begins and says whose an open one
is; with one, it offers nothing, as before. Every text names the open
conversation's agent. The wake phrase hears every agent's name
([native-v1](native-v1.md)); the question goes to the agent named, in a
conversation of its own when the open one is another agent's.


## Conversation preferences and instructions

These routes use the paired device credential. They extend hub-v1 without
changing the requests or responses used by Mac 0.17.1.

- `GET /v1/settings/conversation-preferences` returns
  `{preferences:{language,tone,about_you},max_tone_bytes,max_about_you_bytes}`.
  Preferences belong to the hub. `language` is `auto`, `en` or `es`.
  Initially it is `auto` and both texts are empty. In automatic mode Orbit
  adds no language instruction.
- `PUT /v1/settings/conversation-preferences` accepts
  `{language,tone,about_you}` and returns the same shape as GET.
- `GET /v1/sessions/{session_id}/instructions` returns `{text,max_bytes}`.
  The request must come from the device that owns the conversation, as with
  sending a turn. A conversation without instructions returns an empty text.
- `PUT /v1/sessions/{session_id}/instructions` accepts `{text}` and returns
  the same shape as GET. An empty or whitespace-only text removes the saved
  instructions.
- For a Codex conversation before its first message, `GET /v1/sessions/new/instructions`
  returns the empty text and the instructions limit. The Mac chooses a UUIDv4
  and sends `{text,draft_agent_id}` to `PUT /v1/sessions/{session_id}/instructions`
  with that ID. A successful write creates a draft for its device and Codex
  agent. Repeating the PUT with the same ID before the thread starts updates
  the same draft. The first `chat.send` names that ID, starts the Codex thread,
  and makes the conversation eligible for the list. Clearing instructions
  with `{text:""}` discards an unstarted draft and its instructions. A draft PUT
  requires both a canonical UUIDv4 and non-empty instructions, with a specific
  `400 invalid_conversation_context` message for either failure. A draft PUT
  after startup returns `409 conversation_started`. A `chat.send` handover from
  an unstarted draft returns a `conversation_not_started` error.

An oversized field returns `413 conversation_context_too_large` with
`refusal.field`, `refusal.bytes` and `refusal.max_bytes`, measured in UTF-8.
The independent HTTP body limit protects parsing before field validation.
An invalid body returns `400 invalid_conversation_context`. The hub encrypts
both settings at rest and omits the texts from diagnostics and chat history.
An update applies on turn admission for Claude Code, OpenAI-compatible agents
and compatible `agents-v1` consumers. Codex reads the settings at `thread/start`
and retains that context on `thread/resume`. Existing admitted turns keep the
context they already received.

## Agent configuration

Settings › Agents reads and changes, for each agent of `ready`, its
**personality** (Markdown the agent is given as its instructions), its
**skills** (files in the [agentskills.io](https://agentskills.io) `SKILL.md`
format) and its **access groups** (which of Orbit's tools it may use). The
routes use the device bearer token, like [Meeting dictionaries](#meeting-dictionaries);
any paired Mac configures every agent of its hub. All of it is optional: a Mac
that never calls these routes leaves every agent as it was, and a hub without
them answers `404` with no `code`.

Where each kind keeps them:

- `openai` and Claude Code or Codex: the hub's database (personality and skill files
  encrypted). The agent is told its personality and the name and
  description of each enabled skill, and loads a skill's instructions with
  `orbit-mcp`'s `orbit_skill` (see [Access groups](#access-groups)) when it
  needs them. An `openai` agent receives instructions on every turn; Claude
  receives an appended system prompt through the official SDK on every turn;
  Codex receives `developerInstructions` when opening a thread.
- `hermes`: the profile's own `SOUL.md` and skills, through Hermes's panel
  (see Hermes refusals below). Nothing of them is stored in the hub.
- Access groups: the hub's, for every kind.

### Read

`GET /v1/agents/{agent_id}/config` →

```json
{"agent_id":"lyra","kind":"openai",
 "personality":{"text":"Eres Lyra. Hablas claro y breve.","editable":true,"max_bytes":16384},
 "access":{"groups":{"screen":true,"control":false,"calendar":true,"meetings":true,"files":true,
                     "notes":true},
           "editable":true},
 "skills":{"editable":true,"max_skills":128,"max_skill_bytes":65536,
           "items":[{"name":"resumen-semanal","description":"Resume la semana en cinco puntos.",
                     "enabled":true}]}}
```

`items` are ordered by name. An agent nobody configured has `text:""`, no
items and every group `true`. `editable` says whether this kind of agent lets
Orbit change the field; when it is `false`, the field also carries `cause`, a
Spanish sentence. Every kind lets Orbit change all three today, so it is
always `true`; a Mac must still honour `false`.

Claude Code and Codex configurations additionally return `working_folder`, an
absolute hub path, encrypted alongside personality and skills. It is absent for
other kinds and on older hubs; an absent field must not be replaced with a Mac
path. Its default is `<data_dir>-workspaces/<agent_id>`, outside account storage.

`GET /v1/agents/{agent_id}/skills/{name}` →
`{"name","description","enabled","content"}`, `content` being the whole
`SKILL.md`.

### Assistant model

When a hub supports changing an assistant's model, its configuration returns
`model_selection: true`. Older Macs can ignore it. The paired routes
`GET /v1/agents/{agent_id}/model` and `PUT /v1/agents/{agent_id}/model`
both return the following shape.

```json
{
  "default_model": "operator-model",
  "choice": {"provider_id": "cedar", "model": "cedar-tools"},
  "options": [
    {"provider_id": "cedar", "label": "Cedar", "models": [{"id": "cedar-tools"}]}
  ]
}
```

PUT takes `{"choice":{"provider_id":"cedar","model":"cedar-tools"}}`.
For Claude Code and Codex, `provider_id` and `default_model` are null,
and a model entry may include a display `label`. With `{"choice":null}`,
the API assistant uses its operator model and a vendor assistant uses its
runtime default. The hub retains an older global `assistants` override for
OpenAI-compatible agents until they have an explicit per-agent preference,
including a saved null. The AI settings response advertises this feature as
`agent_models: true`; legacy AI function requests keep their original shape.

API options include only models with Tools capability. The hub refuses a
choice outside the catalogue with `422 agent_model_not_offered`, carrying
the model and available count. It refuses to remove a model or its Tools
capability while assigned, with `409 agent_model_in_use` and an agent count.
Hermes and external agents own their model choices. Their model routes
refuse requests with `422 agent_model_managed_externally`.

If Codex could not list models, the read keeps the current choice, returns
an empty `options` list, and includes `catalogue_refusal` with `code`,
`status` and `numbers`. Returning to the runtime default remains possible.
Selecting a Codex model affects new threads; resume sends no model.

### Write

Each write answers `200` with the agent's whole configuration, exactly as
`GET …/config`. A refused write changes nothing.

- `PUT /v1/agents/{agent_id}/working-folder` `{"path":"/home/example/project"}`
  for Claude Code and Codex. The hub requires an absolute existing directory,
  resolves symlinks and `..`, and rejects protected data/key paths, other agents'
  workspaces, the owner's home and its ancestors, and the installed hub code/venv.
  A folder containing a protected path is refused too. Invalid paths return `400 invalid_working_folder`
  with a Spanish `cause` in `refusal`, which the Mac shows beside the field.
  The path ceiling is 4096 UTF-8 bytes; the body ceiling is 6 × that plus 1 KiB.
  Accepted changes apply to newly opened or resumed runners.
- `PUT /v1/agents/{agent_id}/personality` `{"text":"…"}`. An empty text
  clears it.
- `PUT /v1/agents/{agent_id}/access`
  `{"groups":{"screen":true,"control":false,"calendar":true,"meetings":true,"files":true,"notes":true,"generated_ui":true}}`:
  each group is a boolean. Omitting `notes` or `generated_ui` preserves its
  stored setting. Extra keys and omissions of other groups are refused.
- `PUT /v1/agents/{agent_id}/skills/{name}` `{"content":"---\nname: resumen-semanal\ndescription: Resume la semana en cinco puntos.\n---\n1. Lee la agenda…"}`
  creates the skill, enabled, or replaces its file keeping whether it is
  enabled. A `name` with an encoded slash (`mis%2Fskill`) is `422
  skill_invalid` with `rule:"name_characters"`, as any other character
  outside the standard's.
- `PUT /v1/agents/{agent_id}/skills/{name}/enabled` `{"enabled":false}`.
- `DELETE /v1/agents/{agent_id}/skills/{name}`. Deleting a skill that is not
  there is `skill_not_found`, so a Mac that lost the answer to a delete can
  read that refusal as already done.

Malformed JSON or a body outside these shapes is `400 invalid_agent_config`
with the field. A body over its ceiling is `413 too_large`
(`resource:"hub_request"`): 6 × the text's bound plus 1 KiB, room for a text
whose every character JSON-escapes to six bytes.

### Skills

A `SKILL.md` starts with a YAML frontmatter between `---` lines; Orbit checks
the standard's rules on its two required fields, and keeps any other key
(`license`, `allowed-tools`, `metadata`, an agent's own) as written:

| rule | what it refuses |
|---|---|
| `frontmatter_missing` | the file does not start with a `---` line |
| `frontmatter_unclosed` | no `---` line closes the frontmatter |
| `frontmatter_yaml` | the frontmatter is not YAML, or not a mapping |
| `name_missing` | no `name`, or not text |
| `name_too_long` | more than 64 characters (`characters`, `max_characters`) |
| `name_characters` | anything but `a-z`, `0-9` and `-` |
| `name_hyphen_edge` | a name that starts or ends with `-` |
| `name_consecutive_hyphens` | `--` in the name |
| `name_mismatch` | the frontmatter's `name` is not the route's `{name}` |
| `description_missing` | no `description`, or blank |
| `description_too_long` | more than 1024 characters (`characters`, `max_characters`) |

The route's `{name}` is held to the same name rules. Orbit admits only ASCII
letters, where the standard admits any lowercase letter: the name is a folder
in a Hermes profile and a segment of this URL.

### Bounds and refusals

- Personality: 16 KiB of UTF-8. It is sent to an `openai` agent's model on
  every turn (about 4,000 tokens, an eighth of a 32,000-token window) and
  read by a Claude Code or Codex agent at each session.
- One `SKILL.md`: 64 KiB. The standard asks for under 500 lines; Hermes's
  longest bundled skill measured 35,175 bytes.
- Skills per agent: 128. It bounds this read (under 1 MiB even at the
  standard's maxima) and the list an `openai` agent is told every turn.

Refusals carry `code`, a Spanish `message` without the personality's or
skill's text, and their numbers in `refusal`, all scalars (a Mac decodes no
array there):

| status | code | numbers |
|---|---|---|
| 404 | `agent_not_found` | `agent_id`, `agent_ids` (comma-joined, in the hub's order) |
| 403 | `skill_delete_unsupported` | `agent_id`, `kind` (`hermes`: its panel cannot delete a skill) |
| 422 | `skill_invalid` | `name`, `rule`, and for the length rules `characters`, `max_characters` |
| 404 | `skill_not_found` | `name` |
| 413 | `skill_too_large` | `name`, `bytes`, `max_bytes` |
| 409 | `too_many_skills` | `count`, `max` |
| 413 | `personality_too_large` | `bytes`, `max_bytes` |

```json
{"code":"skill_invalid","message":"La skill «resumen-semanal» no cumple el estándar SKILL.md: la cabecera dice name: otra, y la skill se llama resumen-semanal",
 "refusal":{"code":"skill_invalid","name":"resumen-semanal","rule":"name_mismatch","retry":{"kind":"after_fix"}},
 "op":"…"}
```

### A Hermes agent

The hub reaches the profile's `SOUL.md` and skills through Hermes's panel API
with the credential it already holds for Hermes (`X-Hermes-Session-Token`):
`GET`/`PUT /api/profiles/{name}/soul`, `GET /api/skills`,
`GET /api/skills/content`, `POST /api/skills` (create), `PUT /api/skills/content`
(replace) and `PUT /api/skills/toggle`. Those routes carry no version, so they
are checked against the installed Hermes at each release. The panel has no
route to delete a skill: `DELETE` on a `hermes` agent's skill is `403
skill_delete_unsupported` with `kind:"hermes"`. Orbit's own rules
and bounds apply before anything is sent to Hermes; creating a skill counts
the profile's skills against the 128.

| status | code | numbers |
|---|---|---|
| 502 | `assistant_admin_refused` | `route` (`"PUT /api/profiles/{name}/soul"`, as written above, never the profile or skill), `status` (Hermes's HTTP status) |
| 503 | `assistant_admin_unreachable` | `route` |
| 504 | `assistant_admin_timeout` | `route`, `timeout_ms` |
| 502 | `assistant_admin_invalid` | `route`: Hermes answered something the hub cannot read |
| 502 | `assistant_admin_too_large` | `route`, `bytes`, `max_bytes` (1 MiB per answer) |

### Access groups

| group | orbit-mcp tools | bridge |
|---|---|---|
| `screen` | `orbit_windows`, `orbit_screenshot`, `orbit_look`, `orbit_selected_text` | `screen_sources`, `screenshot`, `selected_text` |
| `control` | `orbit_control_tools`, `orbit_perform_action`, `orbit_action_result` | `control_tools`, `perform_action`, `/internal/v1/device/action-result` |
| `calendar` | `orbit_calendar` | `calendar_read` |
| `meetings` | `orbit_meetings`, `orbit_transcript`, `orbit_note` | `/internal/v1/meetings/*` |
| `files` | `orbit_files_list`, `orbit_files_search`, `orbit_files_read`, `orbit_files_write`, `orbit_files_make_folder`, `orbit_files_move`, `orbit_files_trash` | `files_list`, `files_search`, `files_read`, `files_write`, `files_make_folder`, `files_move`, `files_trash` |
| `notes` | `orbit_notes_search`, `orbit_note_read`, `orbit_notes_index` | `POST /internal/v1/vault/read` (see [Notes](#notes-vault)) |

`orbit_devices` and `orbit_skill` belong to none: the first names the Macs,
the second reads the agent's own skills. Every group is on by default. A group off is
a configuration of the agent's tools: nothing is asked at each use, nothing
expires, and macOS's permission stays the decision about the Mac.

It is enforced twice. `orbit-mcp` knows its agent from `ORBIT_MCP_AGENT`,
which the hub sets for `openai` and Claude Code or Codex agents and a Hermes profile's MCP
configuration sets for a `hermes` agent; without it, the default agent. It
asks `POST /internal/v1/agent/access`, signed with the device-bridge key over
`{"protocol":"orbit_device_bridge_v1","agent_id"?:"lyra"}`, which answers
`{"protocol":"orbit_device_bridge_result_v1","state":"answered","agent_id":"lyra","kind":"openai","groups":{…},"skills_in_hub":true}`
(no `agent_id`: the default agent, named in the answer). `orbit-mcp` then
lists no tool of a group that is off, and refuses one called anyway with
`agent_access_disabled`; it lists `orbit_skill` only when `skills_in_hub`
is true (`openai` and Claude Code or Codex agents; a `hermes` agent's skills are its
profile's). The generated UI tools require a known supported agent kind.
When the hub cannot say, other tools remain offered and the hub decides.
The translator reads the answer again after 10 s.

The hub checks each request: the device-bridge request, the action-result
read and the meeting reads take an optional `agent_id`, which `orbit-mcp`
sends when it has one (a request without it is the default agent's, as
before). A request of a group that is off is `403 agent_access_disabled` with
`agent_id` and `group`; an `agent_id` the hub does not have is `404
agent_not_found` with `agent_id` and `agent_ids`. Neither reaches the Mac.

#### Publishing an assistant surface

`POST /internal/v1/agent/emit-ui`, signed with the device-bridge key, accepts
`{protocol, agent_id?, scope, spec, fallback?}`. The `generated_ui` access
group gates this request. The hub issues a capability for the agent, device,
conversation and turn at admission. It expires after 600 seconds or when the
turn stops accepting UI.

For API agents and Claude Code, `scope` is
`{device_id, session_id, turn_id, capability}`. The API backend sends it as MCP
request metadata. Claude Code starts a fresh SDK client for each turn and
supplies it in that translator's MCP environment.

For Codex, `scope` is `{thread_id, turn_id, launch}` and the signature must
identify the specific Codex agent. The translator reads the app-server's
thread and turn from MCP request metadata. A secret from that translator's
launch environment authenticates the thread within the agent. The hub checks
the pair against the acknowledged Codex turn and its live Orbit capability.
The capability stays on the hub and the launch secret stays out of the model's
tool arguments, instructions and provider requests.

In the Hermes profile mode used by Orbit, MCP calls carry neither conversation
nor turn identity. Its translator omits the tool and refuses direct calls
with `ui_turn_binding_hermes`.

The advertised `emit_ui` schema describes the document and its generic
nodes. The read-only `ui_components` tool in the same access group accepts
one to four component names and returns their specialized schema fragments,
catalog guidance, an example for each requested component, and the surface
limits. It checks access with the hub before each lookup. Chart variants
reference shared property profiles to keep the complete chart contract
within the lookup's 32 KiB UTF-8 reply limit. An oversized lookup returns
`ui_components_bytes` with `bytes` and `max_bytes` so it can be split.

The hub validates the generated draft-2020-12 schema and counts canonical
UTF-8 bytes (16,384 including a supplied fallback), literal nodes (64), root
depth starting at one (12), and distinct surfaces per response (one). Blocks,
remote destinations, and dialog commands are outside the subset. The
private HTTP envelope has a separate 33,792-byte ceiling. A rejection
carries a specific code and the available path, component, count and limit.
A receipt is `{surface_id,revision}`. An identical retry in the live turn
receives the saved receipt without a second event or message; a distinct
second surface is refused. The admitted user message id is the persistence
and publication key.

Jailed Claude and Codex translators use separate per-agent device and meetings
keys. After verifying the signature the hub derives the agent id from the key;
an omitted id becomes that agent, and another claimed id is refused with
`403 agent_identity_mismatch`. This applies to every device/access/skill,
action-result, meetings and attachment route. The operator's original bridge
keys retain their existing default-agent and explicit-agent selection behavior
for Hermes and other operator-configured translators. Those keys must remain
inaccessible to jailed assistants.

## Storage

**`ready`** adds `storage`, what the hub's database uses and its limit:
`{"used_bytes":1810000000,"max_bytes":82000000000,"remaining_bytes":80190000000,
"limit":"disk","nearly_full":false}`. `limit` is `quota` when
`storage_quota_bytes` sets it and `disk` when the disk does; `nearly_full`
is the hub's own reading (from 80 % of the limit). When `nearly_full`
changes while a Mac is connected the hub sends `storage.status` with the same
object and `id:null`. A 0.10.1 hub sends neither; a 0.10.1 Mac ignores the
field and records the event as unrecognized. A Mac that cannot read `storage`
leaves it out and keeps the `ready`. The Mac says a nearly full hub once,
with the numbers and the fix, and again only after the hub has had room.

## Assistants from Orbit

Each agent has a **profile** the hub keeps over what its configuration says
(how Orbit shows and calls it, never the agent itself: renaming a Hermes agent
does not touch Hermes), and Claude Code and Codex agents can be **added,
signed in and out and removed** from Orbit. Everything here is additive: a Mac
that knows none of it keeps working, and a hub that sends no `addable_agents`
in `ready` has none of these routes (`404` with no `code`) and takes no
`handover_from`.

**`ready`** and **`agents.changed`** carry, for each agent, besides `id`,
`name`, `kind` and `capabilities`:

| field | |
|---|---|
| `service` | what answers: `hermes`, `openai`, `claude-code` or `codex`; a Mac accepts any other text |
| `description` | at most 90 characters, possibly empty |
| `color` | `c1` to `c4`; until someone chooses one, the four in turn by position |
| `removable` | added from Orbit, so Orbit can remove it |
| `account` | only for Claude Code or Codex agents: `signed_in`, `signed_out`, `expired` (it refused for want of a sign-in after having one) or `unknown` (the hub has not learned it yet) |
| `account_email`, `plan` | only when the official tool reports safe account metadata |
| `limit` | only while the plan is at its limit: `{"until_ms": integer\|null}`, null when the provider did not say when it resets; a Mac treats one whose time has passed as over |
| `backend` | only while the agent's last start failed (its connection or a new session): `{"state":"failed","code":"agent_start_failed","at_ms":1790000000000}`, `code` being the refusal that start ended with; gone once a start succeeds. Any kind of agent may have it; a Mac before it ignores it |
| `usage` | only when the provider reported it: `{"used_percent": 0-100, "window": "five_hour"\|"seven_day"\|…\|null, "resets_at_ms": integer\|null}`. Claude reports fractional utilization by window; Codex reports window percentages and reset times. Missing means unknown |

`default_agent_id` is the **primary**: the agent a turn without `agent_id`
goes to, and the one the wake phrase without a name, the floating panel and
«Preguntar» use. `assistant_name` is the primary's name. `addable_agents`
lists the services the hub has an official executable configured for, possibly none.

`agents.changed` (`id:null`) is sent to every connected device whenever the
list changes: a profile, an agent added or removed, a sign-in or sign-out, an
account the hub learned (expired, at its limit, its address), a usage report,
an agent's start failing or succeeding again (`backend`).
Its `data` is `{"agents":[…],"default_agent_id":…,"addable_agents":[…]}`,
exactly as `ready` gives them; a Mac before it ignores the event.

```json
{"v":1,"id":null,"event":"agents.changed","data":{
  "agents":[
    {"id":"atlas","name":"Atlas","kind":"hermes","capabilities":["images","voice","resume"],
     "service":"hermes","description":"Tu asistente de siempre","color":"c1","removable":false},
    {"id":"codex-1a2b3c4d","name":"Nova","kind":"codex","capabilities":["images","resume"],
     "service":"codex","description":"Programa conmigo","color":"c2","removable":true,
     "account":"signed_in","limit":{"until_ms":1790000000000}}],
  "default_agent_id":"atlas","addable_agents":["codex"]}}
```

### Routes

All use the device bearer token. Each write answers the whole list as
`agents.changed` carries it (`POST /v1/agents` adds the new `agent_id`).

- `GET /v1/agents` → the list.
- `PUT /v1/agents/{agent_id}/profile`
  `{"name":"Nova","description":"Programa conmigo","color":"c2","primary":false}`:
  all four. The name is trimmed, 1 to 24 characters without control
  characters, and must be distinct from the other names. For comparison, the
  hub applies NFKD, removes characters with a nonzero combining class, folds
  case and collapses runs of whitespace. The description is at most 90
  characters on one line. `primary:true` makes it the primary; the primary
  stops being it only when another one is made primary. A name set in
  `orbit.toml` longer than 24 stays until renamed here.
- `POST /v1/agents`
  `{"service":"codex","name":"Nova","description":"","color":"c2","access":{"screen":true,"control":false,"calendar":true,"meetings":true,"files":true}}`
  → `201` with `agent_id`. The Mac chooses only the service, the profile and
  the access groups: the command comes from the hub's shipped tools or optional
  `[assistant_tools]` override, and
  the id (`codex-` or `claude-` and eight hex digits) and its folder are the
  hub's. It starts signed out. A hub offers at most 32 agents, its
  configuration's and the added ones together, and refuses to start with
  more.
- `DELETE /v1/agents/{agent_id}`: only an agent added from Orbit. Its
  processes stop, its folder (with its account's credentials) is removed, and
  the hub forgets its profile, access, personality and skills. Its
  conversations stay, listed with its `agent_id`; a turn in one is
  `agent_not_found`.
- `POST /v1/agents/{agent_id}/sign-in` → a sign-in (below), started or the
  one already waiting. `GET /v1/agents/{agent_id}/sign-in` reads it, and
  `DELETE /v1/agents/{agent_id}/sign-in` cancels it: the vendor's tool
  is stopped and the agent's account stays as it was. The Mac reads it again
  until it is no longer `waiting`; `done` is also published as
  `account:"signed_in"`.
- `POST /v1/agents/{agent_id}/sign-in/code` `{"code":"<code>#<state>"}`:
  for Claude Code, the code its page shows after signing in, only URL-safe
  characters around one `#`.
- `POST /v1/agents/{agent_id}/sign-out`: the vendor's own sign-out, which
  revokes the account and deletes its credentials; the agent's processes
  stop. → the list, the agent `signed_out`.

A sign-in:

```json
{"agent_id":"codex-1a2b3c4d","state":"waiting","expires_at_ms":1790000900000,
 "expects_code":false,"url":"https://auth.openai.com/codex/device","code":"ABCD-1234"}
```

`state` is `waiting`, `done`, `cancelled` or `failed`; a Mac reads another as
unknown. While waiting: `url`, the address the Mac opens in the browser;
`code`, Codex's one-time code the user types there; `expects_code`, true for
Claude Code, whose page shows a code the user pastes back into Orbit; and
`expires_at_ms`, when the hub stops it (15 minutes, the life of Codex's code).
A failed one has `cause` and, when the tool ended with one, `exit_status`:

| cause | |
|---|---|
| `device_code_disabled` | the ChatGPT account does not allow sign-in with a device code (its security settings) |
| `plan_required` | the vendor explicitly requires an eligible subscription; see [versioned evidence](../docs/architecture/assistant-sign-in.md) |
| `expired` | the vendor's code expired before the user finished |
| `code_rejected` | the code pasted into Orbit was not accepted |
| `login_disabled` | the vendor's configuration forbids this way of signing in |
| `timed_out` | 15 minutes passed |
| `no_url` | the tool showed no address in 30 seconds |
| `no_credentials` | the tool said it finished but wrote no credentials |
| `exited` | the tool ended with an error the hub does not tell apart |
| `not_started` | the tool did not start (also refused at once as `sign_in_failed`) |

The hub runs the vendor's tool through the configured official executable, in the
agent's folder; the tool writes the account's credentials there. The hub
never reads, logs or returns them, and nothing of the tool's output reaches a
Mac or a log but the address, the code and the cause.

### Handing a conversation over

`chat.send` takes `handover_from`, a conversation of any of the person's Macs, beside
`agent_id` and without `session_id` or `meeting`: the turn opens a new
conversation with `agent_id` whose first message to the agent carries what
was said in the old one (its newest messages that fit in 32,768 characters,
about 8,000 tokens, a quarter of a 32,000-token window, oldest first; those
left out are counted in it), and then the question. An empty `text` carries over the old
conversation's unanswered question (the user's messages after its last
answer); a `text` that repeats it is carried once. The new conversation keeps
only the question as the user's message. Its message pages
(`GET /v1/sessions/{id}/messages`) carry
`"handed_over_from":{"session_id":"…","agent_id":"…"}`. The old one stays as
it was. The session list omits this origin to stay within its 32 KiB Mac read;
the Mac restores it when opening the conversation. Any paired Mac lists, reads
and carries on the person's conversations ([Conversations across
Macs](#conversations-across-macs)).
Nothing to carry is
`handover_no_question` (`messages`).

### Refusals

| status | code | numbers |
|---|---|---|
| 422 | `agent_profile_invalid` | `field` (`name`, `description`, `color`), `rule` (`empty`, `too_long`, `control_characters`, `unknown_color`), `characters`, `max_characters` |
| 409 | `agent_name_taken` | `field`, `agent_id` (the agent already called that) |
| 409 | `agent_primary_required` | `agent_id` |
| 403 | `agent_add_unsupported` | `service` (`hermes`, `openai`: added on the hub; Hermes uses a Hermes profile) |
| 409 | `agent_adapter_missing` | `service`, `path`, `cause`: the bundled/shipped or overridden executable is missing or cannot run; republish the hub (older hubs send only `service`) |
| 409 | `assistant_jail_unavailable` | `service`: the hub's system has no jail for official vendors (only Linux, with bubblewrap); older hubs never send it |
| 409 | `too_many_agents` | `count`, `max` |
| 403 | `agent_not_removable` | `agent_id`: from the hub's configuration |
| 500 | `agent_folder_not_removed` | `agent_id`, `errno`; the agent stays |
| 409 | `sign_in_unsupported` | `agent_id`, `kind` (not a Claude Code or Codex agent) |
| 404 | `sign_in_not_found` | `agent_id` |
| 409 | `sign_in_not_waiting_for_code` | `agent_id` |
| 422 | `sign_in_code_invalid` | `agent_id`, `characters` |
| 502 | `sign_in_failed` | `agent_id`, `cause` |
| 502 | `sign_out_failed` | `agent_id`, `exit_status` |
| 504 | `sign_out_timeout` | `agent_id`, `timeout_ms` |
| 400 | `invalid_agent_config` | `field`: a body outside these shapes, a `command` or an `id` included |

## Attachments

A user's message can carry files. The addition is optional on both
sides, as agents are: a 0.9.0 Mac sends no `attachments` and reads pages
without them; a Mac with attachments offers none to a hub whose `ready` has no
`attachments` (0.9.0), because that hub ignores unknown `chat.send` fields and
the turn would reach the agent without its files. The Mac refuses such a turn
locally (`attachment` refusal, cause `unsupported`) before anything leaves.

**`ready`** adds `attachments`, the hub's ceilings:
`{"max_file_bytes":20971520,"max_message_files":10,"max_message_bytes":33554432,
"max_session_bytes":268435456}`. Each is registered in `contracts/constants.json`
with what it protects (`server/orbit_hub/attachments.py`).

**Upload.** The Mac reads a file by its path (or takes the bytes of a pasted
image or text) and uploads it before the turn, over HTTP like audio, because a
frame is at most 128 KiB:

`POST /v1/attachments`, device bearer token, body the file's bytes,
`X-Orbit-Attachment-Name` (the name, percent-encoded UTF-8, 1–255 characters,
no control characters and no `/`) and `X-Orbit-SHA256` (lowercase SHA-256 of
the body). It answers `{"attachment":{"id","name","kind","mime","bytes",
"pages"?}}`. `kind` is what the hub found in the content, never the name:
`image` (PNG, JPEG, GIF or WebP), `pdf` (opened and its text extracted with
pypdfium2; `pages` is its page count) or `text` (UTF-8 without NUL, `mime`
`text/plain`). The file is stored encrypted, unbound, and deleted when no turn
names it within an hour: the hub sweeps every device's every minute.

`POST /v1/attachments/capture` with `{capture_id,request_id,name}` keeps as an
attachment a window capture the Mac uploaded (`PUT /v1/captures/{capture_id}`
bound to `request_id`) for «Adjuntar ventana»: the PNG crosses the network
once and is taken once (`404 capture_missing` `{capture_id}` afterwards). The
window's text, when it has some, follows as an ordinary `POST /v1/attachments`
of a `.txt` with the capture's name. A HEIC photo is turned into JPEG on the
Mac before its upload, so this hub refuses one only from another client.

`GET /v1/attachments/{id}` returns the bytes with their `Content-Type` and the
name in `X-Orbit-Attachment-Name`, for the device that uploaded them.

**`chat.send`** adds `attachments`, the ids in the order the user attached
them (at most 64 in the frame); with them `text` may be empty. The hub binds
them to the message, and so to its session, in the message's own transaction.

**Refusals**, each with its numbers and the file's name where there is one:

- `413 attachments_too_large` `{ceiling:"file",name,bytes,max_bytes}` at upload,
  before the body is read when `Content-Length` says it;
  `{ceiling:"message",files,bytes,max_bytes}` and
  `{ceiling:"session",bytes,session_bytes,max_bytes}` at `chat.send`;
- `attachments_too_many` `{files,max_files}` at `chat.send`;
- `415 attachment_type_unsupported` `{name,mime}` (what the content looks like:
  `application/zip`, `image/heic`, `application/octet-stream`…) at upload;
- `422 attachment_unreadable` `{name,cause}` (`pdf_locked`, `pdf_damaged`) at
  upload, or `{cause:"render_failed"}` at `chat.send`;
- `404 attachment_not_found` `{attachment_id}`: at `chat.send`, another
  device's upload, expired, or already sent with another message; for
  `orbit_attachment`, one that is not in a conversation of the asking agent
  (a sent file is the conversation's, read in a turn of any of its Macs);
- `attachment_refused` `{name,upstream_code}`: the agent refused an image
  (Hermes `image.attach_bytes` 4016, 4017, 4018); the prompt is not sent.
  From an `openai` agent it is the turn's `error` event, `{name,provider_status}`:
  the provider answered the turn's first request, which carried its images,
  with HTTP 400, 413, 415 or 422 for a cause other than the context; `name`
  lists the turn's images, because the provider does not say which one.

On the Mac these are one typed refusal, `attachment` with `cause.kind`
`too_large`, `too_many`, `type_unsupported`, `unreadable`, `refused`,
`not_found` or `unsupported`; a turn refused for its files keeps the sizes and
counts in its notice (`bytes`, `max_bytes`, `stored`, `count`, `max`).

**What reaches the agent.** The turn's text names every file with its kind,
size and id. An image goes as an image to an agent that takes them (Hermes:
`image.attach_bytes` with a data URL before `prompt.submit`; Official vendors: an image
content block when the agent declares `promptCapabilities.image`; `openai`:
an image part after the text when the agent has `images = true`; otherwise
the text names it and says the agent cannot see it, since `orbit_attachment`
hands such an agent a note in its place). A PDF goes as its text,
page by page, up to 48,000 characters per turn, and its pages with fewer than
32 characters of text (a scan, a figure) as PNG images, at most 8 per turn,
1,568 px on the long side. A text file is read with `orbit_attachment`.

**`orbit_attachment`** (orbit-mcp) reads one by id through
`POST /internal/v1/attachments/read`, signed with the meetings key
(`orbit_meetings_bridge_v1`), `{device_id,attachment_id,after_index?,agent_id?}`:
an image whole (`data_base64`), the text of a PDF or a text file in pages of
48,000 characters with `after_index`, `next_after_index` and `total_chars`.
`agent_id` is the agent orbit-mcp serves (`ORBIT_MCP_AGENT`; omitted means the
key's bound agent, or the default with an operator key): only a file sent in a conversation of that agent is read,
anything else is `404 attachment_not_found`, and an unknown agent is `404
agent_not_found`.

`orbit_skill(name)` asks `POST /internal/v1/agent/skill`, signed the same way
over `{"protocol":"orbit_device_bridge_v1","agent_id"?:"lyra","name":"resumen-semanal"}`
(`name` 1–64 characters), which answers
`{"protocol":"orbit_device_bridge_result_v1","state":"answered","agent_id":"lyra","name":"resumen-semanal","instructions":"…"}`
with the `SKILL.md` body after its frontmatter. Nothing reaches a Mac.

| status | code | numbers |
|---|---|---|
| 404 | `skill_not_enabled` | `agent_id`, `name`, `enabled` (the agent's enabled skills, comma-joined in name order; empty when none) |
| 409 | `skills_not_in_hub` | `agent_id`, `kind` (`hermes`: its skills are its profile's) |
| 404 | `agent_not_found` | `agent_id`, `agent_ids` |


## Hub AI settings

Every route below requires a paired, active device. Choices are hub-wide,
independent by function and override operator defaults without editing TOML.

- `GET /v1/settings/ai` returns `providers` and `functions`. Public providers
  have `id`, `name`, `kind` (`hub`, `local`, `openrouter`, `api`, `anthropic`), nullable `base_url`,
  `key_configured`, and `models` (`id`, `capabilities`). Capabilities are
  `text`, `tools`, `transcription`, `word_timestamps`, `speech`.
- `PUT /v1/settings/ai/providers/{id}` accepts `name`, `kind`, `base_url`, an
  optional write-only `api_key` and optional corrected `models`. The hub
  validates discovery and capabilities before saving. Corrections refer only
  to discovered models and cannot invalidate an existing function choice.
  Omitting the key preserves it only for the same URL. `hub` and `operator`
  are reserved; OpenRouter uses the `openrouter` ID and fixed API URL.
- Anthropic uses the `anthropic` ID and the fixed base URL
  `https://api.anthropic.com/v1`. The first save requires an API key. Later
  saves may keep the stored key. The hub reads the authenticated catalogue
  with `anthropic-version: 2023-06-01` and follows `last_id` as `after_id`,
  requesting up to 1000 models per page. The 2048 cloud-model ceiling counts
  all pages before filtering explicitly retired models. A model advertises
  `text` when `capabilities.structured_outputs.supported` is true. Anthropic
  accepts no manual capability overrides (`ai_anthropic_models_managed`)
  and serves `meeting_notes` and `vault` (`ai_anthropic_function_unsupported`
  for other function choices). Discovery sends no inference requests.
- `PUT /v1/settings/ai/functions/{function}` accepts `provider_id` and `model`.
  Function IDs are `meeting_transcription`, `listening`, `speech`,
  `meeting_notes`, `vault`, `assistants`; required capabilities are respectively
  `word_timestamps`, `transcription`, `speech`, `text`, `text`, `tools`.
  `provider_id: operator` restores the configured default. Diarization is
  pyannote and has no selectable function.

Both writes return the public settings document. Public function rows contain
`id`, `provider_id`, `model`, `capability`, a `privacy` fallback line and
`privacy_copies` naming where audio or text goes. Anthropic notes and vault
distillation send text to Anthropic over its compatible
`/v1/chat/completions` endpoint. Unsupported numeric, string and array
constraints go into field descriptions in the outbound JSON schema. The
Anthropic wire schema carries array and object property values as JSON
text in a closed wrapper. The hub decodes them and validates the resulting
notes and proposals against its existing models. A non-loopback endpoint
is off-hub even on the LAN.
No provider key is returned or echoed in an app answer. Subscription accounts
are read from the existing assistant status and cannot be function providers.

Provider validation has a 20-second total deadline, 32 local or 2048 cloud
models, and 2 MiB per catalog/probe response. Provider settings requests admit
at most 1 MiB; the encrypted registry admits 512 KiB and 64 providers. Shared
label/URL/key limits are in `constants.json`. Concurrent settings writes
refuse with `429 ai_settings_busy`; no save is retried automatically.
Credential, transport, catalog, capability, count and size refusals use typed
`ai_*` causes and scalar status/count/byte/deadline facts, never upstream text.
See [AI settings](../docs/architecture/ai-settings.md) for defaults, consumers
and the migration from the earlier transcription preference.

## Hub transcription preference

This compatibility route controls meeting transcription and listening together.
Authenticated paired devices share its preference. `GET /v1/settings/transcription`
returns `model` (`whisper` by default, or `mai`) and `key_configured` (boolean).
`PUT /v1/settings/transcription` accepts those model values and an optional write-only `api_key` (1–4096
characters, request body at most 25 KiB). Omission preserves the current key.
The hub validates a replacement key or MAI selection with synthetic audio before
saving the encrypted credential; no key is returned. Refusals retain the typed
cause and `provider_status` or timeout numbers, without upstream response text.

`POST /v1/recordings/{id}/final-pass` optionally accepts `{ "model": "whisper" }`
or `{ "model": "mai" }` (at most 256 bytes). An empty body remains compatible
with earlier Macs. The chosen model applies to this pass only and does not
regenerate the note. `transcript.final_pass.model`, when present, reports the
model pinned to that job. All windows and retries keep their original model.
See [transcription models](../docs/architecture/transcription-models.md) for
provider shapes, privacy policy and the complete audio-path inventory.

## Notes (vault)

Notes («Notas») reads a Markdown vault the person connects to the hub: a
folder on the hub or a Fast Note Sync server. The Mac reads it through the
device routes below, with the device bearer token; an assistant, through the
signed `POST /internal/v1/vault/read`. Reading writes nothing in the vault;
reviewed writes are [Meeting distillation](#meeting-distillation). How notes,
links, tasks and the vault's `SCHEMA.md` are read is in
[vault](../docs/architecture/vault.md).

Each bound protects its own resource: a request body of 16 KiB
(`MAX_REQUEST_BYTES`); an answer of 4 MiB, JSON escaping included
(`MAX_RESPONSE_BYTES`); a note of 256 KiB of UTF-8 (`MAX_NOTE_BYTES`); 100
entries per page (`MAX_PAGE_SIZE`); 10,000 entries per walk of the vault,
which also bounds how far pages go (`MAX_SCAN_ENTRIES`); 16 MiB of notes read
by one read of the whole vault (`MAX_SCAN_BYTES`); 64 folder levels
(`MAX_FOLDER_DEPTH`); two reads at once on the hub (`MAX_READS`); and, for
Fast Note Sync, 7 s per read (`CONNECTOR_SECONDS`) and 1,703,936 bytes per
answer it gives (`MAX_UPSTREAM_BYTES`: a note escaped sixfold plus 128 KiB).
A read refreshes the connector's catalogue before it uses the hub's
encrypted working copy, so a failing connector is refused, never answered
from a stale copy.

### `GET /v1/vault/config`

The saved connection, without its token, or `{"configured":false}`.

| in | field | type | |
|---|---|---|---|
| reply | [The Notes configuration](#the-notes-configuration) | | |

It has no refusals of its own.

### `PUT /v1/vault/config`

Saves a connection once a real listing opened it: the folder is walked, or
Fast Note Sync is asked for one page. A connection that does not open is
refused and the saved one stays. A `fast_note_sync` body without `token`
keeps the saved token only for the same kind, URL and vault. Another vault
(kind, path, URL or vault changed) empties the hub's working copy; the
proposals of the old one stay, and refuse while it is not connected.

| in | field | type | |
|---|---|---|---|
| body | `kind` | `folder` \| `fast_note_sync` | required; every other field has a default (empty, `null` or `markdown`) |
| body | `path` | string | the folder: an absolute path on the hub, at most 4096 characters |
| body | `url` | string | Fast Note Sync's HTTP or HTTPS address, without credentials, query or fragment; at most 2048 characters |
| body | `vault` | string | Fast Note Sync's vault, at most 256 characters |
| body | `token` | string \| null | Fast Note Sync's token, printable ASCII without spaces, at most 8192 characters; never returned |
| body | `link_style` | `markdown` \| `wikilink` | how written links look; `markdown` when absent |
| body | `maintenance_model` | string | at most 256 characters, kept; the model that writes is the vault AI function's |
| reply | [The Notes configuration](#the-notes-configuration) | | as saved |

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `invalid_payload` | | an empty body |
| 413 | `too_large` | `resource`, `bytes`, `max_bytes` | a body over 16 KiB (`resource:"hub_request"`) |
| 400 | `vault_invalid_request` | `max_page_size`, `max_page` | a body that is not JSON, or a field missing, unknown, of another type or over its bound; `message_fields` names the `field` and the `rule`. The numbers are the read's page bounds, whatever the field |
| 400 | `vault_folder_absolute` | | a folder path that is not absolute |
| 400 | `vault_connection_fields` | | a Fast Note Sync URL, vault or token the hub cannot use |
| — | [Connector refusals](#connector-refusals) | | the listing that checks the connection |

### `DELETE /v1/vault/config`

Forgets the connection and empties the working copy; the vault itself is not
touched. Repeating it is harmless.

| in | field | type | |
|---|---|---|---|
| reply | `configured` | boolean | always `false` |

It has no refusals of its own.

### `POST /v1/vault/read`

One read operation. `list` lists a folder (`path`, empty for the root),
folders first; `search` finds notes under `path` whose path, or text when
`content`, has `query`, ignoring case (with Fast Note Sync, `path` is not
applied: the search is its own); `read` gives one note with its index
facts and the vault log's entries about it; `backlinks` and `outlinks` list
the notes that link to `path` or that it links to; `index` gives the vault's
`index.md`, or one the hub makes up from the catalogue (`synthesized:true`,
paged) when the vault has none; `catalog` gives a page of note summaries with
the vault's counts; `tasks` gives a page of the vault's tasks filtered by
`state`, `query` and `path`.

| in | field | type | |
|---|---|---|---|
| body | [A Notes read](#a-notes-read) | | |
| reply | [A Notes page](#a-notes-page) | | `list`, `search`, `backlinks`, `outlinks` |
| reply | [A Notes document](#a-notes-document) | | `read`, `index` |
| reply | [The Notes catalog](#the-notes-catalog) | | `catalog` |
| reply | [A Notes task page](#a-notes-task-page) | | `tasks` |

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `invalid_payload` | | an empty body |
| 413 | `too_large` | `resource`, `bytes`, `max_bytes` | a body over 16 KiB (`resource:"hub_request"`) |
| — | [Notes read refusals](#notes-read-refusals) | | |

### `POST /internal/v1/vault/read`

The same read for an assistant (`orbit_notes_search`, `orbit_note_read`,
`orbit_notes_index`), with the same answers. It is signed as the meeting
reads are: `orbit_meetings_bridge_v1`, the meetings key or an agent's own
meetings key, `X-Orbit-Meetings-` headers, over the exact body, sent as
`Content-Type: application/json` and without a query. The agent is the one
the key is bound to, else `agent_id`, else the default agent, and its `notes`
access group must be on. `GET`, `PUT` and `DELETE` on this path are answered
`401 unauthorized`.

| in | field | type | |
|---|---|---|---|
| body | [A Notes read](#a-notes-read) | | |
| reply | [A Notes page](#a-notes-page) | | `list`, `search`, `backlinks`, `outlinks` |
| reply | [A Notes document](#a-notes-document) | | `read`, `index` |
| reply | [The Notes catalog](#the-notes-catalog) | | `catalog` |
| reply | [A Notes task page](#a-notes-task-page) | | `tasks` |

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `invalid_request` | `received_bytes`, `max_bytes` | a body over 16 KiB (with the numbers); an empty body, a query string, another `Content-Type`, or a body that is not JSON when the key is an agent's (without them) |
| 503 | `unavailable` | | the hub has no meetings key it can read |
| 503 | `consumer_clock` | | the hub's own clock went back too far or too often; the route stays closed until the hub restarts |
| 401 | `consumer_clock` | | `issued-at-ms` more than 30 s from the hub's clock |
| 401 | `consumer_replay` | | a nonce already used |
| 429 | `consumer_busy` | `operation`, `retry_after_ms` | 4096 nonces are still held; `retry_after_ms` is null |
| 403 | `agent_identity_mismatch` | | an agent's own key with another `agent_id` |
| 404 | `agent_not_found` | `agent_id`, `agent_ids` | an `agent_id` the hub does not have; `agent_ids` comma-joined |
| 403 | `agent_access_disabled` | `agent_id`, `group` | the agent's `notes` group is off |
| — | [Notes read refusals](#notes-read-refusals) | | |

### The Notes configuration

`{"configured":false}` alone when no vault is connected.

| in | field | type | |
|---|---|---|---|
| field | `configured` | boolean | a vault is connected |
| field | `kind` | string | `folder` or `fast_note_sync` |
| field | `path` | string | the folder, or empty |
| field | `url` | string | Fast Note Sync's address, or empty |
| field | `vault` | string | Fast Note Sync's vault, or empty |
| field | `has_token` | boolean | a token is saved; the token itself is never returned |
| field | `link_style` | string | `markdown` or `wikilink` |
| field | `maintenance_model` | string | the model distillation uses when one is configured, else the saved value |
| field | `maintenance_enabled` | boolean | a model for distillation is configured |

### A Notes read

Strict: an unknown field or a value of another type is refused.

| in | field | type | |
|---|---|---|---|
| field | `operation` | string | required: `list`, `search`, `read`, `backlinks`, `outlinks`, `index`, `catalog` or `tasks`; every other field has its default |
| field | `path` | string | vault-relative, at most 4096 characters: the note of `read`, `backlinks` and `outlinks`; the folder of `list` and `search` and the note filter of `tasks` (empty: all) |
| field | `query` | string | at most 256 characters: the words of `search`; the filter of `tasks` on owner and text |
| field | `content` | boolean | `search` also looks in the notes' text; `true` when absent |
| field | `page` | integer | from 1 (absent: 1), with `(page − 1) × page_size` below 10,000 |
| field | `page_size` | integer | 1 to 100; 50 when absent |
| field | `agent_id` | string \| null | `[a-z0-9-]`, 1 to 32 characters: the agent of a signed read; the device read ignores it |
| field | `state` | string | the filter of `tasks`: `all` (absent), `open`, `done`, `overdue`, `mine` |
| field | `owner` | string | at most 256 characters: who `mine` is |
| field | `today` | string | `YYYY-MM-DD` or empty: what `overdue` compares with |

A path is never absolute, never has `\`, `:`, a control character or a
hidden or system component (`.name`, `__MACOSX`, `Thumbs.db`,
`desktop.ini`), and a note's path ends in `.md`.

### A Notes page

Nested shapes in these sections are written whole; `?` marks a field that
does not always come.

| in | field | type | |
|---|---|---|---|
| field | `entries` | [{path,kind,title?,type?,snippet?}] | `kind` `note` or `folder`; only a `backlinks` entry has `title`, `type` and `snippet` (its first line with the link, at most 240 characters) |
| field | `next_page` | integer \| null | the next `page`, or null on the last |

### A Notes document

One note, with what the hub reads in it. A task, wherever it appears, is
`{file,line,block_id,text,who,who_path,done,project,source_id,source,tags,due,scheduled,start,done_at,priority,recurrence,id,depends_on}`:
`line` counts from the file's first line, `done` is a boolean, `tags` and
`depends_on` are lists of strings, and the other fields are strings, empty
when the task does not say (`due`, `scheduled`, `start` and `done_at` are
`YYYY-MM-DD`; `who` and `who_path` name the person note it links to). A log
entry is `{date,time,action,title,path,by,detail,text}`, all strings: `text`
holds a free-prose entry, the other fields a structured one.

| in | field | type | |
|---|---|---|---|
| field | `path` | string | |
| field | `type` | string | the note's type, as the vault's `SCHEMA.md` names it |
| field | `role` | string | what the type is for: `person`, `project`, `meeting`, `topic`, `source`, `journal` or `note` |
| field | `properties` | object | the frontmatter's OKF fields and the schema's mapped fields that the note has, by their Orbit names, with `status` always (`stable` when absent), and `verified` when the note has it (a single mapping comes as a one-item list) |
| field | `frontmatter` | object | the original frontmatter, whole, as written |
| field | `body` | string | the Markdown after the frontmatter |
| field | `raw` | string | the whole file |
| field | `outlinks` | [{target,path}] | its links that lead to a note of the vault |
| field | `citations` | [{id,number,resource,title}] | its source citations, numbered from 1 |
| field | `tasks` | [{file,line,block_id,text,who,who_path,done,project,source_id,source,tags,due,scheduled,start,done_at,priority,recurrence,id,depends_on}] | its tasks |
| field | `dependencies` | [{prerequisite,dependent,relation}] | task dependencies, across the vault: `relation` is `requires` or `after` |
| field | `dependency_tasks` | [{file,line,block_id,text,who,who_path,done,project,source_id,source,tags,due,scheduled,start,done_at,priority,recurrence,id,depends_on}] | the tasks those dependencies name |
| field | `queries` | [{kind,lines,warnings,diagnostics:[{code,field,numbers}],tasks:[{file,line,block_id,text,who,who_path,done,project,source_id,source,tags,due,scheduled,start,done_at,priority,recurrence,id,depends_on}],total}] | its `tasks` query blocks: `kind` is `tasks`, at most 100 tasks each, `total` all that match |
| field | `conformance` | {conformant,issues:[{field,code,message}]} | advisory, never a refusal |
| field | `schema_warnings` | [string] | why the vault's `SCHEMA.md` is read with defaults |
| field | `schema_diagnostics` | [{code,field,numbers,value?}] | the same, as codes and numbers |
| field | `synthesized` | boolean | `true` for an `index` the hub made up |
| field | `history` | [{date,time,action,title,path,by,detail,text}] | `read` only: a page of the log's entries about this note |
| field | `history_next_page` | integer \| null | `read` only |
| field | `next_page` | integer \| null | a made-up `index` only: its next page |

### The Notes catalog

| in | field | type | |
|---|---|---|---|
| field | `notes` | [{path,kind,title,type,role,description,state,start,links,backlink_count,task_count,modified_at}] | a page of summaries: `kind` is `note`, `links` the paths it links to, the counts integers, the rest strings |
| field | `next_page` | integer \| null | |
| field | `notes_count` | integer | catalogue notes that are not sources, in the whole vault |
| field | `sources_count` | integer | sources |
| field | `open_tasks` | integer | tasks not done |
| field | `type_counts` | object | one count per type: its keys are the types of the catalogue's notes (`person`, `project`…, as the vault names them), its values integers |
| field | `okf_version` | string | the root `index.md`'s `okf_version`, or empty |
| field | `schema` | {path,body,owner,folders,types,fields:{stage,start},warnings,diagnostics:[{code,field,numbers,value?}]} | the vault's schema as the hub reads it: `owner` a string or null; `types` maps each type to `{role,folder?}` and `folders` each type that has one to its folder; `fields` names the vault's field for `stage` and `start` |
| field | `recent` | [{date,time,action,title,path,by,detail,text}] | the log's four latest entries |

### A Notes task page

| in | field | type | |
|---|---|---|---|
| field | `tasks` | [{file,line,block_id,text,who,who_path,done,project,source_id,source,tags,due,scheduled,start,done_at,priority,recurrence,id,depends_on}] | a page of the tasks that pass the filters |
| field | `total` | integer | how many pass them |
| field | `counts` | {all,open,done,overdue,mine} | integers: how many of the tasks filtered by `query` and `path` each `state` would give |
| field | `next_page` | integer \| null | |

### Notes read refusals

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `vault_invalid_request` | `max_page_size`, `max_page` | a body that is not JSON, or a field missing, unknown, of another type or outside its bound; `message_fields` names the `field` and the `rule` |
| 429 | `vault_busy` | `operation`, `retry_after_ms` | the hub is already doing two reads (`MAX_READS`); `retry_after_ms` is null |
| 409 | `vault_not_connected` | | no vault is connected |
| 404 | `vault_note_missing` | `upstream_code` | the note does not exist (`upstream_code` when Fast Note Sync said so: 428 or 430) |
| 400 | `vault_not_markdown` | | a note path that does not end in `.md` |
| 400 | `vault_scan_bytes` | `bytes`, `max_bytes` | a read of the whole vault over 16 MiB of notes: `search` with `content`, `backlinks`, `read`, `catalog`, `tasks` or an `index` the hub makes up (with Fast Note Sync, `search`, `backlinks` and `outlinks` are its own and read no notes) |
| 400 | `vault_frontmatter_invalid` | `line` | a note whose YAML frontmatter cannot be read: the one asked for (`outlinks`, an existing `index.md`), or any note of the vault for `backlinks`, `read`, `catalog`, `tasks` and an `index` the hub makes up; `line` when known, and `message_code` names the rule |
| 413 | `vault_response_too_large` | `bytes`, `max_bytes` | the answer is over 4 MiB |
| — | [Note text refusals](#note-text-refusals) | | |
| — | [Connector refusals](#connector-refusals) | | |

### Note text refusals

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `vault_encoding` | | a note that is not UTF-8 |
| 413 | `vault_note_too_large` | `bytes`, `max_bytes` | a note over 256 KiB |

### Connector refusals

What opening or reading the vault can be refused for, whichever route asked.
All but the last are 400 whatever their cause, Fast Note Sync's or the
network's included: the code names the cause, the status does not.

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `vault_path_refused` | | a path outside the vault or of the kind above, a folder path with a control character, or a folder or note reached only through a symbolic link or not a regular file; `message_code` names which, except for a request's path |
| 400 | `vault_folder_missing` | | the folder does not exist on the hub |
| 400 | `vault_folder_permission` | | the hub may not read it |
| 400 | `vault_folder_changed` | | a folder changed or could not be opened during the walk |
| 400 | `vault_scan_limit` | `entries`, `max_entries` | over 10,000 entries in the folder or in Fast Note Sync's catalogue, or links of one note |
| 400 | `vault_depth_limit` | `max_depth` | over 64 folder levels |
| 400 | `vault_sync_timeout` | `timeout_seconds` | Fast Note Sync did not finish in time: 7 s for a read, 120 s within a distillation |
| 400 | `vault_sync_connection` | | Fast Note Sync could not be reached |
| 400 | `vault_sync_http` | `upstream_status` | an HTTP status other than 200, 401 or 403 |
| 400 | `vault_sync_shape` | | an answer the hub cannot read |
| 400 | `vault_sync_missing` | `upstream_code` | Fast Note Sync does not have that vault (its code 414) |
| 400 | `vault_sync_refused` | `upstream_code` | any other refusal of Fast Note Sync; `upstream_code` when it gave a number |
| 400 | `vault_token_refused` | `upstream_status`, `upstream_code` | the token was refused: HTTP 401 or 403, or its code 507 |
| 400 | `vault_token_expired` | `upstream_code` | the token expired (its code 508) |
| 413 | `vault_response_too_large` | `bytes`, `max_bytes` | one answer of Fast Note Sync over 1,703,936 bytes |

## Meeting distillation

Once a meeting's note is ready, the hub prepares a proposal from its public
transcript: changes to the notes of the vault, each with the quotes it rests
on, for the person to review, edit and apply, discard or undo. It never reads
the private notes, the note's sections or their edits. Without a connected
vault or a model for the vault AI function, no proposal is made. How
proposals are validated and written is in
[distillation](../docs/architecture/distillation.md).

All routes use the device bearer token; every paired Mac reviews every
meeting's proposals. A proposal belongs to the vault connection it was
prepared for: with another connected it is refused. Its `status` is
`queued`, `preparing`, `proposed`, `failed`, `stale`, `applying`, `applied`,
`discarded`, `undoing`, `undone` or `recovery_required`. The hub's worker
prepares queued proposals and announces `recording.changed` for the meeting
when one is done; the Mac reads it again. A proposal is stored encrypted and
is at most 8 MiB (`MAX_PROPOSAL_BYTES`), the ceiling of a review's body too;
it touches at most 24 notes (`MAX_CHANGES`); a job's vault reads and writes
have 120 s (`CONNECTOR_JOB_SECONDS`). Repeating `apply`, `discard` or `undo`
after it succeeded answers the proposal again.

### `GET /v1/vault/distillations`

The proposals of the connected vault, newest first.

| in | field | type | |
|---|---|---|---|
| query | `meeting_id` | string | only this meeting's |
| query | `page` | integer | from 1 (absent: 1) |
| query | `page_size` | integer | 1 to 100; 50 when absent |
| reply | `entries` | [proposal] | each as `GET /v1/vault/distillations/{proposal_id}` gives it |
| reply | `next_page` | integer \| null | |

| status | code | numbers | cause |
|---|---|---|---|
| 422 | `invalid_request` | | `page` or `page_size` that is not an integer |
| 400 | `vault_invalid_request` | `max_entries`, `max_page_size` | a page outside the first 10,000 entries or a page size outside 1 to 100 |
| 409 | `vault_not_connected` | | no vault is connected |
| 413 | `vault_response_too_large` | `bytes`, `max_bytes` | the answer is over 4 MiB |

### `POST /v1/recordings/{recording_id}/distillations`

Queues a proposal for the meeting; the worker prepares it. Each call queues a
new one.

| in | field | type | |
|---|---|---|---|
| path | `recording_id` | string | |
| reply | [A queued proposal](#a-queued-proposal) | | |
| reply | [A proposal not made](#a-proposal-not-made) | | without a vault or a model |

| status | code | numbers | cause |
|---|---|---|---|
| — | [Meeting refusals](#meeting-refusals) | | |
| 413 | `vault_response_too_large` | `bytes`, `max_bytes` | the answer is over 4 MiB |

### `GET /v1/vault/distillations/{proposal_id}`

| in | field | type | |
|---|---|---|---|
| path | `proposal_id` | string | |
| reply | [A prepared proposal](#a-prepared-proposal) | | in any status |

| status | code | numbers | cause |
|---|---|---|---|
| — | [Proposal read refusals](#proposal-read-refusals) | | |

### `PATCH /v1/vault/distillations/{proposal_id}`

A review of a `proposed` proposal, on the revision it was read at: decisions
on its contradictions and edits of its changes. The edited changes are
validated again before they are saved; the revision grows by one. Strict: an
unknown field or a value of another type is refused.

| in | field | type | |
|---|---|---|---|
| path | `proposal_id` | string | |
| body | `revision` | integer ≥ 0 | required: the proposal's `revision`; `changes` and `decisions` default to empty |
| body | `changes` | {change id: {include?,properties?,lines?}} | at most 24: `include` a boolean or null, `properties` new values by key (at most 40), `lines` new text by zero-based patch index (at most 80) |
| body | `decisions` | {contradiction id: string} | at most 200: `incoming`, `current` or `both` |
| reply | [A prepared proposal](#a-prepared-proposal) | | as revised |

| status | code | numbers | cause |
|---|---|---|---|
| 400 | `invalid_payload` | | an empty body |
| 413 | `too_large` | `resource`, `bytes`, `max_bytes` | a body over 8 MiB (`resource:"hub_request"`) |
| 400 | `vault_invalid_request` | `max_page_size`, `max_page` | a body that is not JSON, or a field missing, unknown, of another type or outside its bound; `message_fields` names the `field` and the `rule`. The numbers are the Notes read's page bounds, whatever the field |
| — | [Proposal read refusals](#proposal-read-refusals) | | |
| 409 | `distillation_not_proposed` | | the proposal is not `proposed` |
| 409 | `stale_revision` | | the proposal is at another revision; read it again |
| 400 | `distillation_edit_invalid` | | an edit of a change, property, line or contradiction the proposal does not have, or a new text or link that does not validate |
| 413 | `vault_note_too_large` | `bytes`, `max_bytes` | an edited note over 256 KiB |
| 413 | `distillation_too_large` | `bytes`, `max_bytes` | the revised proposal over 8 MiB |
| 404 | `recording_not_found` | `resource` | the meeting was deleted (`resource:"recording"`) |

### `POST /v1/vault/distillations/{proposal_id}/prepare`

Queues a new proposal for the same meeting, which reads the vault afresh; the
older one stays as it is.

| in | field | type | |
|---|---|---|---|
| path | `proposal_id` | string | |
| reply | [A queued proposal](#a-queued-proposal) | | the new one |
| reply | [A proposal not made](#a-proposal-not-made) | | without a model (without a vault it is `409 vault_not_connected`) |

| status | code | numbers | cause |
|---|---|---|---|
| — | [Proposal read refusals](#proposal-read-refusals) | | |
| — | [Meeting refusals](#meeting-refusals) | | |

### `POST /v1/vault/distillations/{proposal_id}/{action}`

`action` is `apply`, `discard` or `undo`. `apply` writes a `proposed`
proposal whose every contradiction is decided: it first checks that no note
it read changed, then journals and writes each note, the source, `index.md`
and `log.md`; a write that fails is rolled back as far as can be read back.
`discard` drops a `queued`, `proposed`, `failed` or `stale` proposal without
writing anything. `undo` restores the notes an applied proposal wrote, unless
they changed since (named in `skipped`), and reconciles an interrupted apply.

| in | field | type | |
|---|---|---|---|
| path | `proposal_id` | string | |
| path | `action` | string | `apply`, `discard` or `undo` |
| reply | [A prepared proposal](#a-prepared-proposal) | | after the action |

| status | code | numbers | cause |
|---|---|---|---|
| 404 | `distillation_action_invalid` | | another `action` |
| — | [Proposal read refusals](#proposal-read-refusals) | | |
| 409 | `distillation_not_proposed` | | `apply` on a proposal that is not `proposed`, or `discard` on one in any other status than those four |
| 409 | `distillation_undecided` | | `apply` with a contradiction not decided |
| 409 | `distillation_not_applied` | | `undo` on a proposal that was not applied |
| 409 | `distillation_validation_failed` | | the final notes fail the schema or source validation; prepare again |
| 409 | `distillation_content_changed` | `changed_notes` | notes it read changed since: the proposal becomes `stale` and nothing is written |
| 409 | `distillation_write_failed` | `bytes`, `max_bytes`, `upstream_status`, `upstream_code`, `timeout_seconds`, `max_depth` | a write failed: the proposal says what was rolled back and what needs recovery, and its `error.code` names the cause (for example `distillation_content_changed`, a note changed just before its own write); the numbers are those of the failure, when it had some |
| 409 | `vault_sync_version_missing` | | Fast Note Sync gave a note without its version and content hash, so the hub does not write |
| 413 | `distillation_too_large` | `bytes`, `max_bytes` | the proposal with its journal over 8 MiB |
| 404 | `recording_not_found` | `resource` | the meeting was deleted (`resource:"recording"`) |
| — | [Note text refusals](#note-text-refusals) | | a note it reads or would write |
| — | [Connector refusals](#connector-refusals) | | |

### A queued proposal

| in | field | type | |
|---|---|---|---|
| field | `id` | string | a UUID |
| field | `meeting_id` | string | the recording |
| field | `source_kind` | string | `meeting` |
| field | `status` | string | |
| field | `revision` | integer | grows with each review |
| field | `created_at` | string | UTC ISO 8601 |
| field | `changes` | array | |
| field | `conflicts` | array | |
| field | `quotes` | array | |
| field | `new_source` | object \| null | |
| field | `error` | object \| null | why it failed: `code` and its numbers |
| field | `changed_paths` | [string] | |
| field | `skipped` | [{path,code}] | |
| field | `dropped` | [{path,code}] | |
| field | `can_prepare_again` | boolean | |

The items of `changes`, `conflicts`, `quotes`, `new_source`, `skipped` and
`dropped` are described in [distillation](../docs/architecture/distillation.md).

### A prepared proposal

What the worker adds once the model answered. A proposal that failed may lack
them; it always has its cause in `error.code`.

| in | field | type | |
|---|---|---|---|
| field | [A queued proposal](#a-queued-proposal) | | |
| field | `title` | string | the meeting's title |
| field | `summary` | string | the source's summary |
| field | `people` | object | each named speaker's person note, or null when none matches |
| field | `by` | string | `orbit-hub/<installed version>` |

### A proposal not made

`200 {"prepared":false,"reason":"vault_or_model_not_configured"}`: no vault is
connected or no model is configured, so nothing was queued.

| in | field | type | |
|---|---|---|---|
| field | `prepared` | boolean | `false` |
| field | `reason` | string | `vault_or_model_not_configured` |

### Meeting refusals

| status | code | numbers | cause |
|---|---|---|---|
| 404 | `recording_not_found` | `resource` | the hub does not have the meeting (`resource:"recording"`) |
| 409 | `recording_id_ambiguous` | `matches_at_least` | a legacy UUID held by two recording devices |

### Proposal read refusals

| status | code | numbers | cause |
|---|---|---|---|
| 409 | `vault_not_connected` | | no vault is connected |
| 404 | `distillation_not_found` | | the hub has no such proposal |
| 409 | `distillation_vault_changed` | | the proposal belongs to another vault connection |
| 413 | `vault_response_too_large` | `bytes`, `max_bytes` | the answer is over 4 MiB |

## Plugins

A plugin declares itself in an `orbit-plugin.json` manifest, as
[plugin-v1.md](plugin-v1.md#manifest) defines it. This hub has one, Notes
(`vault`), whose routes are [Notes (vault)](#notes-vault) and
[Meeting distillation](#meeting-distillation); deleting a recording also
deletes what a plugin keeps of that meeting. The hub reads every manifest each
time it starts. A manifest outside `plugin-v1.md` stops the hub with the
file's path and the cause (the field, view or permission that fails), instead
of starting without that plugin's routes.

### `GET /v1/plugins`

The plugins of this hub, ordered by `id`, each manifest as its file says it.

| in | field | type | |
|---|---|---|---|
| reply | `plugins` | [[manifest](plugin-v1.md#manifest)] | ordered by `id` |

It has no refusals of its own.

### `POST /v1/plugins/{id}/call`

One call of a plugin, as [plugin-v1.md](plugin-v1.md#call) defines it. Notes
(`vault`) has nine, each the device's vault call with the same `call` tag and
its other fields in `input`: `config` (`{}`), `configure`
(`{configuration}`), `disconnect` (`{}`), `read` (`{request}`),
`list_distillations` (`{meeting_id, page}`, `meeting_id` null or text),
`distillation` (`{id}`), `prepare_distillation` (`{meeting_id}`),
`review_distillation` (`{id, review}`) and `distillation_action` (`{id,
action}`, `action` one of `apply`, `discard`, `undo`, `prepare`). Each answers
as its route answers: that route's body is `value`, and its refusals pass
unchanged, with their status, `code`, `message` and `refusal`. An `input`
without its fields, with others or of another type is `400
vault_invalid_request`. The hub does not keep, log, repeat or time a call; a
Notes call has its connector's limits, as its route has.

| in | field | type | |
|---|---|---|---|
| path | `id` | string | the plugin's `id` |
| body | `name` | string | one of the plugin's calls |
| body | `input` | object | the call's arguments; `{}` when it has none |
| reply | `value` | any JSON | what the call answers |

| status | code | numbers | cause |
|---|---|---|---|
| 404 | `plugin_not_installed` | | the hub has no plugin with that `id`, whatever its shape as one path segment; the body is not read. An empty `id`, or one with `/` (also as `%2F`), names no route: `404` with no `code` |
| 413 | `plugin_call_too_large` | `bytes`, `max_bytes` | a body over `PLUGIN_CALL_MAX_BYTES`, 1 MiB; `bytes` is what had arrived when it was seen |
| 400 | `invalid_request` | | a body that is not an object of exactly `name`, a text, and `input`, an object; an empty body too |
| 404 | `plugin_call_unknown` | | the plugin has no call with that `name`; the refusal does not repeat it |
