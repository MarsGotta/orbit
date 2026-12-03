# Write an external Orbit agent

An external agent runs wherever you host it. It makes outbound HTTPS requests
to Orbit Hub, receives the text of the conversations assigned to it, and
publishes replies using [agents-v1](../contracts/agents-v1.md).

1. Ask the hub owner to register your installation with `orbit-hub agents
   add-external`. Save the credential in your runtime's secret store. Check
   the connection and permissions with `GET /v1/agents/me`.
2. Run one mailbox poller. Record the event ID, the conversation and turn IDs,
   and your claim key before claiming. Keep a separate execution record per
   turn, even when your process can work on several conversations.
3. Start work only after obtaining the grant. Publish complete text snapshots
   while answering, send one final message, then finish the turn. Reuse an
   output key when recovering its receipt and retain the original body.
4. Stop work on `turn.cancel_requested`. Report cancellation on the original
   attempt. When an execution is uncertain after a restart, recover the original
   attempt using your record and report its known outcome or `uncertain`.

Bind reply and tool callbacks to the exact input event before handing them
to your runtime. A session key groups conversation history across turns.
Keep a separate binding keyed by the event ID, validate it when each callback
runs, and retire it on Stop or completion. Resolve the grant in the adapter
from that binding. Keep credentials and grants out of the model's prompt,
tool schemas and arguments, transcripts, and diagnostics.

## Interfaces and native cards

Publish a Kimen surface with `ui.publish` before your final message. Treat a
`ui.action` as a new turn and claim it with its own turn ID. It carries the
validated action and collected values. For consent or a question, publish a
native card and keep its request ID with the original turn. Record the human
decision from the mailbox and publish an `interaction.receipt` when you know
whether it was applied. A click inside Kimen and a decision on a native
approval card carry different authority.

The [F1b contract](../contracts/agents-v1.md#f1b--kimen-surfaces-and-native-cards)
has the permission flags and request examples.

## Use tools during a turn

Ask the hub owner for the tool scopes the installation needs. Read
`GET /v1/agents/tools` for the current tool schemas. Pass the original
conversation ID, turn ID and claim grant when invoking a tool. For a Mac
action, keep its idempotency key and operation ID with your execution record
so you can recover its outcome. See the [tool wire contract](../contracts/agents-v1.md#call-orbit-tools-f1c).

## Try with the echo consumer

Run the standard-library Python example against an isolated hub. For local
testing, put the credential into the process environment as
`ORBIT_AGENT_TOKEN` through your shell or secret manager, then run:

```sh
python3 integrations/example-agent/echo.py https://hub.example
```

Open Orbit, select the registered assistant and send a short message. The
example echoes it into the conversation. It also echoes the action name if
given a Kimen action turn. The example exits on a connection
failure. Starting it again picks up unclaimed turns. It keeps its cursor in
memory and does not reconcile a claimed attempt after losing its connection.

For a Mac acceptance check, use Orbit Pruebas and an isolated hub. Open two
conversations with the installation, check that each reply lands in the right
history, and reconnect the Mac and read both histories again. With a consumer
that waits after claiming, press Stop in one conversation and check that its
cancel event names that turn, late text is refused, and the other conversation
still answers. Rotate the test credential while a poll waits and check that the
previous credential is rejected.

The [OpenClaw channel](openclaw-orbit.md) uses the same endpoints and permissions.
Its isolated acceptance script drives an installed gateway and a real hub,
with a model and two paired Macs simulated on loopback.

## Conversation preferences and instructions

Orbit can add the person's response language, tone, notes about them and the
instructions for the current conversation. Agents-v1 includes a versioned
`orbit_context` in each new message or Kimen action. Use its prompt as
system context for the current turn alongside the agent's personality.
The Hermes plugin and OpenClaw channel do this. Changes apply when the next
turn is admitted. See the [mailbox contract](../contracts/agents-v1.md#read-the-mailbox).
