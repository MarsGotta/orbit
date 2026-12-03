import { setTimeout as delay } from "node:timers/promises";
import { HubError } from "./hub.mjs";
import { Journal } from "./journal.mjs";
import { TOOLS } from "./tools.mjs";

const closed = new Set(["turn_closed", "attempt_substituted", "conversation_unassigned"]);
const retryPoll = new Set(["orbit_hub_connection_lost", "orbit_hub_deadline", "poll_in_progress"]);
const toolNames = Object.keys(TOOLS);

class Attempt {
  constructor(mailbox, row) {
    this.hub = mailbox.hub;
    this.journal = mailbox.journal;
    this.event = row.event;
    this.turn = row.turn;
    this.conversation = row.conversation;
    this.claim = row.claim;
    this.active = false;
    this.stop = new AbortController();
    this.signal = AbortSignal.any([this.stop.signal, mailbox.signal]);
    this.sessionKey = `agent:main:orbit:direct:${this.conversation}`;
    this.path = `conversations/${this.conversation}/turns/${this.turn}`;
    this.decisions = new Map();
    this.sequence = 0;
  }

  output(body) {
    return this.hub.write(this.path + "/outputs", { ...body, grant: this.grant });
  }

  async progress({ text }) {
    if (!this.active || this.signal.aborted || this.progressExhausted ||
        typeof text !== "string" || text === this.preview) return;
    this.preview = text;
    try {
      await this.output({ type: "text.progress", seq: ++this.sequence, text });
    } catch (error) {
      if (error.message === "progress_limit") this.progressExhausted = true;
      else if (!["text_too_large", "too_large", "turn_cancelled", "turn_closed"].includes(error.message)) throw error;
    }
  }

  receiveDecision(event) {
    const id = event.data.request_id;
    const pending = this.decisions.get(id);
    if (typeof pending === "function") pending(event);
    else this.decisions.set(id, event);
  }

  async ask(question, choices) {
    const { request_id } = await this.output({ type: "clarification.request", question, choices });
    this.signal.throwIfAborted();
    const seen = this.decisions.get(request_id);
    const decision = seen ?? await new Promise((resolve, reject) => {
      const aborted = () => reject(this.signal.reason);
      this.signal.addEventListener("abort", aborted, { once: true });
      this.decisions.set(request_id, (event) => {
        this.signal.removeEventListener("abort", aborted);
        resolve(event);
      });
    });
    this.decisions.delete(request_id);
    this.signal.throwIfAborted();
    this.journal.recordCallback(this.event, "decision:" + decision.event_id);
    const answer = { answer: decision.data.answer };
    await this.output({ type: "interaction.receipt", request_id, applied: true });
    return answer;
  }

  async finish(status, cause) {
    try {
      await this.output({ type: "turn.finished", status, cause });
    } catch (error) {
      if (error.message !== "turn_cancelled") throw error;
      await this.output({ type: "turn.finished", status: "cancelled" });
    }
    this.journal.remove(this.event);
  }
}

export class Mailbox {
  constructor(hub, runtime, ctx, live) {
    this.hub = hub;
    this.runtime = runtime;
    this.ctx = ctx;
    this.live = live;
    this.attempts = new Map();
    this.shutdown = new AbortController();
    this.signal = AbortSignal.any([ctx.abortSignal, this.shutdown.signal]);
  }

  async run() {
    const signal = this.signal;
    const { installation_id } = await this.hub.request("me", { signal });
    this.journal = new Journal(this.runtime.state.resolveStateDir(), installation_id);
    try {
      for (const row of this.journal.pending()) {
        // A crash between claim and dispatch can hide the event from the mailbox.
        // Settle the interrupted attempt without replaying model or tool work.
        await this.start(row, null);
      }
      let cursor;
      while (!signal.aborted) {
        try {
          const page = await this.hub.poll(cursor, signal);
          for (const event of page.events) this.accept(event);
          cursor = page.cursor;
        } catch (error) {
          if (signal.aborted) break;
          if (error.message === "cursor_expired") cursor = undefined;
          else if (retryPoll.has(error.message)) {
            // One poll per second while the interrupted five-second wait drains.
            await delay(1000, undefined, { signal }).catch(() => {});
          } else throw error;
        }
      }
    } finally {
      this.shutdown.abort();
      await Promise.allSettled([...this.attempts.values()].map(({ task }) => task));
      this.journal.db.close();
    }
  }

  accept(event) {
    const { type, conversation_id, turn_id, event_id } = event;
    const existing = this.attempts.get(turn_id);
    if (type === "message.received" || type === "ui.action") {
      if (!existing) this.start(this.journal.prepare(event_id, conversation_id, turn_id), event);
    } else if (existing?.conversation === conversation_id) {
      if (type === "turn.cancel_requested") existing.stop.abort();
      if (type === "clarification.responded" && existing.active) existing.receiveDecision(event);
    }
  }

  start(row, event) {
    const attempt = new Attempt(this, row);
    this.attempts.set(row.turn, attempt);
    attempt.task = this.execute(attempt, event, row.running).catch((error) => {
      if (closed.has(error.message)) attempt.journal.remove(attempt.event);
      else this.ctx.log?.warn(`Orbit turn: ${error instanceof HubError ? error.message : "connector_failed"}`);
    }).finally(() => {
      attempt.active = false;
      this.live.delete(row.event);
      this.attempts.delete(row.turn);
    });
    return attempt.task;
  }

  async execute(attempt, event, started) {
    const { grant } = await this.hub.write(attempt.path + "/claim", {}, attempt.claim);
    attempt.grant = grant;
    if (attempt.stop.signal.aborted) return attempt.finish("cancelled");
    if (started) return attempt.finish("uncertain", "connector_interrupted");
    if (!event || attempt.signal.aborted) {
      return attempt.finish("failed", "connector_interrupted_before_dispatch");
    }

    this.journal.markRunning(attempt.event);
    attempt.active = true;
    this.live.set(attempt.event, attempt);
    let reply;
    try {
      reply = await this.reply(attempt, event);
    } catch {
      reply = { meta: { error: true } };
    } finally {
      attempt.active = false;
    }
    if (attempt.stop.signal.aborted) return attempt.finish("cancelled");
    if (attempt.signal.aborted) return attempt.finish("uncertain", "connector_interrupted");
    if (reply.meta?.error || reply.meta?.aborted || reply.payloads?.some(({ isError }) => isError)) {
      return attempt.finish("failed", "openclaw_execution_failed");
    }
    const text = (reply.payloads ?? []).filter(({ isReasoning, isCommentary }) =>
      !isReasoning && !isCommentary).map((part) => part.text).filter(Boolean).join("\n\n");
    if (text.trim()) {
      try {
        await attempt.output({ type: "message", text });
      } catch (error) {
        if (error.message === "turn_cancelled") return attempt.finish("cancelled");
        if (["text_too_large", "too_large"].includes(error.message)) {
          return attempt.finish("failed", error.message);
        }
        throw error;
      }
    }
    return attempt.finish("completed");
  }

  reply(attempt, event) {
    const cfg = this.ctx.cfg;
    const agent = this.runtime.agent;
    const { action, values, text } = event.data;
    const prompt = event.type === "ui.action" ? "Orbit interface action: " + JSON.stringify({ action, values }) : text;
    return agent.runEmbeddedAgent({
      config: cfg,
      agentId: "main",
      sessionId: attempt.conversation,
      sessionKey: attempt.sessionKey,
      runId: attempt.event,
      workspaceDir: agent.resolveAgentWorkspaceDir(cfg, "main"),
      timeoutMs: agent.resolveAgentTimeoutMs({ cfg }),
      messageChannel: "orbit",
      agentAccountId: "default",
      trigger: "user",
      toolBindings: { orbit: attempt.event },
      toolsAllow: toolNames,
      runtimePluginToolGrant: { pluginId: "orbit", toolNames },
      abortSignal: attempt.signal,
      onPartialReply: (payload) => attempt.progress(payload),
      extraSystemPrompt:
        event.orbit_context?.version === 1 && typeof event.orbit_context.system_prompt === "string"
          ? event.orbit_context.system_prompt || undefined
          : undefined,
      prompt,
    });
  }
}
