# Connect a Hermes profile to Orbit

The Orbit platform plugin connects a Hermes Agent profile to one Orbit hub.
Orbit owns the visible conversation and its history. Hermes runs the model and
keeps the session context it needs to continue a conversation. This release
supports Hermes Agent 0.22.5, revision `bf0203a794a07`.

## Register the installation

Follow [External agents](external-agents.md) on the hub to create an
installation and save the printed credential. Add `interactions:request` for
native approval and clarification cards. To register Kimen and the remaining
Orbit tools, add the relevant `tools:<group>` scopes from the
[agents-v1 contract](../contracts/agents-v1.md#call-orbit-tools-f1c). Orbit also
checks which groups are enabled in Settings and whether the paired Mac has the
capability the call needs.

## Configure the Hermes profile

Copy `integrations/hermes/orbit` into `$HERMES_HOME/plugins/orbit` for the
profile you want to connect. Add these entries to that profile's config and
include any existing enabled plugins and platform toolsets you still use.

```yaml
plugins:
  enabled: [orbit]
platforms:
  orbit:
    enabled: true
platform_toolsets:
  orbit: [orbit, clarify]
streaming:
  enabled: true
  transport: edit
logging:
  level: WARNING
```

Set `ORBIT_HUB_URL` to an HTTPS origin such as `https://hub.example`, and set
`ORBIT_ALLOWED_USERS=orbit-user`. Use the profile's environment or its private
`.env`. Supply the credential as `ORBIT_AGENT_TOKEN` or set
`ORBIT_AGENT_TOKEN_FILE` to the absolute path of a file readable only by the
gateway owner. With both set, the environment credential takes precedence.
A loopback HTTP hub must explicitly enable insecure localhost.

Hermes 0.22.5 writes inbound message previews at INFO. Set the profile's log
level to WARNING and start the gateway without verbose logging to keep those
previews out of the Hermes logs.

Start the chosen profile's Hermes messaging gateway in the foreground with
`hermes gateway run` under that profile's `HERMES_HOME`. Select the external
agent in Orbit and send a message. The Orbit toolset is populated from the hub
when the adapter connects. Restart the gateway after granting new tool groups.
The hub applies every revocation immediately.

Orbit sessions use a chat identity derived from the hub origin, the
installation ID and the Orbit conversation ID. They keep the same identity
across a gateway restart on the same profile. A previously started but
unsettled turn is reported as uncertain on recovery. Review any possible
effect before issuing another command.

## Serve an existing Hermes agent

Find the agent's ID in the hub's `orbit.toml`. A hub with an implicit Hermes
agent uses the ID `default`. Keep the existing Hermes configuration, the
WebSocket service and the profile's legacy `orbit-mcp` settings so that earlier
conversations can continue using them.

On the hub, register one installation for that ID. The example grants native
cards, Kimen, device discovery and screen reads. Add the tool scopes the
operator wants to grant from the [agents-v1 contract](../contracts/agents-v1.md).

```sh
orbit-hub --config orbit.toml agents attach-external deimos \
  --permission events:read --permission messages:write \
  --permission interactions:request --permission tools:generated_ui \
  --permission tools:devices --permission tools:screen
```

Install and configure the plugin in the same Hermes profile by following
[Configure the Hermes profile](#configure-the-hermes-profile). Use the
credential printed by `attach-external`. Verify that the gateway connects and
that `GET /v1/agents/me` returns the configured agent ID from the hub.

Set this top-level key in the hub configuration and restart the hub.

```toml
hermes_agents_v1_agent = "deimos"
```

In Orbit, confirm that the assistant shows the same name and voice and answers
to the same wake phrase. Send a message in an existing conversation and a new
one. The existing conversation should retain the WebSocket session and its
context. The new conversation should appear in the plugin's mailbox and support
a Kimen card and click if granted. Run the operator cutover after the release
has been authorized.

To roll back the selection, remove `hermes_agents_v1_agent` and restart the hub.
Conversations opened afterward use the WebSocket. Keep the installation,
gateway and Hermes profile data for conversations that started on agents-v1.
They still use the plugin and its own model sessions. Rotate the installation
credential if needed. A revoked installation refuses new turns on those
conversations until it is restored. The mailbox can accept turns while the
plugin reconnects, and an interrupted attempt with an uncertain outcome is
never replayed on the WebSocket.

After a gateway crash, the plugin reports an interrupted attempt as uncertain.
Hermes can hold that session in `unknown_execution`. Check the outcome before
sending another instruction to that session.

Hermes keeps the two transports' conversation transcripts in separate
sessions. They can use the same profile memory. The Orbit plugin passes a chat
message such as `/resume` to the model as text, so that message cannot attach a
WebSocket session. Keep the existing WebSocket data for older conversations.

## Reproduce the acceptance test

The contract kit runs the adapter against a real test hub with a double for
the Hermes runtime. The repeatable Hermes test uses the installed checkout,
a temporary profile and home, a loopback model, and a simulated Mac. Pass the
Python interpreter from a working Hermes runtime for the supported revision.

```sh
timeout 180s server/.venv/bin/python integrations/hermes/orbit/tests/real.py \
  --hermes-checkout /path/to/hermes-agent \
  --hermes-python /path/to/hermes-runtime/bin/python
```

The Deimos comparison starts both servers against the temporary profile. It
times the persisted user message to the first streamed text and completion
as observed over the Mac protocol. It also checks mixed transport turns and a
gateway crash followed by a hub restart and a change to the routing setting.

```sh
timeout 600s server/.venv/bin/python integrations/hermes/orbit/tests/deimos_real.py \
  --hermes-checkout /path/to/hermes-agent \
  --hermes-python /path/to/hermes-runtime/bin/python
```

## Conversation preferences and instructions

The Orbit plugin passes the current preferences and conversation instructions
in Hermes's `MessageEvent.channel_prompt`. Hermes sends them as system context
for that turn alongside the profile's personality. Hermes can retain the
system context in its session database. The text is kept out of user messages.

Hermes conversations pinned to WebSocket, including older Deimos
conversations, continue on that transport. Their `prompt.submit` contract
rejects per-turn system context. Deimos receives these settings when its
conversation is pinned to the Orbit plugin.
