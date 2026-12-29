"""Settings › Agents: each agent's personality, skills and access groups.

The Mac reads and changes them with its device credential, like the meeting
dictionaries (contracts/hub-v1.md, «Agent configuration»). Every write answers
with the agent's whole configuration, as the read does. Neither errors nor
logs carry a personality or a skill's text.
"""

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from ..ai.registry import require_agent_option
from ..ai.types import AgentModelChoice, VoiceChoice
from ..assistant.agent_config import (
    MAX_PERSONALITY_BYTES,
    AgentConfigStore,
    personality_refusal,
)
from ..assistant.agents import Agents
from ..assistant.backend import Models
from ..assistant.skills import MAX_SKILL_BYTES, MAX_SKILLS, check_name, parse, size_refusal
from ..assistant.workspaces import MAX_WORKING_FOLDER_BYTES, WorkspacePolicy
from ..errors import HubError
from ..notes.http import parse as parse_body

# A request body's ceiling is its text's, escaped as JSON: a control character
# is six bytes (`\u0000`), so six times the text's bound plus 1 KiB of
# envelope holds every valid request. What is larger is refused as `too_large`
# before it is parsed; what fits is measured and refused with the field's own
# code and numbers.
PERSONALITY_BODY_BYTES = 6 * MAX_PERSONALITY_BYTES + 1024
SKILL_BODY_BYTES = 6 * MAX_SKILL_BYTES + 1024
# Access-group booleans or a 64-character voice identifier, plus JSON.
SMALL_BODY_BYTES = 1024
# One provider/model pair and its JSON envelope, including escaped characters.
# This bounds settings input independently of model requests.
MODEL_BODY_BYTES = 4096
# Claude Agent SDK's model option accepts these documented Claude Code aliases.
# The Python SDK does not expose a documented, typed model catalogue.
CLAUDE_MODELS = ("sonnet", "opus", "haiku")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class Personality(Strict):
    text: str


class WorkingFolder(Strict):
    path: str


class Groups(Strict):
    screen: bool
    control: bool
    calendar: bool
    meetings: bool
    files: bool
    notes: bool = True
    generated_ui: bool = True


class Access(Strict):
    groups: Groups


class SkillFile(Strict):
    content: str


class Enabled(Strict):
    enabled: bool


def mount(
    app, settings, agents: Agents, configs: AgentConfigStore, registry, identity, bounded_body
):
    def admin(agent):
        return agent.answers.admin(settings, agent, configs)

    async def configuration(agent) -> dict:
        kept = admin(agent)
        personality = await kept.personality()
        items = await kept.skills()
        return {
            "agent_id": agent.id,
            "kind": agent.kind,
            "model_selection": agent.answers.models is not Models.ITS_OWN,
            "voice_id": configs.voice(agent.id),
            **registry.public_voices(registry.read()),
            **working_folder_config(settings, agent, configs),
            # Every kind lets Orbit change all three today; a field a kind did
            # not would say `editable: false` and its `cause`.
            "personality": {
                "text": personality,
                "editable": True,
                "max_bytes": MAX_PERSONALITY_BYTES,
            },
            "access": {"groups": configs.access(agent.id), "editable": True},
            "skills": {
                "editable": True,
                "max_skills": MAX_SKILLS,
                "max_skill_bytes": MAX_SKILL_BYTES,
                "items": [entry.public() for entry in items],
            },
        }

    def body(model, raw: bytes, what: str):
        return parse_body(raw, model, "invalid_agent_config", what)

    @app.get("/v1/agents/{agent_id}/config")
    async def read_configuration(agent_id: str, request: Request):
        identity(request)
        return JSONResponse(await configuration(agents.get(agent_id)))

    mount_workspaces(app, settings, agents, configs, identity, bounded_body, configuration)

    mount_voice(app, agents, configs, registry, identity, bounded_body)
    mount_models(app, agents, configs, registry, identity, bounded_body)

    mount_personality(app, agents, admin, identity, bounded_body, configuration)

    @app.put("/v1/agents/{agent_id}/access")
    async def write_access(agent_id: str, request: Request):
        identity(request)
        agent = agents.get(agent_id)
        groups = body(Access, await bounded_body(request, SMALL_BODY_BYTES), "Access").groups
        # Preserve groups omitted by older Macs.
        configs.set_access(
            agent.id, {**configs.access(agent.id), **groups.model_dump(exclude_unset=True)}
        )
        return JSONResponse(await configuration(agent))

    @app.get("/v1/agents/{agent_id}/skills/{name}")
    async def read_skill(agent_id: str, name: str, request: Request):
        identity(request)
        agent = agents.get(agent_id)
        entry, content = await admin(agent).skill(name)
        return JSONResponse({**entry.public(), "content": content})

    @app.put("/v1/agents/{agent_id}/skills/{name}/enabled")
    async def write_enabled(agent_id: str, name: str, request: Request):
        identity(request)
        agent = agents.get(agent_id)
        enabled = body(Enabled, await bounded_body(request, SMALL_BODY_BYTES), "Skill").enabled
        await admin(agent).set_skill_enabled(name, enabled)
        return JSONResponse(await configuration(agent))

    # The Mac sends the name its file declares as one encoded segment, and the
    # router decodes `%2F`: `:path` takes a name with a slash, so it is refused
    # with the rule it breaks, not answered with an uncoded 404 that reads as
    # a hub without agents. Registered after `…/enabled`, which it would match.
    @app.put("/v1/agents/{agent_id}/skills/{name:path}")
    async def write_skill(agent_id: str, name: str, request: Request):
        identity(request)
        agent = agents.get(agent_id)
        check_name(name)
        content = body(SkillFile, await bounded_body(request, SKILL_BODY_BYTES), "Skill").content
        if (refusal := size_refusal(name, content)) is not None:
            raise refusal
        await admin(agent).put_skill(parse(name, content))
        return JSONResponse(await configuration(agent))

    @app.delete("/v1/agents/{agent_id}/skills/{name}")
    async def delete_skill(agent_id: str, name: str, request: Request):
        identity(request)
        agent = agents.get(agent_id)
        await admin(agent).delete_skill(name)
        return JSONResponse(await configuration(agent))


def mount_personality(app, agents, admin, identity, bounded_body, configuration):
    @app.put("/v1/agents/{agent_id}/personality")
    async def write_personality(agent_id: str, request: Request):
        identity(request)
        agent = agents.get(agent_id)
        text = parse_body(
            await bounded_body(request, PERSONALITY_BODY_BYTES),
            Personality,
            "invalid_agent_config",
            "Personality",
        ).text
        if (refusal := personality_refusal(text)) is not None:
            raise refusal
        await admin(agent).set_personality(text)
        return JSONResponse(await configuration(agent))


def mount_voice(app, agents, configs, registry, identity, bounded_body):
    @app.put("/v1/agents/{agent_id}/voice")
    async def write_voice(agent_id: str, request: Request):
        device = identity(request)
        choice = parse_body(
            await bounded_body(request, SMALL_BODY_BYTES),
            VoiceChoice,
            "invalid_agent_config",
            "Voice",
        ).voice_id
        agent = agents.get(agent_id)
        if not configs.store.devices.is_active(device):
            raise HubError("revoked", "Device revoked")
        registry.check_voice(registry.read(), choice)
        configs.choose_voice(agent.id, choice)
        agents.changed()
        return Response(status_code=204)


async def runtime_models(agent, configs):
    selected = configs.runtime_model(agent.id)
    view = {
        "default_model": None,
        "choice": {"provider_id": None, "model": selected} if selected is not None else None,
        "options": [],
    }
    if agent.kind == "claude-code":
        view["options"] = [
            {"provider_id": None, "models": [{"id": model} for model in CLAUDE_MODELS]}
        ]
    elif hasattr(agent.backend, "offered_models"):
        try:
            models = await agent.backend.offered_models()
            if models:
                view["options"] = [{"provider_id": None, "models": models}]
        except HubError as error:
            view["catalogue_refusal"] = {
                "status": error.http_status,
                "code": error.code,
                "numbers": error.numbers or {},
            }
    else:
        view["catalogue_refusal"] = {
            "status": 503,
            "code": "agent_model_adapter_missing",
            "numbers": {"count": 0},
        }
    return view


def mount_models(app, agents, configs, registry, identity, bounded_body):
    def find(agent_id):
        agent = agents.get(agent_id)
        if agent.answers.models is Models.ITS_OWN:
            raise HubError(
                "agent_model_managed_externally",
                "This agent manages its own model",
                422,
                {"kind": agent.kind, "count": 0},
            )
        return agent

    @app.get("/v1/agents/{agent_id}/model")
    async def read_model(agent_id: str, request: Request):
        identity(request)
        agent = find(agent_id)
        if agent.answers.models is Models.HUB:
            return registry.agent_model(agent.id, agent.settings, options=True)
        return await runtime_models(agent, configs)

    @app.put("/v1/agents/{agent_id}/model")
    async def write_model(agent_id: str, request: Request):
        device = identity(request)
        agent = find(agent_id)
        choice = parse_body(
            await bounded_body(request, MODEL_BODY_BYTES),
            AgentModelChoice,
            "agent_model_invalid",
            "Assistant model",
        ).choice
        hub_models = agent.answers.models is Models.HUB
        view = None if hub_models else await runtime_models(agent, configs)
        if not configs.store.devices.is_active(device):
            raise HubError("revoked", "Device revoked")
        # A Codex catalogue read can await the runtime while an agent is removed.
        find(agent_id)
        if view is None:
            return registry.choose_agent_model(agent.id, choice, settings=agent.settings)
        if choice is not None and (refusal := view.get("catalogue_refusal")) is not None:
            raise HubError(
                refusal["code"],
                "Cannot list the runtime's models",
                refusal["status"],
                refusal["numbers"],
            )
        require_agent_option(choice, view["options"])
        registry.choose_agent_model(agent.id, choice)
        view["choice"] = choice.model_dump() if choice is not None else None
        return view


def mount_workspaces(app, settings, agents, configs, identity, bounded_body, configuration):
    @app.put("/v1/agents/{agent_id}/working-folder")
    async def write_working_folder(agent_id: str, request: Request):
        identity(request)
        agent = agents.get(agent_id)
        if not agent.answers.official_tool:
            raise HubError(
                "invalid_working_folder",
                "This assistant does not use a hub working folder",
                http_status=400,
                numbers={
                    "cause": "this assistant does not use a hub working folder",
                    "cause_code": "working_folder_unsupported",
                },
            )
        path = parse_body(
            await bounded_body(request, 6 * MAX_WORKING_FOLDER_BYTES + 1024),
            WorkingFolder,
            "invalid_agent_config",
            "Working folder",
        ).path
        validated = WorkspacePolicy(settings, agent.id, configs).validate(path)
        configs.set_working_folder(agent.id, str(validated))
        return JSONResponse(await configuration(agent))


def working_folder_config(settings, agent, configs):
    if not agent.answers.official_tool:
        return {}
    return {"working_folder": WorkspacePolicy(settings, agent.id, configs).configured()}
