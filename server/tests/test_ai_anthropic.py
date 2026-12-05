"""Anthropic settings and meeting notes with an isolated HTTP provider."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import device
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from jsonschema import Draft202012Validator
from support_anthropic_schema import schema_refusal
from support_client_e2e import tcp_server
from support_distillation import FILES, TEXT, prepare, vault_workspace
from support_distillation import answer as distillation_answer
from support_notes import configuration, note_answer
from test_ai_settings import add, select
from test_error_reports import FakeSentry, LogLines
from test_meeting_language_and_title import routes_only
from test_meeting_views import bearer
from test_notes import recording
from test_openai_assistant import entry

from orbit_hub import error_reports
from orbit_hub.ai import discovery, routes
from orbit_hub.ai.registry import Registry
from orbit_hub.app import create_app
from orbit_hub.distillation.models import MAX_CHANGES
from orbit_hub.errors import HubError
from orbit_hub.notes.models import MAX_LIST_ITEMS

KEY = "synthetic-claude-credential"
MODEL = "claude-fixture-haiku"
VERSION = "2023-06-01"
TRANSCRIPT = "El comité del faro aprobó el presupuesto."


def model(model_id, *, structured=True):
    return {
        "id": model_id,
        "type": "model",
        "display_name": "Fixture Claude",
        "capabilities": {
            "structured_outputs": {"supported": structured},
            "server_tools": {"supported": True},
            "image_input": {"supported": True},
        },
        "lifecycle": "active",
        "retires_at": None,
    }


class Anthropic:
    def __init__(self, pages, *, message=TRANSCRIPT, answers=None):
        self.app, self.pages = FastAPI(), pages
        self.catalogues, self.completions = [], []
        self.status = 200
        self.message = message
        self.answers = answers or {}
        self.schema_refusals = []
        self.app.get("/v1/models")(self.list_models)
        self.app.post("/v1/chat/completions")(self.complete)

    def rejected(self):
        # The provider may include credentials in its error text.
        return JSONResponse({"error": {"message": f"Rejected {KEY}"}}, self.status)

    async def list_models(self, request: Request):
        cursor = request.query_params.get("after_id")
        version = request.headers.get("anthropic-version")
        self.catalogues.append((cursor, version))
        if version != VERSION:
            return JSONResponse(
                {"error": {"message": "anthropic-version: header is required"}}, 400
            )
        if self.status != 200:
            return self.rejected()
        assert request.headers.get("authorization") == f"Bearer {KEY}"
        assert 1 <= int(request.query_params["limit"]) <= 1000
        data, last_id = self.pages[cursor]
        return {
            "data": data,
            "first_id": data[0]["id"] if data else None,
            "last_id": last_id,
            "has_more": last_id in self.pages if last_id is not None else False,
        }

    async def complete(self, request: Request):
        assert request.headers.get("authorization") == f"Bearer {KEY}"
        body = await request.json()
        self.completions.append(body)
        assert set(body) == {"model", "messages", "stream", "n", "max_tokens", "response_format"}
        assert body["model"] == MODEL
        assert body["stream"] is False
        assert body["n"] == 1
        assert body["max_tokens"] > 0
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["strict"] is True
        specification = body["response_format"]["json_schema"]
        schema = specification["schema"]
        assert schema["type"] == "object"
        if not any("## Notes by part" in message["content"] for message in body["messages"]):
            assert any(self.message in message["content"] for message in body["messages"])
        if message := schema_refusal(schema):
            self.schema_refusals.append((specification["name"], message))
            return JSONResponse(
                {"error": {"type": "invalid_request_error", "message": message}}, 400
            )
        answer = self.answers.get(specification["name"], note_answer())
        if callable(answer):
            answer = answer(body)
        if specification["name"] == "orbit_note_part":
            answer = {
                key: value
                for key, value in answer.items()
                if key != "title" and key != "short_summary"
            }
        Draft202012Validator(schema).validate(answer)
        return {
            "model": MODEL,
            "usage": {"prompt_tokens": 70, "completion_tokens": 42},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}],
        }


async def save(http, owner, url, **fields):
    return await add(
        http, owner, url, "anthropic", **{"kind": "anthropic", "api_key": KEY, **fields}
    )


async def generate_note(app, http, owner, identity):
    app.state.notes.repository.initialize()
    path = f"/v1/recordings/{identity}/note"
    asked = await http.post(path, headers=bearer(owner), json={})
    assert asked.status_code == 202, asked.text
    assert await app.state.notes.run_once()
    return await http.get(path, headers=bearer(owner))


async def test_anthropic_catalogue_uses_the_version_header_and_paginates():
    provider = Anthropic(
        {
            None: ([model(MODEL)], MODEL),
            MODEL: ([model("claude-fixture-legacy", structured=False)], "claude-fixture-legacy"),
        }
    )
    async with tcp_server(provider.app) as url:
        try:
            models = await discovery.discover(SimpleNamespace(base_url=url, kind="anthropic"), KEY)
        except HubError as error:
            pytest.fail(f"{error.code}: {error.numbers}")
    assert provider.catalogues == [(None, VERSION), (MODEL, VERSION)]
    assert provider.completions == []
    assert models == [
        {"id": MODEL, "capabilities": ["text"]},
        {"id": "claude-fixture-legacy", "capabilities": []},
    ]


async def test_anthropic_catalogue_refuses_a_repeated_cursor():
    provider = Anthropic({None: ([model(MODEL)], MODEL), MODEL: ([model(MODEL)], MODEL)})
    async with tcp_server(provider.app) as url:
        with pytest.raises(HubError, match="did not advance") as failure:
            await discovery.discover(SimpleNamespace(base_url=url, kind="anthropic"), KEY)
    assert failure.value.code == "ai_invalid_catalog"
    assert provider.catalogues == [(None, VERSION), (MODEL, VERSION)]


async def test_anthropic_catalogue_is_excluded_from_api_assistant_models(
    environment, monkeypatch, tmp_path
):
    settings, store, adapter = environment
    agent = entry("http://127.0.0.1:9", tmp_path / "mcp.toml")
    settings = replace(settings, agents=(agent,))
    app = create_app(settings, store=store, assistant=adapter, speech=adapter)
    owner = device(store)
    headers = bearer(owner)
    path = f"/v1/agents/{agent['id']}/model"
    provider = Anthropic({None: ([model(MODEL)], MODEL)})
    async with tcp_server(provider.app) as url, routes_only(app) as http:
        monkeypatch.setattr(routes, "ANTHROPIC_URL", url + "/v1")
        saved = await save(http, owner, url + "/v1")
        assert saved.status_code == 200, saved.text
        view = await http.get(path, headers=headers)
        rejected = await http.put(
            path, headers=headers, json={"choice": {"provider_id": "anthropic", "model": MODEL}}
        )

    assert provider.catalogues == [(None, VERSION)]
    assert view.status_code == 200, view.text
    assert view.json()["options"] == [], (view.json()["options"], rejected.status_code)
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["code"] == "agent_model_not_offered"
    assert rejected.json()["refusal"] == {
        "code": "agent_model_not_offered",
        "retry": {"kind": "never"},
        "count": 0,
        "model": MODEL,
        "provider_id": "anthropic",
    }


@pytest.mark.parametrize("operator_reasoning", [None, "off"])
async def test_anthropic_meeting_note_through_saved_settings(
    environment, monkeypatch, caplog, operator_reasoning
):
    settings, store, adapter = environment
    if operator_reasoning is not None:
        settings = replace(
            settings,
            processing=configuration(
                endpoint="http://127.0.0.1:9/v1/chat/completions",
                credential_file=None,
                reasoning=operator_reasoning,
                allow_insecure_localhost=True,
            ),
        )
    app = create_app(settings, store=store, assistant=adapter, speech=adapter, now=lambda: 2000)
    owner = device(store)
    identity = recording(store, owner["device_id"], text=TRANSCRIPT)
    retired = {**model("claude-fixture-retired"), "lifecycle": "retired"}
    provider = Anthropic({None: ([model(MODEL), retired], retired["id"])})
    async with tcp_server(provider.app) as url, routes_only(app) as http:
        monkeypatch.setattr(routes, "ANTHROPIC_URL", url + "/v1", raising=False)
        saved = await save(http, owner, url + "/v1")
        assert saved.status_code == 200, saved.text
        assert provider.completions == []
        assert provider.catalogues == [(None, VERSION)]
        saved_provider = next(p for p in saved.json()["providers"] if p["id"] == "anthropic")
        assert saved_provider == {
            "id": "anthropic",
            "kind": "anthropic",
            "name": "Anthropic",
            "base_url": url + "/v1",
            "key_configured": True,
            "models": [{"id": MODEL, "capabilities": ["text"]}],
        }
        chosen = await select(http, owner, "meeting_notes", "anthropic", MODEL)
        assert chosen.status_code == 200, chosen.text
        for function in ("assistants", "meeting_transcription", "listening"):
            refused = await select(http, owner, function, "anthropic", MODEL)
            assert refused.status_code == 400
            assert refused.json()["code"] == "ai_anthropic_function_unsupported"
        note = await generate_note(app, http, owner, identity)
        assert note.json()["state"] == "ready", (note.text, provider.schema_refusals)
        assert note.json()["note"]["model"] == MODEL
        assert len(provider.completions) == 1
        read = await http.get("/v1/settings/ai", headers=bearer(owner))
        choice = next(f for f in read.json()["functions"] if f["id"] == "meeting_notes")
        assert choice["provider_id"] == "anthropic"
        assert choice["privacy_copies"] == [
            {"code": "network", "material": "text", "destination": "Anthropic"}
        ]
        assert "Anthropic" in choice["privacy"]
        assert KEY not in saved.text + chosen.text + read.text + note.text + caplog.text
        assert KEY.encode() not in store._db.serialize()
        assert KEY not in repr(
            routes.Provider(name="Anthropic", kind="anthropic", base_url=url, api_key=KEY)
        )


@pytest.mark.parametrize("status", [401, 403])
async def test_anthropic_rejected_key_reports_status_and_redacts_it(
    environment, monkeypatch, status
):
    settings, store, adapter = environment
    app = create_app(settings, store=store, assistant=adapter, speech=adapter)
    owner, provider = device(store), Anthropic({})
    provider.status = status
    with FakeSentry() as sentry, LogLines() as logged:
        error_reports.start(error_reports.ErrorReportsConfiguration(dsn=sentry.dsn), "fixture")
        try:
            async with tcp_server(provider.app) as url, routes_only(app) as http:
                monkeypatch.setattr(routes, "ANTHROPIC_URL", url + "/v1", raising=False)
                response = await save(http, owner, url + "/v1")
                assert not any(
                    p["id"] == "anthropic"
                    for p in (await http.get("/v1/settings/ai", headers=bearer(owner))).json()[
                        "providers"
                    ]
                )
                with pytest.raises(HubError) as failure:
                    await discovery.discover(SimpleNamespace(kind="anthropic", base_url=url), KEY)
        finally:
            error_reports.stop()
    assert response.status_code == 502, response.text
    assert response.json()["code"] == "ai_key_invalid"
    assert response.json()["refusal"]["provider_status"] == status
    assert failure.value.code == "ai_key_invalid"
    assert failure.value.numbers == {"provider_status": status}
    assert KEY not in response.text + str(failure.value) + repr(failure.value)
    matching = [event for _, event in sentry.items() if event["tags"]["code"] == "ai_key_invalid"]
    assert [event["extra"] for event in matching] == [
        {"provider_status": status},
        {"provider_status": status},
    ]
    assert KEY.encode() not in b"".join(sentry.bodies)
    assert KEY not in json.dumps(logged.lines)


async def test_anthropic_catalogue_limit_counts_models_across_pages(environment, monkeypatch):
    entries = [model(f"claude-fixture-{i}") for i in range(2049)]
    provider = Anthropic(
        {
            None: (entries[:1000], entries[999]["id"]),
            entries[999]["id"]: (entries[1000:2000], entries[1999]["id"]),
            entries[1999]["id"]: (entries[2000:], entries[-1]["id"]),
        }
    )
    settings, store, adapter = environment
    app = create_app(settings, store=store, assistant=adapter, speech=adapter)
    owner = device(store)
    async with tcp_server(provider.app) as url, routes_only(app) as http:
        monkeypatch.setattr(routes, "ANTHROPIC_URL", url + "/v1", raising=False)
        response = await save(http, owner, url + "/v1")
    assert response.status_code == 502, response.text
    assert response.json()["code"] == "ai_catalog_size"
    assert response.json()["refusal"]["count"] == 2049
    assert response.json()["refusal"]["max_count"] == 2048
    assert provider.completions == []
    assert len(provider.catalogues) == 3


async def test_anthropic_refuses_a_missing_key_url_changes_and_overrides(environment, monkeypatch):
    settings, store, adapter = environment
    app = create_app(settings, store=store, assistant=adapter, speech=adapter)
    owner, provider = device(store), Anthropic({None: ([model(MODEL)], MODEL)})
    async with tcp_server(provider.app) as url, routes_only(app) as http:
        base_url = url + "/v1"
        monkeypatch.setattr(routes, "ANTHROPIC_URL", base_url, raising=False)
        for endpoint, fields, code in [
            (base_url, {"api_key": None}, "ai_key_missing"),
            (url + "/other/v1", {}, "ai_provider_invalid"),
            (
                base_url,
                {"models": [{"id": MODEL, "capabilities": ["speech"]}]},
                "ai_anthropic_models_managed",
            ),
        ]:
            response = await save(http, owner, endpoint, **fields)
            assert response.status_code == 400, response.text
            assert response.json()["code"] == code
        assert provider.catalogues == []
        assert (await save(http, owner, base_url)).status_code == 200
        assert (await save(http, owner, base_url, api_key=None)).status_code == 200
    assert provider.catalogues == [(None, VERSION), (None, VERSION)]
    assert provider.completions == []


@pytest.mark.parametrize("multipart", [False, True])
async def test_anthropic_note_schemas_keep_the_hubs_limit(environment, monkeypatch, multipart):
    settings, store, adapter = environment
    if multipart:
        settings = replace(
            settings,
            processing=configuration(
                endpoint="http://127.0.0.1:9/v1/chat/completions",
                credential_file=None,
                allow_insecure_localhost=True,
                context_tokens=4096,
                max_completion_tokens=256,
            ),
        )
    app = create_app(settings, store=store, assistant=adapter, speech=adapter, now=lambda: 2000)
    owner = device(store)
    provider = Anthropic(
        {None: ([model(MODEL)], MODEL)},
        answers={"orbit_note": note_answer(decisions=["Aprobado"] * (MAX_LIST_ITEMS + 1))},
    )
    text = TRANSCRIPT + ((" faro" * 1400) if multipart else "")
    identity = recording(store, owner["device_id"], count=12 if multipart else 2, text=text)
    async with tcp_server(provider.app) as url, routes_only(app) as http:
        monkeypatch.setattr(routes, "ANTHROPIC_URL", url + "/v1")
        assert (await save(http, owner, url + "/v1")).status_code == 200
        assert (await select(http, owner, "meeting_notes", "anthropic", MODEL)).status_code == 200
        note = await generate_note(app, http, owner, identity)
    assert note.json()["error"] == {
        "code": "note_schema_mismatch",
        "field": "decisions",
        "attempt": 1,
    }, (note.text, provider.schema_refusals)
    schemas = [body["response_format"]["json_schema"] for body in provider.completions]
    assert schemas[-1]["name"] == "orbit_note"
    assert schemas[-1]["schema"]["properties"]["decisions"]["description"] == "At most 40 items."
    if multipart:
        assert len(schemas) >= 3
        assert all(schema["name"] == "orbit_note_part" for schema in schemas[:-1])
        assert all(
            schema["schema"]["properties"]["decisions"]["description"] == "At most 40 items."
            for schema in schemas[:-1]
        )
        assert any("## Notes by part" in m["content"] for m in provider.completions[-1]["messages"])
    else:
        assert len(schemas) == 1


@pytest.mark.parametrize("oversized", [False, True])
async def test_anthropic_vault_distillation_sends_schema_and_keeps_validation(
    environment, tmp_path, monkeypatch, oversized
):
    answer = distillation_answer()
    metadata = {"review": [1, False, None, {"owner": "Nora"}]}
    answer["changes"][0]["properties"].append(
        {"key": "metadata", "after": {"json": json.dumps(metadata)}, "quote_ids": ["q1"]}
    )
    if oversized:
        answer["changes"] = [answer["changes"][0]] * (MAX_CHANGES + 1)
    provider = Anthropic(
        {None: ([model(MODEL)], MODEL)},
        message=TEXT,
        answers={"orbit_distillation": answer},
    )
    async with (
        vault_workspace(environment, tmp_path) as (http, root, meeting, app, owner),
        tcp_server(provider.app) as url,
    ):
        monkeypatch.setattr(routes, "ANTHROPIC_URL", url + "/v1")
        assert (await save(http, owner, url + "/v1")).status_code == 200
        # Seed the choice so the schema test reaches the consumer even on a
        # hub that still refuses this choice through its settings UI.
        registry = Registry(app.state.store)
        document = registry.read()
        document["functions"]["vault"] = {"provider_id": "anthropic", "model": MODEL}
        registry.write(document)
        assert (await http.get("/v1/vault/config")).json()["maintenance_model"] == MODEL
        proposal = await prepare(http, meeting)
        if oversized:
            assert proposal["error"] == {
                "code": "invalid_model_shape",
                "field": "changes",
                "rule": "too_long",
                "actual_length": 25,
                "max_length": 24,
            }, (proposal, provider.schema_refusals)
            assert proposal["status"] == "failed"
        else:
            assert proposal["status"] == "proposed", (proposal["error"], provider.schema_refusals)
            assert len(proposal["changes"]) == len(answer["changes"])
            properties = proposal["changes"][0]["properties"]
            assert (
                next(prop["after"] for prop in properties if prop["key"] == "metadata") == metadata
            )
        assert len(provider.completions) == 1
        schema = provider.completions[0]["response_format"]["json_schema"]["schema"]
        assert schema["properties"]["changes"]["description"] == "At most 24 items."
        assert schema["$defs"]["Quote"]["properties"]["at_ms"]["description"] == "At least 0."
        assert schema["$defs"]["Lines"]["properties"]["quote_ids"]["description"].endswith(
            "At most 32 items."
        )
        assert schema["$defs"]["Property"]["properties"]["quote_ids"]["description"].endswith(
            "At most 20 items."
        )
        assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES
        chosen = await select(http, owner, "vault", "anthropic", MODEL)
        assert chosen.status_code == 200, chosen.text


@pytest.mark.parametrize("name", ["orbit_note", "orbit_note_part", "orbit_distillation"])
async def test_real_anthropic_wire_schemas_are_accepted(name):
    """All three hub schemas travel through the same HTTP and adaptation path."""
    from pydantic import SecretStr

    from orbit_hub.distillation.material import answer_schema as distillation_schema
    from orbit_hub.notes.generation import answer_schema
    from orbit_hub.notes.templates import builtin
    from orbit_hub.processing import ProcessingClient, ProcessingError

    schema = (
        distillation_schema()
        if name == "orbit_distillation"
        else answer_schema(builtin("general"), partial=name == "orbit_note_part")
    )
    provider = Anthropic(
        {None: ([model(MODEL)], MODEL)},
        answers={"orbit_distillation": distillation_answer()},
    )
    async with tcp_server(provider.app) as url:
        client = ProcessingClient(
            configuration(
                endpoint=url + "/v1/chat/completions", model=MODEL, allow_insecure_localhost=True
            ),
            provider_kind="anthropic",
            credential=SecretStr(KEY),
        )
        try:
            completed = await client.complete_json(
                purpose="schema_contract",
                messages=[{"role": "user", "content": TRANSCRIPT}],
                schema_name=name,
                schema=schema,
            )
        except ProcessingError as error:
            pytest.fail(f"{error.as_dict()}: {provider.schema_refusals}")
        finally:
            await client.close()
    assert completed.model == MODEL
    assert provider.schema_refusals == []
    if name == "orbit_distillation":
        assert completed.content == distillation_answer()


@pytest.mark.parametrize(
    ("check", "field", "before", "after"),
    [
        ("new_type", "kickoff", "2026-11-09", "2026-11-02"),
        ("date", "kickoff", "2026-11-09", "2026-11-02"),
        ("declared", "phase", "planning", "active"),
        ("existing", "plan_sender", "Eli Brook", "Nora Vale"),
    ],
)
async def test_anthropic_distillation_explains_frontmatter_patches(
    environment, tmp_path, monkeypatch, check, field, before, after
):
    transcript = TEXT + " The Cedar pilot is now active." if check == "declared" else TEXT

    def answer_to(body):
        instructions = next(m["content"] for m in body["messages"] if m["role"] == "system")
        answer = distillation_answer()
        answer["quotes"][0]["text"] = transcript
        meeting, project, _person = answer["changes"]
        # Both omissions fit the strict wire shape. Model the failures seen on the Mac
        # when the instructions do not explicitly bind a fact to its frontmatter patch.
        if check == "new_type" and not all(
            word in instructions for word in ("path is absent", '"key": "type"', "non-empty string")
        ):
            meeting["properties"] = [p for p in meeting["properties"] if p["key"] != "type"]
        if check == "new_type" or all(
            phrase in instructions
            for phrase in (
                "different value",
                "existing note",
                "property patch",
                "declared in SCHEMA.md",
                "already present",
                "quote_ids",
            )
        ):
            project["properties"] = [{"key": field, "after": after, "quote_ids": ["q1"]}]
        else:
            project["properties"] = []
            project["lines"][0]["after"] = f"{field}: {after}."
        return answer

    provider = Anthropic(
        {None: ([model(MODEL)], MODEL)},
        message=transcript,
        answers={"orbit_distillation": answer_to},
    )
    async with (
        vault_workspace(environment, tmp_path, transcript=transcript) as (
            http,
            root,
            meeting,
            _app,
            owner,
        ),
        tcp_server(provider.app) as url,
    ):
        if check == "existing":
            path = root / "Projects/cedar-pilot.md"
            path.write_text(
                path.read_text().replace(
                    "phase: planning\n", f"phase: planning\n{field}: {before}\n"
                )
            )
        monkeypatch.setattr(routes, "ANTHROPIC_URL", url + "/v1")
        assert (await save(http, owner, url + "/v1")).status_code == 200
        assert (await select(http, owner, "vault", "anthropic", MODEL)).status_code == 200
        proposal = await prepare(http, meeting)
    assert len(provider.completions) == 1
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == []
    created = [c for c in proposal["changes"] if c["kind"] == "create"]
    assert len(created) == 2
    assert [next(p["after"] for p in c["properties"] if p["key"] == "type") for c in created] == [
        "session",
        "contact",
    ]
    assert [
        (c["current"], c["incoming"], c["quote_ids"], c["choice"])
        for c in proposal["conflicts"]
        if ":property:" in c["id"] and c["property"] == field
    ] == [(before, after, ["q1"], None)], [(c["id"], c["property"]) for c in proposal["conflicts"]]
