# Orbit agents-v1

An external installation pulls turns from one Orbit hub and sends their text
back. The hub owns conversation history and chooses the installation. Use
HTTPS and send `Authorization: Bearer <credential>` on every request.
Loopback HTTP works only on hubs explicitly configured to allow it. Responses
use `Cache-Control: no-store`. Keep credentials and grants out of logs, URLs,
prompts and model calls.

## Registration and identity

Run these commands as the local owner of the hub's data and storage key:

```sh
orbit-hub --config orbit.toml agents add-external --id birch --name Birch
orbit-hub --config orbit.toml agents rotate birch
orbit-hub --config orbit.toml agents revoke birch
```

Add and rotate print one line containing the new opaque credential. Save it
when the command succeeds. The hub stores only its hash and can only issue a
replacement. The agent ID identifies the roster entry, its access groups and
its conversations. The installation ID identifies this registration across
credential rotations. Registration grants `events:read` and `messages:write`
by default. Repeat `--permission` to grant an explicit subset.

`GET /v1/agents/me` returns the current identity:

```json
{
  "version": "agents-v1",
  "agent_id": "birch",
  "installation_id": "85571d17-a0ba-490f-aca8-60760d7c3766",
  "name": "Birch",
  "permissions": ["events:read", "messages:write"]
}
```

Rotation immediately invalidates the previous credential and closes previously
claimed live turns as uncertain. The new credential can pick up unclaimed work.
Revocation invalidates the credential and closes unclaimed turns as failed and
claimed turns as uncertain. Rotate a revoked installation to enable new turns.
A result already committed before revocation remains in history.

For an existing, configured Hermes agent, the owner can run
`orbit-hub --config orbit.toml agents attach-external deimos` with the same
permission flags. It registers one installation under the existing agent ID
and keeps its roster entry. Setting top-level `hermes_agents_v1_agent = "deimos"`
selects the installation for new conversations. A conversation assigned to an
installation keeps that ID across hub restarts and credential rotations.
Removing the setting routes future conversations to the Hermes WebSocket.
Existing conversations keep their original transport. See the
[operator guide](../docs/hermes-orbit.md#serve-an-existing-hermes-agent).

## Read the mailbox

`GET /v1/agents/events?after=<cursor>&wait=20` requires `events:read`. Omit
`after` to start at the beginning of the available mailbox. Use `wait=0` for
a single check or a value up to **25 seconds** to wait for events. The hub
allows one waiting poll per installation. The page has at most **8 events**
and at most **262144 bytes** of encoded JSON, including its cursor and envelope.

```json
{
  "cursor": "<opaque cursor>",
  "events": [{
    "version": "agents-v1",
    "event_id": "7ca029e4-ce23-41a7-9136-9d8ecb6d485f",
    "seq": 14,
    "type": "message.received",
    "conversation_id": "1fa29ba7-2be2-4799-b7e8-25340f9dbe04",
    "turn_id": "1f6c575a-faf2-443c-8502-ca66aa04158c",
    "orbit_context": {
      "version": 1,
      "system_prompt": "Apply these alongside your existing personality and skills.\n\nThe person's preferences in Orbit:\nTone: Concise"
    },
    "data": {
      "text": "When does the Birch Workshop start?",
      "context": "[Orbit · Ada’s Mac · text]",
      "attachments": []
    }
  }]
}
```

Events are ordered by increasing installation-local sequence. There may be
gaps. `data.text` is the input to answer. Meeting questions can include the
hub-supplied meeting context. `data.context` gives the origin and input mode.
`data.attachments` lists attachment IDs. The text contract carries attachment
references, with no attachment read operation. A `turn.cancel_requested`
event carries the same envelope and has an empty `data` object.

Each new `message.received` and `ui.action` has an `orbit_context` object.
Version `1` contains a UTF-8 `system_prompt`: Orbit's owner preferences and
the conversation's instructions, labelled separately when present. The hub
takes this snapshot when it admits the turn. Re-delivery gives the same
snapshot, even if the owner has edited the settings in the meantime. An empty
prompt clears any Orbit context applied to the previous input. Events from
older hubs and events already queued before the upgrade may omit the field.
Ignore an unrecognized context version.

Append this text to the runtime's existing system instructions for this turn.
Keep it out of user messages, reply text and diagnostics. Tool receipts,
interruptions and other control events carry no `orbit_context`.

Save the opaque cursor only after recording the page or handling its events.
A page (even an empty one) returns the next cursor. Repeating a read can deliver
the same unclaimed event; use `event_id` for local deduplication. Claimed turns
are never redelivered as `message.received`. If a cursor expires after 86400 seconds (24 hours),
poll without `after` to recover currently available work. Unclaimed turns
survive cursor expiry. Cancellation events and output receipts are retained
for the same interval after the turn closes. Conversation messages have their own
retention.

On graceful shutdown, the hub ends waiting polls early with the usual page,
including its cursor even when empty. Events committed after that page's
mailbox snapshot can be read from its cursor after restart.

## Claim before starting

All turn writes use
`/v1/agents/conversations/{conversation_id}/turns/{turn_id}`, with both IDs
from the event. Send JSON and a fresh lowercase UUID in the `Idempotency-Key`
header for each logical write.

`POST /v1/agents/conversations/{conversation_id}/turns/{turn_id}/claim`
requires `events:read` and takes `{}`. The response is:

```json
{"grant": "<opaque attempt grant>", "generation": 1}
```

Persist the claim key before the request. Repeating the same claim returns the
same grant, which is tied to the installation, conversation, turn and credential
generation. A different claim key cannot take over an already claimed turn.
If a claim response is lost, the claimant can retrieve it with the original
key. Use a local execution record before starting work so recovering the grant
cannot start the same work twice. If execution may have started, reconcile the
original attempt or finish it as `uncertain`.

## Publish and finish

`POST /v1/agents/conversations/{conversation_id}/turns/{turn_id}/outputs`
takes one of these JSON bodies:

```json
{"grant": "<grant>", "type": "text.progress", "seq": 1, "text": "Checking the schedule…"}
```

```json
{"grant": "<grant>", "type": "message", "text": "The workshop starts at 10:00."}
```

```json
{"grant": "<grant>", "type": "turn.finished", "status": "completed"}
```

- `text.progress` requires `messages:write`. Supply the whole current preview
  with a strictly increasing positive signed 64-bit sequence. Empty text
  clears the preview. The preview can be lost when the hub restarts. A turn
  takes up to 4096 progress updates, with a separate final message and finish.
- `message` requires `messages:write`. One nonempty final message is saved to
  Orbit history immediately. Progress and final text each allow **32000
  characters**. The request-wide limit is **262144 bytes** of encoded JSON.
- `turn.finished` requires the grant. Use `completed`, `failed`, `cancelled`
  or `uncertain`. `failed` requires a `cause`, a short diagnostic code like
  `model_deadline`. `cause` is optional for the other states. It must start
  with a lowercase ASCII letter, with up to 63 further lowercase letters,
  digits or underscores. Use diagnostic codes without private content.
- After Stop, new text and other terminal statuses are refused. An executing
  installation can acknowledge the stop with `turn.finished/cancelled`.
  Unclaimed turns close on Stop. A claimed turn with no acknowledgement within
  30 seconds closes as uncertain.

A successful publication returns `output_id` and `type`, with `seq` for
progress, `message_id` for a final message or `status` for a finish. Repeating
a write with the same key and JSON values returns the same receipt, even
after closure or cancellation, while the grant and credential remain valid.
Changing any value with the same key is a collision.

## F1b — Kimen surfaces and native cards

Grant `ui:write` for surfaces and `interactions:request` for native approval
and clarification cards. These are opt-in permissions. For example, register
an installation with `--permission events:read --permission messages:write
--permission ui:write --permission interactions:request`. The hub's
`generated_ui` access group must also be enabled for surface publication.

### Publish a surface

Send a `ui.publish` output before the final `message`. The UI publication
window is 600 seconds from turn admission. A turn admitted before surface
publication was supported can still answer in text. Use a Kimen document
matching the [chat schema](../server/orbit_hub/genui/artifacts/ui-spec.schema.json)
and optionally provide plain text for clients without Kimen support.

```json
{
  "type": "ui.publish",
  "grant": "<grant>",
  "spec": {
    "version": 1,
    "actions": ["reserve"],
    "root": {
      "component": "ki-button",
      "id": "reserve",
      "action": "reserve",
      "slots": {"": ["Reserve a seat"]}
    }
  },
  "fallback": "You can reserve a seat for the Birch Workshop."
}
```

The same `emit_ui` validator and encrypted chat store apply. One response can
have one surface, at most 16384 UTF-8 bytes including a supplied fallback,
64 nodes and depth 12. The receipt includes `surface_id`, `revision` and
`message_id`. The final `message` adds its text to that same message ID,
keeping the fallback. A successful finish without a `message` uses the
surface's fallback. Replay the original publication with its original
idempotency key to recover its receipt.

A validated click produces a `ui.action` event with a new `turn_id` in the
same conversation. Claim it as you would a text turn. Its `data` carries
the source message and surface, the revision, the action, the control's
`node_id` or `path`, and the collected `values` of the control:

```json
{
  "message_id": "42",
  "surface_id": "330fc03f-362e-4372-9dcf-5926ddbc1bc7",
  "revision": 1,
  "action": "reserve",
  "node_id": "reserve",
  "values": {}
}
```

KIM-4 checks the stored revision, control, action and declared values before
admission. The action parameters are limited to 4096 bytes. Repeating the same
Mac submission does not open a second turn. Like text turns, actions can be
redelivered until claimed.

### Ask the person and acknowledge their decision

Use `approval.request` to show a native card offering allow once and deny.
Use `clarification.request` to collect free text with optional suggestions.

```json
{"type": "approval.request", "grant": "<grant>", "description": "Reserve a seat for Ada Vale?"}
```

```json
{
  "type": "clarification.request",
  "grant": "<grant>",
  "questions": [
    {"qid": "bay", "question": "Which bay?", "choices": ["Bay four", "Bay six"]},
    {"qid": "time", "question": "What time?"}
  ]
}
```

For a single clarification, send `question` and optionally `choices` instead
of `questions`. A question in a batch can also supply `multi_select`.
Descriptions and questions allow up to 2048 characters. Up to 32 suggestions
of 256 characters each fit per question. A batch accepts up to 16 unique
question IDs of 160 characters each and 8192 bytes using the native card's
JSON encoding. Each turn allows up to 16 card requests.

A card receipt includes the hub's `request_id`. The person's decision
arrives in the same claimed turn as `approval.responded` with
`data: {"request_id":"<id>","choice":"once"}` (or `"deny"`), or
`clarification.responded` with
`data: {"request_id":"<id>","question_id":"bay","answer":"Bay four"}`.
For a single clarification, `question_id` is null. A Kimen action carries
no consent authority.

Record the decision event by `event_id` before applying it. After applying
the decision, publish `interaction.receipt` with the original grant and
request ID, and the same question ID when answering part of a batch.
`applied: true` confirms handling the person's decision, including a denial.
Send `applied: false` if it could no longer be applied, which expires the
card. An agent credential can request a card and acknowledge a real
decision. The Mac supplies the decision.

```json
{
  "type": "interaction.receipt",
  "grant": "<grant>",
  "request_id": "e3af7617-7bcb-4b8d-81df-ba5437cd1b36",
  "question_id": "bay",
  "applied": true
}
```

The receipt includes `request_id`, `applied` and `remaining` question IDs.
The next question can be answered after the preceding receipt. A decision
remains available in the encrypted mailbox until acknowledged, or until its
turn is stopped or closed. Repeating a read without a newer cursor can
return the same unacknowledged decision. Reconcile any uncertain application
before sending the receipt. Replay a lost receipt response with its original
idempotency key. A Mac awaiting confirmation reports uncertainty after
30 seconds. A late receipt on a still-live turn updates its card.

Along with the common refusals below, F1b returns:

| HTTP | Code | Meaning or fields |
|---|---|---|
| 403 | `agent_access_disabled` | `agent_id` and disabled `group` |
| 409 | `ui_turn_origin_missing`, `ui_turn_expired` | Turn predates F1b or publication window elapsed. Expiry includes `age_ms` and `ttl_seconds` |
| 409 | `ui_surfaces`, `ui_already_published` | Turn already has a surface. Count and maximum |
| 422 | `ui_schema`, `ui_component`, `ui_property`, `ui_bytes`, `ui_nodes`, `ui_depth` | Correct the Kimen document. Validation returns its diagnostic fields |
| 409 | `interaction_expired`, `interaction_decision_missing`, `interaction_question_mismatch` | The request is no longer pending, has no decision, or has a decision for a different question |
| 413 | `interaction_questions_too_large` | Measured batch `bytes` and `max_bytes` |
| 422 | `interaction_questions` | Use one question or a batch with unique IDs and per-question choices |
| 429 | `interaction_request_limit` | Request `count` and `max` for the turn |

## Refusals

The JSON contains `code`, `message`, an operation ID and `refusal` with
safe diagnostic fields and the retry disposition. Read the stable code
before deciding how to recover.

| HTTP | Code | Meaning or fields |
|---|---|---|
| 401 | `credential_invalid` | Missing, invalid or wrong credential type |
| 401 | `credential_revoked` | Known credential disabled or replaced. Presented and current generation |
| 403 | `permission_missing` | Required `permission` |
| 404 | `conversation_unassigned` | This pair of IDs is outside the installation's current assignment or its receipt window has elapsed |
| 409 | `attempt_substituted` | Invalid, superseded or already held attempt |
| 409 | `turn_closed`, `turn_cancelled` | No new result can be accepted. A closed turn reports its terminal `state` |
| 409 | `idempotency_collision` | The key already records another output |
| 409 | `message_already_published`, `progress_out_of_order` | Final message already present or stale progress, with `seq` and `last_seq` for stale progress |
| 410 | `cursor_expired` | Cursor `age_seconds` and `retention_seconds` |
| 400 | `cursor_invalid` | Malformed cursor or different installation |
| 413 | `too_large`, `text_too_large` | Observed and maximum bytes or characters |
| 422 | `wait_invalid`, `wait_out_of_range` | Poll interval and its allowed range in seconds |
| 422 | `invalid_agent_body`, `idempotency_key_invalid`, `message_empty`, `failure_cause_required`, `failure_cause_invalid` | Correct the body or key |
| 429 | `poll_in_progress`, `progress_limit` | `count` and `max`. The poll refusal includes `max_wait_seconds` |

The Mac also sees `mailbox_full` when the installation has **64** open turns
(`count` and `max`), or `event_too_large` if its turn cannot fit in a page
(`bytes` and `max_bytes`). The Mac still uses its existing per-conversation
queue and its own device credential.

See the [Python echo consumer](../integrations/example-agent/echo.py) and the
[agent guide](../docs/external-agents.md) for a runnable example.

## Call Orbit tools (F1c)

`GET /v1/agents/tools` returns `{"tools": [...]}` with the names, descriptions
and `inputSchema` values from Orbit's MCP catalogue. A tool appears when the installation has its `tools:<group>` permission and
the corresponding group is enabled in Orbit Settings. Both checks are applied
again at invocation. Tool permissions are opt-in. The hub owner can grant them
when registering an installation, for example:

```sh
orbit-hub --config orbit.toml agents add-external --id birch --name Birch \
  --permission events:read --permission messages:write --permission tools:screen
```

The Orbit groups are `screen`, `control`, `calendar`, `meetings`, `files`,
`generated_ui` and `notes`. The ungrouped tools have explicit scopes
`tools:devices` (`orbit_devices`), `tools:attachments` (`orbit_attachment`)
and `tools:skills` (`orbit_skill`).

`POST /v1/agents/tools/{name}` takes the IDs from a mailbox event, the grant
from its claim and arguments from the tool's schema. For example, send this
body to `POST /v1/agents/tools/orbit_windows`:

```json
{
  "conversation_id": "1fa29ba7-2be2-4799-b7e8-25340f9dbe04",
  "turn_id": "1f6c575a-faf2-443c-8502-ca66aa04158c",
  "grant": "<attempt grant>",
  "arguments": {}
}
```

The body limit is **262144 bytes**. Successful HTTP calls return the MCP
tool result as JSON. Read `isError` (defaults to false if omitted) and the
typed `content` blocks. A result can contain text, structured data or images.
Tool-level failures may return HTTP 200 with `isError: true` and a diagnostic
code. HTTP refusals use the usual agents-v1 error envelope.

A device tool uses the Mac or other paired device of the turn, the one the
person wrote from; omit the optional `device` argument for it. To use another
of the hub's paired devices, supply its ID or name. The device must support
the requested capability and be connected: one that is not answers
`isError: true` with `structuredContent` `{"code":"device_unavailable",
"device_name","last_seen_ms","connected"}` (the names connected now); a name
the hub does not have answers `unknown_device`. Device discovery
(`orbit_devices`) lists every paired device. Each result of a tool that
reaches a device ends with a text block `From the Mac «<name>».`
`orbit_action_result` reads an action on the device that ran it. Attachments
are limited to the assigned conversation, and skills are the agent's own
enabled skills.
Meeting and vault tools use the hub's existing personal meeting and Notes
collections. To include a Kimen surface in an answer, call `emit_ui` before
sending the final text. The surface and the final text share one history row.

For `orbit_perform_action`, persist a fresh lowercase UUID and send it as
`Idempotency-Key`. The hub reserves the operation before sending it to the
Mac. The response includes the `operation_id` and an outcome such as
`in_progress`, `performed` or `unknown`. Use `orbit_action_result` with that
ID and the original turn and grant to read the outcome, even after the turn
closes or Stop is requested. If the HTTP response was lost, repeat the
original action call with its original key and arguments to recover its
receipt. The same key within the attempt cannot dispatch the action twice.
A different action with that key is refused as `idempotency_collision`.
Keep the receipt locally if needed after the turn's retention window. If the
Mac's receipt is lost, the hub records `unknown`. Check the action's effect
before deciding whether to request any new action.

An unknown tool returns `tool_not_found` (404), a missing scope
`permission_missing` (403), and a disabled Orbit group
`agent_access_disabled` (403). New work requires an open, uncancelled attempt.
Credential rotation or revocation also fences receipt reads.
