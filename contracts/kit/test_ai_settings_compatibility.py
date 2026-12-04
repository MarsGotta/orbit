"""Read the AI settings contract over HTTP after restarting a seeded hub."""

import json
import shlex
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

pytest_plugins = ("kit_hub",)
KEY = "synthetic-kit-anthropic-key"
MODEL = "claude-fixture-haiku"
ENDPOINT = "https://api.anthropic.com/v1"

# Seed by saving through a real hub's routes with a loopback catalogue.
# Keep the canonical URL in storage so the configured kit hub can read it.
SEED_HUB = """
from orbit_hub.ai import routes
from orbit_hub.cli import main

discover = routes.discover

async def local_catalogue(provider, key):
    return await discover(provider.model_copy(update={"base_url": %r}), key)

routes.discover = local_catalogue
main()
"""


class Catalog(BaseHTTPRequestHandler):
    def do_GET(self):
        if urlsplit(self.path).path != "/v1/models":
            self.send_error(404)
            return
        if self.headers.get("anthropic-version") != "2023-06-01":
            self.send_error(400)
            return
        if self.headers.get("authorization") != f"Bearer {KEY}":
            self.send_error(401)
            return
        body = json.dumps(
            {
                "data": [
                    {
                        "id": MODEL,
                        "type": "model",
                        "capabilities": {"structured_outputs": {"supported": True}},
                    }
                ],
                "has_more": False,
                "first_id": MODEL,
                "last_id": MODEL,
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_arguments):
        pass


def test_mac_0171_can_read_settings_with_a_saved_anthropic_provider(tmp_path, monkeypatch):
    from kit_hub import (
        GOLDEN,
        _service,
        device_client,
        pair_device,
        prepare,
        read_test_key,
        run,
        serving,
    )

    config = prepare(tmp_path / "hub", read_test_key(), GOLDEN)
    with _service(Catalog, "") as url, monkeypatch.context() as seed:
        command = [sys.executable, "-c", SEED_HUB % (url + "/v1")]
        seed.setenv("ORBIT_KIT_HUB", shlex.join(command))
        code = run(config, "pair-code").strip()
        with serving(config) as hub:
            paired = pair_device(hub, code, "Fixture Mac")
            with device_client(hub, paired["token"]) as http:
                saved = http.put(
                    "/v1/settings/ai/providers/anthropic",
                    json={
                        "name": "Anthropic",
                        "kind": "anthropic",
                        "base_url": ENDPOINT,
                        "api_key": KEY,
                    },
                )
                assert saved.status_code == 200, saved.text
                selected = http.put(
                    "/v1/settings/ai/functions/meeting_notes",
                    json={"provider_id": "anthropic", "model": MODEL},
                )
                assert selected.status_code == 200, selected.text
    # The provider is read from the encrypted registry with the fake offline.
    with serving(config) as hub, device_client(hub, paired["token"]) as http:
        response = http.get("/v1/settings/ai")
        assert response.status_code == 200, response.text
    assert KEY not in response.text

    document = response.json()
    provider = next(row for row in document["providers"] if row["id"] == "anthropic")
    # Mac 0.17.1 treats kind and capabilities as strings. This is the provider
    # record it consumes, alongside the hub's existing providers and choices.
    assert provider == {
        "id": "anthropic",
        "name": "Anthropic",
        "kind": "anthropic",
        "base_url": ENDPOINT,
        "key_configured": True,
        "models": [{"id": MODEL, "capabilities": ["text"]}],
    }
    assert any(row["id"] == "hub" for row in document["providers"])
    notes = next(row for row in document["functions"] if row["id"] == "meeting_notes")
    assert (notes["provider_id"], notes["model"], notes["capability"]) == (
        "anthropic",
        MODEL,
        "text",
    )
    assert "Anthropic" in notes["privacy"]
    # Preserve the actual response for a run with the released Mac decoder.
    (tmp_path / "ai-settings-response.json").write_bytes(response.content)
