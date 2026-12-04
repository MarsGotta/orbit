import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

const entry = new URL("../orbit/index.mjs", import.meta.url);

function event(type, conversation = randomUUID(), turn = randomUUID(), data = {}) {
  return { type, conversation_id: conversation, turn_id: turn, data, event_id: randomUUID() };
}

function signal() {
  const { promise, resolve } = Promise.withResolvers();
  return { promise, resolve };
}

async function hubFixture(token, options) {
  const writes = [];
  const claims = [];
  const mailbox = [];
  const changed = new EventTarget();
  let after = 0;
  const server = createServer(async (req, res) => {
    assert.equal(req.headers.authorization, "Bearer " + token);
    const path = new URL(req.url, "http://127.0.0.1").pathname;
    const respond = (data) => {
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify(data));
    };
    if (path.endsWith("/me")) return respond({ installation_id: "fixture" });
    if (path.endsWith("/events")) {
      const wake = () => {
        changed.removeEventListener("mail", wake);
        if (!res.destroyed) respond({ cursor: String(mailbox.length), events: mailbox.slice(after) });
        after = mailbox.length;
      };
      if (after < mailbox.length) return wake();
      changed.addEventListener("mail", wake);
      return res.on("close", () => changed.removeEventListener("mail", wake));
    }
    const parts = path.split("/");
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = JSON.parse(Buffer.concat(chunks).toString());
    if (path.endsWith("/claim")) {
      const grant = "synthetic-grant-" + parts[6];
      claims.push({ turn: parts[6], key: req.headers["idempotency-key"], grant });
      if (options.dropClaim && claims.length === 1) return res.destroy();
      return respond({ grant });
    }
    writes.push({ path, body });
    respond(path.endsWith("/orbit_windows") ? { content: [{ type: "text", text: "Seed tray" }] }
      : { request_id: "fixture-question" });
    changed.dispatchEvent(new Event("write"));
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const push = (...events) => {
    mailbox.push(...events);
    changed.dispatchEvent(new Event("mail"));
  };
  const waitWrite = (predicate) => new Promise((resolve) => {
    const find = () => {
      const match = writes.find(predicate);
      if (match) {
        changed.removeEventListener("write", find);
        resolve(match);
      }
    };
    changed.addEventListener("write", find);
    find();
  });
  return { server, push, waitWrite, claims, writes };
}

async function fixture(t, run, options = {}) {
  assert.ok(existsSync(entry), "OpenClaw has no Orbit channel entry to register");
  const { default: plugin } = await import(entry);
  const state = mkdtempSync(join(tmpdir(), "orbit-channel-"));
  const token = "synthetic-agent-" + randomUUID();
  const { server, ...hub } = await hubFixture(token, options);
  const abort = new AbortController();
  t.after(async () => {
    abort.abort();
    server.closeAllConnections();
    server.close();
    try {
      await gateway;
    } finally {
      rmSync(state, { recursive: true, force: true });
    }
  });
  const tools = new Map();
  let channel;
  const runtime = {
    state: { resolveStateDir: () => state },
    agent: {
      resolveAgentTimeoutMs: () => 60000,
      resolveAgentWorkspaceDir: () => state,
      runEmbeddedAgent: (params) => {
        assert.doesNotMatch(JSON.stringify(params), /synthetic-(agent|grant)-/);
        const bindings = { toolBindings: params.toolBindings, sessionKey: params.sessionKey };
        const toolsForRun = new Map([...tools].map(([name, factory]) => {
          assert.equal(factory({ ...bindings, sessionKey: "wrong-chat" }), null);
          return [name, factory(bindings)];
        }));
        return run(params, toolsForRun);
      },
    },
  };
  plugin.register({
    registrationMode: "full",
    runtime,
    registerChannel: ({ plugin }) => { channel = plugin; },
    registerTool: (factory, { name }) => tools.set(name, factory),
  });
  const cfg = { channels: { orbit: { enabled: true } } };
  const ctx = {
    cfg, accountId: "default", abortSignal: abort.signal, log: { warn() {}, error() {} },
    account: channel.config.resolveAccount(cfg, "default"),
  };
  const oldURL = process.env.ORBIT_HUB_URL;
  const oldToken = process.env.ORBIT_AGENT_TOKEN;
  process.env.ORBIT_HUB_URL = "http://127.0.0.1:" + server.address().port;
  process.env.ORBIT_AGENT_TOKEN = token;
  const gateway = channel.gateway.startAccount(ctx);
  t.after(() => {
    for (const [name, value] of [["ORBIT_HUB_URL", oldURL], ["ORBIT_AGENT_TOKEN", oldToken]]) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  });
  return hub;
}

const answer = (text) => ({ payloads: [{ text }], meta: {} });
const call = (tools, name, args) => tools.get(name).execute("fixture-call", args);
const outputFor = (item, kind) => (write) =>
  write.path.endsWith(`/${item.conversation_id}/turns/${item.turn_id}/outputs`) && write.body.type === kind;

test("concurrent conversations, click, human answer and retained callback", { timeout: 8000 }, async (t) => {
  const first = event("message.received", undefined, undefined, { text: "Birch workshop" });
  const second = event("message.received", undefined, undefined, { text: "Cedar workshop" });
  const click = event("ui.action", first.conversation_id, undefined, { action: "reserve", values: { bay: 4 } });
  const both = signal();
  let arrived = 0;
  let late;
  const hub = await fixture(t, async (params, tools) => {
    if (params.prompt.includes("reserve")) {
      assert.match(params.prompt, /bay.*4/);
      const refused = await late();
      assert.match(JSON.stringify(refused), /orbit_input_context_required/);
      const result = await call(tools, "orbit_ask", { question: "Which bay?" });
      assert.match(JSON.stringify(result), /Bay four/);
      return answer("Reserved");
    }
    const read = () => call(tools, "orbit_tool", { name: "orbit_windows", arguments: {} });
    if (++arrived === 2) both.resolve();
    await both.promise;
    await params.onPartialReply({ text: params.prompt + " progress" });
    assert.match(JSON.stringify(await read()), /Seed tray/);
    if (params.prompt === first.data.text) {
      late = read;
      await call(tools, "orbit_publish_ui", { spec: { version: 1 }, fallback: "Reserve" });
    }
    return answer(params.prompt + " done");
  });
  hub.push(first, second);
  for (const item of [first, second]) {
    const done = await hub.waitWrite(outputFor(item, "turn.finished"));
    assert.equal(done.body.status, "completed");
    assert.equal((await hub.waitWrite(outputFor(item, "text.progress"))).body.text, item.data.text + " progress");
    assert.equal((await hub.waitWrite(outputFor(item, "message"))).body.text, item.data.text + " done");
  }
  assert.equal((await hub.waitWrite(outputFor(first, "ui.publish"))).body.fallback, "Reserve");
  hub.push(click);
  const next = await hub.waitWrite((write) =>
    outputFor(click, "clarification.request")(write) || outputFor(click, "turn.finished")(write));
  assert.equal(next.body.type, "clarification.request");
  hub.push(event("clarification.responded", second.conversation_id, click.turn_id,
    { request_id: "fixture-question", question_id: null, answer: "Wrong chat" }));
  hub.push(event("clarification.responded", click.conversation_id, click.turn_id,
    { request_id: "fixture-question", question_id: null, answer: "Bay four" }));
  const receipt = await hub.waitWrite(outputFor(click, "interaction.receipt"));
  assert.deepEqual({ ...receipt.body, grant: undefined },
    { type: "interaction.receipt", request_id: "fixture-question", applied: true, grant: undefined });
  assert.equal((await hub.waitWrite(outputFor(click, "message"))).body.text, "Reserved");
  const calls = hub.writes.filter(({ path }) => path.endsWith("/orbit_windows"));
  assert.equal(calls.length, 2);
  for (const item of [first, second]) {
    assert.deepEqual(calls.find(({ body }) => body.turn_id === item.turn_id).body, {
      conversation_id: item.conversation_id, turn_id: item.turn_id,
      grant: "synthetic-grant-" + item.turn_id, arguments: {},
    });
  }
});

test("replays a lost claim response and suppresses callbacks after Stop", { timeout: 8000 }, async (t) => {
  const input = event("message.received", undefined, undefined, { text: "Alder workshop" });
  const settled = signal();
  let runs = 0;
  const hub = await fixture(t, async (params, tools) => {
    runs++;
    await params.onPartialReply({ text: "Checking Alder" });
    await new Promise((resolve) => params.abortSignal.addEventListener("abort", resolve, { once: true }));
    await params.onPartialReply({ text: "Late draft" });
    assert.match(JSON.stringify(await call(tools, "orbit_tool", { name: "orbit_windows" })),
      /orbit_input_context_required/);
    settled.resolve();
    return answer("Late final");
  }, { dropClaim: true });
  hub.push(input);
  await hub.waitWrite(outputFor(input, "text.progress"));
  hub.push(event("turn.cancel_requested", input.conversation_id, input.turn_id));
  await settled.promise;
  assert.equal((await hub.waitWrite(outputFor(input, "turn.finished"))).body.status, "cancelled");
  assert.equal(runs, 1);
  assert.equal(hub.claims.length, 2);
  assert.match(hub.claims[0].key, /^[0-9a-f-]{36}$/);
  assert.deepEqual(hub.claims[0], hub.claims[1]);
  assert.deepEqual(hub.writes.map(({ body }) => body.type), ["text.progress", "turn.finished"]);
});

test("uses each turn's system context without putting it in the prompt", { timeout: 8000 }, async (t) => {
  const first = event("message.received", undefined, undefined, { text: "Open the workshop." });
  const click = event("ui.action", first.conversation_id, undefined, {
    action: "reserve",
    values: { reservation: "000000f6-0000-4000-8000-000000000003" },
  });
  const last = event("message.received", first.conversation_id, undefined, { text: "Close the workshop." });
  first.orbit_context = { version: 1, system_prompt: "orbitzq-alder-style" };
  click.orbit_context = { version: 1, system_prompt: "orbitzq-birch-style" };
  last.orbit_context = { version: 1, system_prompt: "" };
  const expected = new Map([[first.event_id, "orbitzq-alder-style"], [click.event_id, "orbitzq-birch-style"]]);
  const hub = await fixture(t, (params) => {
    assert.equal(params.extraSystemPrompt, expected.get(params.runId));
    assert.doesNotMatch(params.prompt, /orbitzq-/);
    return answer("Done");
  });
  for (const item of [first, click, last]) {
    hub.push(item);
    const result = await hub.waitWrite(outputFor(item, "turn.finished"));
    assert.equal(result.body.status, "completed");
  }
});
