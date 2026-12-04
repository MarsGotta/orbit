# Generated interfaces in Orbit chat

Use plain text for a direct answer. A generated surface helps when someone
needs to make a choice, fill in a short form, or compare data that is clearer
as a table or chart. Include a plain-text fallback with the same result or
instructions for replying in text. Orbit uses that fallback when the client
cannot show the surface.

## Desktop theme

Orbit owns its Kimen theme in
[`packages/orbit-ui/design/kimen-theme.css`](../packages/orbit-ui/design/kimen-theme.css).
It loads Kimen's core and reassigns public `--ki-*` properties on `:root`.
Orbit's [palette](../packages/orbit-ui/design/tokens.css) supplies the colors
and sets `color-scheme` from the system or the fixed Light and Dark choices.
The same theme applies to both Orbit's controls and generated surfaces.

Change a shared Orbit color in the palette, or change its mapping or
contrast-specific value in the Kimen theme. Put shared appearance on
semantic tokens and use component tokens for differences such as switch
tracks. Keep each component's Kimen token stylesheet loaded with it. Kimen's
preference modes apply over the default mapping through their own tokens.
See the [Kimen theming guide](https://kimen.dev/docs/guides/theming/#build-your-own-theme).

Run `bash scripts/check.sh ui` after changing the theme or upgrading Kimen.
The design tests read the installed package's token graph. WebKit tests
measure contrast using the resolved CSS colors and composite transparent
colors over their backgrounds before comparing with the WCAG thresholds.

## Agent support

| Agent | Tools for generating a surface | Can receive an action as a new turn |
|---|---|---|
| OpenAI-compatible API (`openai`) | `emit_ui` and `ui_components` | Yes |
| Claude Code (`claude-code`) | `emit_ui` and `ui_components` | Yes |
| Codex (`codex`) | `emit_ui` and `ui_components` | Yes |
| Hermes (`hermes`) | `ui_turn_binding_hermes` on a direct emission attempt | Yes |

API, Claude Code and Codex agents need this hub's Orbit MCP translator and
the `generated_ui` access group enabled for the agent. The hub binds each
emission to the agent, device, conversation and current turn. Codex supplies
the app-server's thread and turn identity in MCP request metadata.

In the Hermes profile mode that Orbit uses, MCP calls carry neither
conversation nor turn identity. Supporting emission would require
session-scoped MCP for the Orbit source in the gateway, or Orbit sessions
using ACP.

A submitted action goes to the agent of the conversation that owns the
stored surface. See the [self-hosting setup](self-hosting.md).

## Author a surface

Call `ui_components` with one to four tags, for example
`{"names":["ki-card","ki-input","ki-button"]}`. The reply includes the Orbit
guide, the limits and each requested component's allowed props, slots, events
and example. Split the lookup into smaller calls if it hits the 32 KiB reply
ceiling. Use the Orbit subset and inline data. Approval and permission
requests use Orbit's native controls.

Pass the surface as the arguments to `emit_ui`. This form binds a button
to `choose_bay`. The top-level `actions` list declares the intent, while
`collect` maps the returned key `bay` to an input node's ID.

```json
{
  "version": 1,
  "actions": ["choose_bay"],
  "root": {
    "component": "ki-card",
    "slots": {
      "": [
        {"component": "ki-input", "id": "bay", "props": {"label": "Freight bay"}},
        {
          "component": "ki-button",
          "id": "choose",
          "props": {"type": "button"},
          "action": "choose_bay",
          "collect": {"bay": "bay"},
          "slots": {"": ["Use this bay"]}
        }
      ]
    }
  },
  "fallback": "Type the freight bay you would like to use."
}
```

An ordinary button dispatches its string action on click. For event-specific
bindings, use a map from the component's supported events to declared actions.
Collected values are text, finite numbers or booleans. A button without
`collect` sends an empty object. The tool returns the surface ID and
revision once the hub stores the surface. The agent can finish its reply.

When someone submits the form, the hub validates the gesture, saves it in
history and starts a new user turn in the same conversation. That turn can
arrive after the original reply has finished or the Mac has reconnected. The
user text has the action name, surface ID and collected fields, in this form.

```text
UI action "choose_bay" on surface <id>: {"bay":"Four"}
```

## Work within the limits

| Budget | Limit |
|---|---:|
| Surfaces per response | 1 |
| Compact UTF-8 JSON with fallback | 16,384 bytes |
| Component nodes, including the root | 64 |
| Component depth, counting the root as 1 | 12 |
| Entire action submission, including surface identifiers and values | 4,096 bytes |

Read the cause before trying again. For `ui_schema`, correct the reported
path and rule using the component lookup. For `ui_component` or `ui_property`,
replace the tag or remove the forbidden property. For `ui_bytes`, `ui_nodes`
or `ui_depth`, compare the observed value with its ceiling, then shorten the
data or flatten the tree. Submit the corrected document while the turn is
open. If the hub already accepted a surface, keep it and finish in text.
Use text if emission is unavailable or the turn capability has expired.
See the device opt-in and action receipt in the
[wire contract](../contracts/hub-v1.md#generated-chat-ui).

## Real Mac acceptance

Use a consented, idle Mac running the Orbit Pruebas build from this revision,
paired to an isolated hub with a real, tool-capable API, Claude Code or Codex agent.
Give the agent its own fixture configuration and credentials. Use the same
hub and Mac revisions for the test. See the separate test identity in the
[test bridge guide](testing/test-bridge.md).

1. In a new chat, ask the agent to read the contracts for `ki-card`,
   `ki-input` and `ki-button` with `ui_components` and use `emit_ui` for the
   Alder Depot form above. Ask it to repeat the selected value when the
   `choose_bay` action arrives. Enter the selected value only in the form.
2. Verify the form appears with the field named **Freight bay** and the
   button named **Use this bay**. Let the original reply finish. Reopen
   the conversation and check that the stored form still appears.
3. Use the keyboard to focus the field, type **Four** and activate **Use
   this bay** once. Check that the transcript gains one user action and
   that the same agent replies in that conversation with **Four**. Check
   the field and button names and focus order with VoiceOver.
4. In a fresh turn, ask for a direct text answer. Then ask for a form in
   another fresh turn and explicitly ask it to emit an invalid `ki-button`
   variant first, then repair it. Check that the tool refusal identifies the
   path and rule and the corrected form appears. If you also test a text-only
   client, verify that the original fallback explains how to answer.

Record the hub and app revisions, agent kind, outcome of each step and any
refusal code. Keep evidence scoped to the invented conversation and outside
the repository. The loopback tests use doubles for the vendor and the Mac;
this run checks the real provider, WKWebView, keyboard and VoiceOver.
