"""A kind the hub has never heard of works by its three answers alone.

`kiln` exists only here. Each example crosses one place that must ask the
kind's answers and not its name: were a place to compare names again, its
example fails. Names, paths and settings are invented.
"""

import json
from dataclasses import dataclass, replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import device
from fastapi.testclient import TestClient
from test_agent_kind_answers import FIRST, WITH_CONVERSATION, Listening

from orbit_hub.ai.defaults import describe
from orbit_hub.ai.registry import Registry
from orbit_hub.app import create_app
from orbit_hub.assistant.access import AgentAccess
from orbit_hub.assistant.agent_config import AgentConfigStore
from orbit_hub.assistant.agent_kinds import (
    KINDS,
    AgentConfiguration,
    AgentKind,
    stored_admin,
)
from orbit_hub.assistant.agents import Agent, Agents
from orbit_hub.assistant.backend import Instructions, Models
from orbit_hub.assistant.roster import Profile, Roster
from orbit_hub.assistant.workspaces import WorkspacePolicy
from orbit_hub.genui import UI_TOOL_NAMES
from orbit_hub.genui.turn import current_grant
from orbit_mcp.server import build_server


@dataclass(frozen=True)
class KilnSettings:
    base_url: str = "https://kiln.example/v1"
    model: str = "clay-1"
    provider: str = "openai"


class Kiln(Listening):
    """The kind's backend: what a vendor's tool and a hub model's agent expose."""

    def __init__(self, settings, agent):
        super().__init__()
        self.folder = settings.data_dir / "agents" / agent.id
        self.workspaces = WorkspacePolicy(settings, agent.id)
        self.observe = lambda fact, **values: None
        self.model_choice = None
        self.grants = []

    async def offered_models(self):
        return [{"id": "clay-1"}, {"id": "clay-2"}]

    def connection(self, device_id, device_name, on_event):
        connection = super().connection(device_id, device_name, on_event)
        prompt = connection.prompt

        async def granted(session_id, blocks):
            self.grants.append(current_grant.get())
            await prompt(session_id, blocks)

        connection.prompt = granted
        return connection


class Hub:
    """The whole hub with one `kiln` agent from `[[agents]]`, and its Mac."""

    def __init__(self, http, store, settings, backends, token):
        self.http, self.store, self.settings = http, store, settings
        self.backend, self.headers = backends[0], {"Authorization": "Bearer " + token}

    def ask(self, method, path, body=None):
        return self.http.request(method, path, headers=self.headers, json=body)

    def put(self, path, body):
        answer = self.ask("PUT", path, body)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def config(self):
        return self.ask("GET", "/v1/agents/ada/config").json()

    def listed(self):
        [agent] = self.ask("GET", "/v1/agents").json()["agents"]
        return agent

    def prefer(self, tone):
        self.put(
            "/v1/settings/conversation-preferences",
            {"language": "auto", "tone": tone, "about_you": ""},
        )

    def say(self, **params):
        turn = str(uuid4())
        with self.http.websocket_connect("wss://localhost/v1/ws", headers=self.headers) as ws:
            ws.send_json(
                {"v": 1, "id": turn, "method": "chat.send", "params": {"text": "Hola", **params}}
            )
            while (frame := ws.receive_json())["event"] != "chat.completed":
                assert frame["event"] != "error", frame
        return self.backend.take()


@pytest.fixture
def add_kind(environment, monkeypatch):
    """Registers `kiln` with the answers given and starts a hub on it."""
    settings, store, _ = environment
    opened = []

    def start(official_tool, models, instructions):
        backends = []

        def backend(hub_settings, agent, _instructions):
            backends.append(Kiln(hub_settings, agent))
            return backends[-1]

        monkeypatch.setitem(
            KINDS,
            "kiln",
            AgentKind(
                lambda keys: KilnSettings(**keys),
                backend,
                stored_admin,
                official_tool=official_tool,
                models=models,
                instructions=instructions,
            ),
        )
        configured = replace(settings, agents=({"id": "ada", "name": "Ada", "kind": "kiln"},))
        app = create_app(configured, store=store, now=lambda: 1001)
        http = TestClient(app, base_url="https://localhost")
        opened.append(http.__enter__())
        return Hub(http, store, configured, backends, device(store)["token"])

    yield start
    for http in opened:
        http.__exit__(None, None, None)


@pytest.fixture
def tool(add_kind):
    """`kiln` as a vendor's tool with its own models, told as a conversation opens."""
    return add_kind("Kiln", Models.TOOL, Instructions.ON_OPENING)


@pytest.fixture
def on_the_hub(add_kind):
    """`kiln` on one of the hub's models, told with each message."""
    return add_kind(None, Models.HUB, Instructions.WITH_EACH_MESSAGE)


def test_a_kind_is_not_built_without_its_three_answers():
    hermes = KINDS["hermes"]
    with pytest.raises(TypeError, match="official_tool.*models.*instructions"):
        AgentKind(hermes.parse, hermes.backend, hermes.admin)


def test_a_tool_has_an_account_the_mac_sees_change(tool):
    assert tool.listed()["account"] == "unknown"
    tool.backend.observe("signed_in")
    assert tool.listed()["account"] == "signed_in"


def test_a_tool_signs_in_through_orbit(tool):
    answer = tool.ask("GET", "/v1/agents/ada/sign-in")
    assert (answer.status_code, answer.json()["code"]) == (404, "sign_in_not_found")


def test_a_tool_works_in_a_folder_of_the_hub(tool, tmp_path_factory):
    folder = str(tmp_path_factory.mktemp("kiln-work"))
    assert "working_folder" in tool.config()
    assert tool.put("/v1/agents/ada/working-folder", {"path": folder})["working_folder"] == folder
    # Its backend reads the folder the person chose.
    assert str(tool.backend.workspaces.current()) == folder


def test_a_tool_signs_the_bridge_with_its_own_keys(tool, environment):
    _, store, _ = environment
    agents = Agents([Agent("ada", "Ada", "kiln", None, tool.backend)], "ada")
    access = AgentAccess(agents, AgentConfigStore(store))
    folder = tool.backend.folder / "bridge"
    folder.mkdir(parents=True)
    (folder / "device.key").write_bytes(bytes(range(32)))
    (folder / "device.key").chmod(0o600)
    assert access.bridge_available()
    key, owner = access.bridge_credential("agent-ada-device", "orbit_device_bridge_v1")
    assert (key, owner) == (bytes(range(32)), "ada")


def test_a_tool_can_be_added_from_orbit(tool, environment):
    settings, store, _ = environment
    kiln = KINDS["kiln"]

    def build(agent: AgentConfiguration) -> Agent:
        return Agent(
            agent.id,
            agent.name,
            agent.kind,
            agent.settings,
            kiln.backend(settings, agent, lambda: None),
        )

    agents = Agents(
        [build(AgentConfiguration("ada", "Ada", "kiln", None))],
        "ada",
        roster=Roster(store),
        tools={"kiln": SimpleNamespace(command=("/opt/kiln",))},
        build=build,
    )
    added = agents.add("kiln", Profile("Nora", "", "c2"), 1)
    listed = next(agent for agent in agents.public() if agent["id"] == added.id)
    assert (listed["kind"], listed["account"], listed["removable"]) == ("kiln", "signed_out", True)


def test_a_tool_offers_its_own_models(tool):
    assert tool.config()["model_selection"] is True
    options = [{"provider_id": None, "models": [{"id": "clay-1"}, {"id": "clay-2"}]}]
    read = tool.ask("GET", "/v1/agents/ada/model")
    assert read.status_code == 200, read.text
    assert read.json() == {"default_model": None, "choice": None, "options": options}
    choice = {"provider_id": None, "model": "clay-2"}
    assert tool.put("/v1/agents/ada/model", {"choice": choice})["choice"] == choice


def test_told_on_opening_it_hears_a_draft_and_nothing_after(tool):
    tool.prefer("warm")
    draft = str(uuid4())
    tool.put(
        f"/v1/sessions/{draft}/instructions",
        {"text": "Use metric units", "draft_agent_id": "ada"},
    )
    assert tool.say(session_id=draft) == [("open", WITH_CONVERSATION), ("message", "")]


def test_told_on_opening_it_hears_the_preferences_as_a_conversation_opens(tool):
    tool.prefer("dry")
    assert tool.say() == [("open", FIRST), ("message", "")]


def test_on_a_hub_model_it_takes_the_one_chosen_for_it(on_the_hub, environment):
    settings, store, _ = environment
    registry = Registry(store, settings)
    document = registry.read()
    document["providers"]["cedar"] = {
        "id": "cedar",
        "name": "Cedar",
        "kind": "api",
        "base_url": "https://cedar.example/v1",
        "api_key": None,
        "models": [{"id": "clay-3", "capabilities": ["text", "tools"]}],
    }
    registry.write(document)
    assert on_the_hub.config()["model_selection"] is True
    read = on_the_hub.ask("GET", "/v1/agents/ada/model").json()
    assert (read["default_model"], read["choice"]) == ("clay-1", None)
    choice = {"provider_id": "cedar", "model": "clay-3"}
    assert on_the_hub.put("/v1/agents/ada/model", {"choice": choice})["choice"] == choice
    assert on_the_hub.backend.model_choice().model_name == "clay-3"


def test_on_a_hub_model_the_settings_say_where_its_text_goes(on_the_hub, environment):
    source, model, privacy = describe(Registry(environment[1], on_the_hub.settings), "assistants")
    assert (source, model) == ("operator", "clay-1")
    assert "kiln.example" in json.dumps(privacy.copies)


def test_told_with_each_message_it_hears_them_then(on_the_hub):
    on_the_hub.prefer("dry")
    assert on_the_hub.say() == [("open", ""), ("message", FIRST)]


def test_its_turn_can_draw_an_interface(on_the_hub):
    on_the_hub.say()
    [grant] = on_the_hub.backend.grants
    assert grant is not None and grant.agent_id == "ada"


@pytest.mark.parametrize(
    ("kind", "drawn"),
    [("kiln", True), ("codex", True), ("hermes", False), ("external", False), (None, False)],
)
async def test_its_translator_offers_the_drawing_tools(kind, drawn):
    """`None` is a hub that did not say; the last two never get a turn's grant."""

    class Client:
        async def agent_access(self):
            return "ada", {"generated_ui": True}, True, kind

    server = build_server(None, Client())
    offered = {tool.name for tool in await server.list_tools()}
    assert offered.isdisjoint(UI_TOOL_NAMES) is not drawn
    components = await server.call_tool("ui_components", {})
    unknown = str(components.content).count("ui_components_access_unknown")
    assert unknown == (0 if drawn or kind == "hermes" else 1)


def test_with_its_own_model_orbit_offers_none(add_kind):
    hub = add_kind(None, Models.ITS_OWN, Instructions.NEVER)
    assert hub.config()["model_selection"] is False
    refused = hub.ask("GET", "/v1/agents/ada/model")
    assert (refused.status_code, refused.json()["code"]) == (422, "agent_model_managed_externally")
    assert "account" not in hub.listed() and "working_folder" not in hub.config()
    hub.prefer("dry")
    assert hub.say() == [("open", ""), ("message", "")]
