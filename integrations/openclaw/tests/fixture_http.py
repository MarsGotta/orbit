"""Loopback HTTP fixtures for the real OpenClaw acceptance run."""

import json
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from kit_hub import GENUI_SPEC, TURN_SECONDS

FIRST = "Birch first"
PARALLEL = "Cedar parallel"
STOP = "Alder stop"
DRAFT = "Checking the Alder Workshop."
BIRCH = "Birch Workshop meets in bay four."
CEDAR = "Cedar Workshop meets in bay six."
CLICKED = "Ada Vale chose bay four."
FALLBACK = "Use bay four."
CLEARED = "Finish scheduling the Birch Workshop."
CLEARED_REPLY = "The schedule is complete."
MODEL = "fixture-orbit"


def plan(user, earlier):
    if FIRST in user:
        return BIRCH, [
            ("orbit_tool", {"name": "orbit_windows", "arguments": {"fixture_retain": True}}),
            ("orbit_publish_ui", {"spec": GENUI_SPEC, "fallback": FALLBACK}),
        ]
    if PARALLEL in user:
        return CEDAR, [("orbit_tool", {"name": "orbit_windows", "arguments": {}})]
    if "Orbit interface action:" in user:
        assert "reserve" in user
        context = json.dumps(earlier)
        assert FIRST in context and PARALLEL not in context
        return CLICKED, [
            ("orbit_tool", {"name": "orbit_windows", "arguments": {"fixture_late": True}}),
            ("orbit_ask", {"question": "Which bay?", "choices": ["Bay four", "Bay six"]}),
        ]
    if CLEARED in user:
        assert FIRST in json.dumps(earlier)
        return CLEARED_REPLY, []
    raise AssertionError("Unexpected model request")


class QuietHTTP(BaseHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass

    def json_body(self):
        return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

    def respond(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(body)


class LoopbackServer(ThreadingHTTPServer):
    # Join request handlers before the hub's HTTP client and temporary state close.
    daemon_threads = False


class AgentProxy(QuietHTTP):
    """Record the real connector's wire envelopes without writing secrets."""

    def do_GET(self):
        self.forward()

    def do_POST(self):
        self.forward(self.json_body())

    def forward(self, body=None):
        assert self.path.startswith("/v1/agents/")
        auth = {"Authorization": self.headers["Authorization"]}
        if self.headers.get("Idempotency-Key"):
            auth["Idempotency-Key"] = self.headers["Idempotency-Key"]
        response = self.server.client.request(self.command, self.path, headers=auth, json=body)
        self.server.calls.append((self.path, body, response.json()))
        if self.path.startswith("/v1/agents/events?"):
            self.server.polling.set()
        with suppress(BrokenPipeError, ConnectionResetError):
            self.respond(response.status_code, "application/json", response.content)


class Model(QuietHTTP):
    def do_POST(self):
        request = self.json_body()
        self.server.requests.append((request, dict(self.headers)))
        assert self.path == "/v1/chat/completions", self.path
        assert {row["function"]["name"] for row in request["tools"]} == {
            "orbit_tool",
            "orbit_publish_ui",
            "orbit_ask",
        }
        messages = request["messages"]
        user_index = max(i for i, row in enumerate(messages) if row["role"] == "user")
        user = json.dumps(messages[user_index]["content"])
        results = [row for row in messages[user_index + 1 :] if row["role"] == "tool"]
        if STOP in user:
            self.hold_after_preview()
            return
        if (FIRST in user or PARALLEL in user) and not results:
            self.server.concurrent.wait(TURN_SECONDS)
        answer, calls = plan(user, messages[:user_index])
        self.start_stream()
        if len(results) < len(calls):
            name, args = calls[len(results)]
            tool = {"name": name, "arguments": json.dumps(args)}
            self.chunk(
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": f"call_{len(results)}",
                            "type": "function",
                            "function": tool,
                        }
                    ],
                }
            )
            self.chunk({}, "tool_calls")
        else:
            self.chunk({"role": "assistant", "content": answer})
            self.chunk({}, "stop")
        self.wfile.write(b"data: [DONE]\n\n")

    def start_stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

    def chunk(self, delta, finish=None):
        frame = {
            "id": "fixture",
            "model": MODEL,
            "object": "chat.completion.chunk",
            "created": 1764720000,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        self.wfile.write(("data: " + json.dumps(frame) + "\n\n").encode())
        self.wfile.flush()

    def hold_after_preview(self):
        self.start_stream()
        self.chunk({"role": "assistant", "content": DRAFT})
        assert self.server.release_stop.wait(TURN_SECONDS), (
            "Stop did not settle with the model held"
        )
        with suppress(BrokenPipeError, ConnectionResetError):
            self.chunk({"content": "Late response after Stop."})
            self.chunk({}, "stop")
            self.wfile.write(b"data: [DONE]\n\n")


@contextmanager
def service(handler, **attributes):
    with LoopbackServer(("127.0.0.1", 0), handler) as server:
        vars(server).update(attributes)
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()
