"""A minimal agents-v1 consumer, with the Python standard library only."""

import argparse
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

# The API limits the answer, including the added echo prefix.
TEXT_CHARS = 32_000


class Refusal(Exception):
    def __init__(self, status, code):
        super().__init__(f"Agent request refused ({status}): {code}")
        self.status, self.code = status, code


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class EchoAgent:
    def __init__(self, url, token):
        server = urlsplit(url)
        if server.scheme != "https" and not (
            server.scheme == "http" and server.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("Use HTTPS, or the contract kit's loopback HTTP")
        if server.username or server.password or server.query or server.fragment:
            raise ValueError("Supply the hub URL without credentials, query or fragment")
        self.base = url.rstrip("/") + "/v1/agents"
        self.token = token
        self.cursor = None
        self.http = build_opener(NoRedirect)

    def request(self, path, body=None, key=None, timeout=10):
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json"
            headers["Idempotency-Key"] = key
        try:
            with self.http.open(
                Request(self.base + path, data=data, headers=headers), timeout=timeout
            ) as response:
                return json.load(response)
        except HTTPError as error:
            with error:
                try:
                    code = json.load(error).get("code", "unknown_refusal")
                except (ValueError, AttributeError):
                    code = "unknown_refusal"
                raise Refusal(error.code, code) from None

    def step(self, wait=20):
        query = {"wait": wait}
        if self.cursor is not None:
            query["after"] = self.cursor
        page = self.request("/events?" + urlencode(query), timeout=wait + 5)
        answered = 0
        for event in page["events"]:
            if event["type"] in {"message.received", "ui.action"}:
                answered += self.answer(event)
        self.cursor = page["cursor"]
        return answered

    def answer(self, event):
        path = f"/conversations/{event['conversation_id']}/turns/{event['turn_id']}"
        try:
            # A new claim key never recovers another process's attempt.
            grant = self.request(path + "/claim", {}, str(uuid4()))["grant"]
        except Refusal as error:
            if error.code in {"turn_cancelled", "turn_closed", "attempt_substituted"}:
                return 0
            raise
        data = event["data"]
        user_input = data["action"] if event["type"] == "ui.action" else data["text"]
        context = event.get("orbit_context")
        system_prompt = ""
        if isinstance(context, dict) and context.get("version") == 1:
            prompt = context.get("system_prompt")
            if isinstance(prompt, str):
                system_prompt = prompt
        text = self.reply(user_input, system_prompt=system_prompt)
        try:
            for output in (
                {"type": "text.progress", "seq": 1, "text": text},
                {"type": "message", "text": text},
                {"type": "turn.finished", "status": "completed"},
            ):
                self.request(path + "/outputs", {"grant": grant, **output}, str(uuid4()))
        except Refusal as error:
            if error.code != "turn_cancelled":
                raise
            self.request(
                path + "/outputs",
                {
                    "grant": grant,
                    "type": "turn.finished",
                    "status": "cancelled",
                },
                str(uuid4()),
            )
        return 1

    def reply(self, text: str, *, system_prompt: str) -> str:
        # The echo needs no model. A model-backed consumer can use
        # system_prompt in its system context for this input.
        return ("Echo: " + text)[:TEXT_CHARS]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hub")
    args = parser.parse_args()
    token = os.environ.get("ORBIT_AGENT_TOKEN")
    if not token:
        parser.exit(1, "Set ORBIT_AGENT_TOKEN to the installation credential.\n")
    agent = EchoAgent(args.hub, token)
    try:
        while True:
            try:
                agent.step()
            except Refusal as error:
                if error.code != "cursor_expired":
                    raise
                agent.cursor = None
    except (Refusal, TimeoutError, URLError) as error:
        # Upon uncertain delivery, exit. A restart can fetch unclaimed work
        # only; this example does not automatically retry claimed work.
        parser.exit(1, f"{error if isinstance(error, Refusal) else 'Hub connection lost'}\n")
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
