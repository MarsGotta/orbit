import { HubError } from "./hub.mjs";

const object = { type: "object", additionalProperties: true };

export const TOOLS = {
  orbit_tool: {
    description: "List authorized Orbit tools and their input schemas, or invoke one by name with its arguments.",
    properties: { name: { type: "string" }, arguments: object },
  },
  orbit_publish_ui: {
    description: "Publish a Kimen v1 surface for this reply. Pass the chat surface document with version, root and actions.",
    properties: { spec: object, fallback: { type: "string" } },
    required: ["spec"],
  },
  orbit_ask: {
    description: "Ask the person a question on an Orbit card and wait for their answer.",
    properties: {
      question: { type: "string" },
      choices: { type: "array", items: { type: "string" } },
    },
    required: ["question"],
  },
};

function result(value) {
  return { content: [{ type: "text", text: JSON.stringify(value) }] };
}

export function registerTools(api, live) {
  for (const [name, definition] of Object.entries(TOOLS)) {
    api.registerTool((context) => {
      const attempt = live.get(context.toolBindings?.orbit);
      if (!attempt || attempt.sessionKey !== context.sessionKey || !attempt.active) return null;
      return {
        name, label: name, description: definition.description,
        parameters: {
          type: "object", additionalProperties: false,
          properties: definition.properties, required: definition.required ?? [],
        },
        async execute(callId, args) {
          if (!attempt.active || attempt.signal.aborted || live.get(attempt.event) !== attempt) {
            return result({ code: "orbit_input_context_required" });
          }
          try {
            return await invoke(name, attempt, callId, args);
          } catch (error) {
            if (!(error instanceof HubError)) throw error;
            return result({ code: error.message, ...error.facts });
          }
        },
      };
    }, { name });
  }
}

async function invoke(name, attempt, callId, args) {
  if (name === "orbit_publish_ui") {
    return result(await attempt.output({ type: "ui.publish", spec: args.spec, fallback: args.fallback }));
  }
  if (name === "orbit_ask") return result(await attempt.ask(args.question, args.choices));
  if (!args.name) return result(await attempt.hub.request("tools", { signal: attempt.signal }));
  const key = args.name === "orbit_perform_action"
    ? attempt.journal.recordCallback(attempt.event, "effect:" + callId) : undefined;
  const reply = await attempt.hub.tool(args.name, attempt, args.arguments ?? {}, key);
  // OpenClaw tool output accepts text and inline images. Preserve the MCP
  // error/structured result as text when the hub supplies it.
  const content = (reply.content ?? []).filter(({ type }) => type === "text" || type === "image");
  if (reply.isError || reply.structuredContent || !content.length) {
    content.push(...result({ isError: reply.isError ?? false, data: reply.structuredContent }).content);
  }
  return { content };
}
