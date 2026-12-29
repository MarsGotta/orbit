"""What each kind of agent answers for itself, seen from outside.

`KINDS` says of every kind whether it is a vendor's official tool, who offers
its models and how it receives a conversation's instructions. Nothing else in
the hub may ask a kind by its name. Names and settings here are invented.
"""

import json
from uuid import uuid4

import pytest
from conftest import device

from orbit_hub.assistant.agents import Agent, Agents
from orbit_hub.assistant.backend import (
    Capabilities,
    MessageComplete,
    OpenedSession,
    ResumedSession,
)
from orbit_hub.assistant.orbit_context import (
    Preferences,
    current_orbit_instructions,
    write_instructions,
    write_preferences,
)
from orbit_hub.external_agents import identity
from orbit_hub.external_agents.protocol import DEFAULT_PERMISSIONS
from orbit_hub.protocol import SendParams
from orbit_hub.runtime import DeviceRuntime

NOW = 1001


class Listening:
    """An agent that keeps what Orbit had for it at each call, and answers at once."""

    capabilities = Capabilities(images=False, resume=True, history=True)

    def __init__(self):
        self.heard: list[tuple[str, str]] = []

    def connection(self, device_id, device_name, on_event):
        return ListeningConnection(self, on_event)

    def take(self) -> list[tuple[str, str]]:
        heard, self.heard = self.heard, []
        return heard


class ListeningConnection:
    def __init__(self, backend, on_event):
        self.backend, self.on_event = backend, on_event
        self.epoch, self.live_sessions, self.connected = str(uuid4()), set(), False

    def _hear(self, call):
        self.backend.heard.append((call, current_orbit_instructions.get()))

    async def open(self):
        self.connected = True

    async def close(self):
        self.connected = False

    async def create_session(self):
        self._hear("open")
        live = str(uuid4())
        self.live_sessions.add(live)
        return OpenedSession(live, f"stored-{live}")

    async def resume_session(self, stored_id, history=None):
        self._hear("resume")
        live = str(uuid4())
        self.live_sessions.add(live)
        return ResumedSession(live, stored_id, None, False)

    async def prompt(self, session_id, blocks):
        self._hear("message")
        await self.on_event(MessageComplete(session_id, "Listo", "completed"))


def prefer(store, owner, tone):
    write_preferences(store, owner, Preferences(language="auto", tone=tone, about_you=""))


def instruct(store, owner, session, text, draft_agent=None):
    write_instructions(store, owner, session, text, draft_agent, lambda: NOW)


def told(tone, instructions=None):
    """The words an agent is told, as the person wrote the settings."""
    parts = [
        "Apply these alongside your existing personality and skills.",
        f"The person's preferences in Orbit:\nTone: {tone}",
    ]
    if instructions is not None:
        parts.append(f"Instructions for this conversation:\n{instructions}")
    return "\n\n".join(parts)


async def say(runtime, session=None, **params):
    _, data = await runtime.handle(
        "chat.send", SendParams(text="Hola", session_id=session, **params), str(uuid4())
    )
    return data["session_id"]


FIRST, CHANGED = told("dry"), told("warm")
WITH_CONVERSATION = told("warm", "Use metric units")
# What each kind hears: opening a conversation, its first message, a message
# after the person changed the settings, one after the conversation got its
# own instructions, and both calls of a conversation reopened after a restart.
HEARD = {
    "hermes": ("", "", "", "", ("", "")),
    "openai": ("", FIRST, CHANGED, WITH_CONVERSATION, ("", WITH_CONVERSATION)),
    "claude-code": ("", FIRST, CHANGED, WITH_CONVERSATION, ("", WITH_CONVERSATION)),
    "codex": (FIRST, "", "", "", ("", "")),
}


@pytest.mark.parametrize("kind", HEARD)
async def test_each_kind_hears_the_instructions_at_its_own_moment(environment, kind):
    _, store, _ = environment
    owner = device(store)["device_id"]
    opened, first, changed, instructed, (resumed, after) = HEARD[kind]
    agent = Listening()

    def start():
        agents = Agents([Agent("ada", "Ada", kind, None, agent)], "ada")
        return DeviceRuntime(owner, store, agents, lambda: NOW)

    runtime = start()
    prefer(store, owner, "dry")
    session = await say(runtime)
    assert agent.take() == [("open", opened), ("message", first)]
    prefer(store, owner, "warm")
    await say(runtime, session)
    assert agent.take() == [("message", changed)]
    instruct(store, owner, session, "Use metric units")
    await say(runtime, session)
    assert agent.take() == [("message", instructed)]
    await runtime.close()

    runtime = start()
    await say(runtime, session)
    assert agent.take() == [("resume", resumed), ("message", after)]
    await runtime.close()


async def test_a_draft_opens_with_the_instructions_written_before_its_first_message(environment):
    _, store, _ = environment
    owner, draft, agent = device(store)["device_id"], str(uuid4()), Listening()
    runtime = DeviceRuntime(
        owner, store, Agents([Agent("ada", "Ada", "codex", None, agent)], "ada"), lambda: NOW
    )
    prefer(store, owner, "warm")
    instruct(store, owner, draft, "Use metric units", "ada")
    assert await say(runtime, draft) == draft
    assert agent.take() == [("open", WITH_CONVERSATION), ("message", "")]
    await runtime.close()


@pytest.mark.parametrize("kind", ["external", "hermes"])
async def test_the_mailbox_carries_the_instructions_with_every_message(environment, kind):
    """agents-v1 hands them over in the event itself, whatever the kind of the
    agent behind it: a Hermes agent hears none over its own connection."""
    _, store, _ = environment
    owner, agent = device(store)["device_id"], Listening()
    with store.transaction() as db:
        token = identity.add(
            db, "ada", "Ada", DEFAULT_PERMISSIONS, attached_hermes=kind == "hermes"
        )
    agents = Agents(
        [Agent("ada", "Ada", kind, None, agent, new_conversations_use_agents_v1=True)], "ada"
    )
    external = store.external_agents
    turns = []

    def carried():
        _, page, _ = external.mailbox.page(identity.credential(token), None, NOW * 1000)
        [event] = [item for item in map(json.loads, page) if item["turn_id"] == turns[-1]]
        return event["orbit_context"]["system_prompt"]

    async def message(runtime, session=None):
        turns.append(str(uuid4()))
        _, data = await runtime.handle(
            "chat.send", SendParams(text="Hola", session_id=session), turns[-1]
        )
        heard = carried()
        external.cancel(owner, data["session_id"], turns[-1], NOW * 1000)
        return data["session_id"], heard

    runtime = DeviceRuntime(owner, store, agents, lambda: NOW)
    prefer(store, owner, "dry")
    session, heard = await message(runtime)
    assert heard == FIRST
    prefer(store, owner, "warm")
    assert await message(runtime, session) == (session, CHANGED)
    instruct(store, owner, session, "Use metric units")
    assert await message(runtime, session) == (session, WITH_CONVERSATION)
    await runtime.close()
    runtime = DeviceRuntime(owner, store, agents, lambda: NOW)
    assert await message(runtime, session) == (session, WITH_CONVERSATION)
    assert agent.take() == []
    await runtime.close()
