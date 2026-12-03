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

Save the opaque cursor only after recording the page or handling its events.
A page (even an empty one) returns the next cursor. Repeating a read can deliver
the same unclaimed event; use `event_id` for local deduplication. Claimed turns
are never redelivered as `message.received`. If a cursor expires after 86400 seconds (24 hours),
poll without `after` to recover currently available work. Unclaimed turns
survive cursor expiry. Cancellation events and output receipts are retained
for the same interval after the turn closes. Conversation messages have their own
retention.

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

The hub binds a device tool to the Mac or other paired device that owns the
turn. Omit the optional `device` argument to use it. If supplied, use that
device's ID or exact name. The device must support the requested capability.
Device discovery only describes the turn's device. Attachments are limited
to the assigned conversation, and skills are the agent's own enabled skills.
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
`agent_access_disabled` (403). A device outside the turn returns
`device_outside_turn` (403). New work requires an open, uncancelled attempt.
Credential rotation or revocation also fences receipt reads.
