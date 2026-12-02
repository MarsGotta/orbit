/**
 * Where the Assistant is: the open conversation (`#/assistant`, or
 * `#/assistant/c/<id>` once it has one), «¿Con quién quieres hablar?»
 * (`#/assistant/new`), «Añadir un asistente» over the view
 * (`#/assistant/add`), an assistant's own conversation
 * (`#/assistant/<agent>`) and its settings (`#/assistant/<agent>/settings`).
 * `new`, `add` and `c` are not agent ids: the hub makes `codex-…` and
 * `claude-…` ones, and a configuration that named one so would only lose
 * its own route.
 */
export type AssistantRoute =
  | { screen: "conversation"; sessionId?: string }
  | { screen: "new" }
  | { screen: "add" }
  | { screen: "agent"; agentId: string }
  | { screen: "settings"; agentId: string };

export function assistantHash(route: AssistantRoute): string {
  switch (route.screen) {
    case "conversation":
      return route.sessionId === undefined
        ? "#/assistant"
        : `#/assistant/c/${encodeURIComponent(route.sessionId)}`;
    case "new":
      return "#/assistant/new";
    case "add":
      return "#/assistant/add";
    case "agent":
      return `#/assistant/${encodeURIComponent(route.agentId)}`;
    case "settings":
      return `#/assistant/${encodeURIComponent(route.agentId)}/settings`;
  }
}
