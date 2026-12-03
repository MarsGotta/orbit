import { randomUUID } from "node:crypto";

// Five seconds releases a replaced gateway's only waiting poll promptly. Ten
// covers that poll plus transport overhead. Device tools get thirty for Mac replies.
const POLL_SECONDS = 5;
const REQUEST_MS = 10000;
const TOOL_MS = 30000;

export class HubError extends Error {
  constructor(code, facts = {}) {
    super(code);
    this.facts = facts;
  }
}

function origin(value) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new HubError("orbit_hub_url_invalid");
  }
  const local = ["127.0.0.1", "[::1]", "localhost"].includes(url.hostname);
  if (!(url.protocol === "https:" || (local && url.protocol === "http:")) ||
      url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
    throw new HubError("orbit_hub_url_invalid");
  }
  return url.origin;
}

export class Hub {
  #origin;
  #credential;

  constructor(url, credential) {
    this.#origin = origin(url);
    if (!credential || !/^[\x21-\x7e]+$/.test(credential)) {
      throw new HubError("orbit_agent_token_invalid");
    }
    this.#credential = credential;
  }

  async request(path, { body, key, signal, timeout = REQUEST_MS } = {}) {
    const deadline = AbortSignal.timeout(timeout);
    let response, data;
    try {
      response = await fetch(this.#origin + "/v1/agents/" + path, {
        method: body === undefined ? "GET" : "POST",
        redirect: "error",
        headers: {
          Authorization: "Bearer " + this.#credential,
          ...(body === undefined ? {} : { "Content-Type": "application/json" }),
          ...(key ? { "Idempotency-Key": key } : {}),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: signal ? AbortSignal.any([signal, deadline]) : deadline,
      });
      data = await response.json();
    } catch (error) {
      if (error instanceof SyntaxError) throw new HubError("invalid_hub_response");
      throw new HubError(deadline.aborted ? "orbit_hub_deadline" : "orbit_hub_connection_lost");
    }
    if (response.ok && data && typeof data === "object") return data;
    const code = /^[a-z][a-z0-9_]{0,63}$/.test(data?.code) ? data.code : "invalid_hub_response";
    const facts = Object.fromEntries(Object.entries(data?.refusal ?? {}).filter(
      ([name, value]) => typeof value === "number" ||
        (["permission", "group", "state"].includes(name) && typeof value === "string"),
    ));
    throw new HubError(code, { ...facts, status: response.status });
  }

  async write(path, body, key = randomUUID()) {
    // A replay of this exact key and body recovers a lost protocol receipt.
    try {
      return await this.request(path, { body, key });
    } catch (error) {
      if (!["orbit_hub_connection_lost", "orbit_hub_deadline"].includes(error.message)) throw error;
      return this.request(path, { body, key });
    }
  }

  poll(cursor, signal) {
    const params = new URLSearchParams({ wait: String(POLL_SECONDS) });
    if (cursor) params.set("after", cursor);
    return this.request("events?" + params, { signal });
  }

  async tool(name, attempt, args, key) {
    if (!/^[a-z][a-z0-9_]*$/.test(name)) throw new HubError("orbit_tool_name_invalid");
    try {
      return await this.request("tools/" + name, {
        body: {
          conversation_id: attempt.conversation, turn_id: attempt.turn,
          grant: attempt.grant, arguments: args,
        },
        key, signal: attempt.signal, timeout: TOOL_MS,
      });
    } catch (error) {
      if (key && ["orbit_hub_connection_lost", "orbit_hub_deadline"].includes(error.message)) {
        throw new HubError("orbit_action_outcome_unknown");
      }
      throw error;
    }
  }
}
