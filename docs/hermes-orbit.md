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
```

Set `ORBIT_HUB_URL` to an HTTPS origin such as `https://hub.example`, and set
`ORBIT_ALLOWED_USERS=orbit-user`. Use the profile's environment or its private
`.env`. Supply the credential as `ORBIT_AGENT_TOKEN` or set
`ORBIT_AGENT_TOKEN_FILE` to the absolute path of a file readable only by the
gateway owner. With both set, the environment credential takes precedence.
A loopback HTTP hub must explicitly enable insecure localhost.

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
