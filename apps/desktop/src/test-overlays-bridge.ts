import bridgeSource from "../src-tauri/src/test_bridge/dom.js?raw";

type BridgeReply = {
  ok: boolean;
  tree_markdown?: string;
  elements?: { ax_role: string; name: string; role: string; text: string; checked?: boolean }[];
};

const bridge = new Function("request", `const run = ${bridgeSource}; return run(request);`) as (
  request: Record<string, unknown>,
) => BridgeReply;

export function runBridge(request: Record<string, unknown>) {
  return bridge({ deadline: Infinity, max_reply_bytes: Infinity, ...request });
}
