# Connect OpenClaw to Orbit

The Orbit channel runs in the OpenClaw gateway. It polls the Orbit hub assigned
to its installation and answers using OpenClaw's configured model. Orbit owns
the Mac conversation, voice, and tool permissions. The connector was exercised
with OpenClaw **2026.9.3** (`1391f7c`) on Node **26.8.2**. Its package
manifest declares that OpenClaw version as the minimum host.

## Register and configure

On the hub host, register the installation with the permissions it needs. This
example gives Orchard text, Kimen, a clarification card, and screen reads:

```sh
orbit-hub --config orbit.toml agents add-external --id orchard --name Orchard \
  --permission events:read --permission messages:write --permission ui:write \
  --permission interactions:request --permission tools:screen
```

Enable the matching Generated UI and Screen groups in Orbit's agent settings.
The registration command prints the credential once. Give the gateway
`ORBIT_HUB_URL` (an HTTPS origin, for example `https://hub.example`) and
`ORBIT_AGENT_TOKEN` through its process environment. Keep the token in the
operator's secret store. HTTP works on loopback when the hub explicitly allows it.

Merge this fragment into the gateway's configuration, replacing the path
with the absolute path to the checked-out plugin directory:

```json
{
  "plugins": {
    "allow": ["orbit"],
    "load": { "paths": ["/opt/orbit/integrations/openclaw/orbit"] },
    "entries": { "orbit": { "enabled": true } }
  },
  "channels": { "orbit": { "enabled": true } }
}
```

Preserve your existing permitted plugins and provider entries when merging those
lists. The channel uses the `main` agent's workspace and configured primary
model. Run one gateway for each Orbit installation. Keep its OpenClaw state
directory across restarts. The channel's journal in that directory stores
identifiers and idempotency keys for unfinished claims. At startup, the channel
closes an interrupted attempt it may have started as uncertain. A claim known
to precede model dispatch closes with a separate cause.

In Orbit, select Orchard and send a message. The model can use
`orbit_publish_ui` to attach a Kimen document, `orbit_ask` to wait for an
answer on a native clarification card, and `orbit_tool` to fetch the allowed
catalogue and invoke a tool. To use `orbit_tool`, omit the name to list
available tools with their input schemas, then supply a name and its arguments.
Orbit checks both the installation permission and the agent's access group at
invocation. If an action's HTTP outcome is unknown, check its observed effect
before requesting a new action. Stop cancels the bound OpenClaw run and closes
that Orbit attempt.

## Repeat the acceptance check

From the Orbit checkout, using the hub's locked Python environment:

```sh
timeout 150s server/.venv/bin/python integrations/openclaw/tests/real.py \
  --node /absolute/path/to/node --openclaw /absolute/path/to/openclaw
```

The script creates a temporary OpenClaw home, state directory, workspace and
config, and gives the gateway an explicit process environment. It starts an
isolated hub, a fixture model and a recorder for the agent HTTP traffic on
loopback. Two simulated Macs answer synthetic screen reads. The fixture retains
a tool callback created for an earlier turn and invokes it when the model asks
for a tool during the click turn. The script checks each turn's grant and
verifies that the retained callback produces no hub write. It also checks
native question receipts, Stop while the provider holds its stream open, and
exclusion of one credential and four grants from the captured requests, history and logs.

For the repository gate, Node 22 runs the runtime double through the hub's
pytest suite. The real gateway check uses OpenClaw's supported Node version.
On a Mac, run Orbit Pruebas against an isolated hub and confirm the draft,
Kimen click, question receipt, screen read, and Stop in the app.

## Conversation preferences and instructions

The channel applies the current Orbit settings with the runtime's
`extraSystemPrompt` for each message or Kimen action. OpenClaw keeps its
configured personality. Orbit's text stays out of the user's message.
