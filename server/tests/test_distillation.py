"""Distillation through authenticated HTTP, using a recorded model and invented vault."""

import hashlib
import json
import re
from copy import deepcopy

import pytest
from support_distillation import FILES, TEXT, answer, distillation_client, prepare, vault_workspace

from orbit_hub.ai.registry import Registry
from orbit_hub.processing import ProcessingClient, ProcessingError

# Re-export the fixture for pytest without hiding its public HTTP setup.
__all__ = ["distillation_client"]


def base(proposal):
    return "/v1/vault/distillations/" + proposal["id"]


async def decide(client, proposal, choice="incoming"):
    return await client.patch(
        base(proposal),
        json={
            "revision": proposal["revision"],
            "decisions": {c["id"]: choice for c in proposal["conflicts"]},
        },
    )


async def test_prepare_citations_aliases_privacy_and_read_routes(distillation_client):
    client, root, meeting, _, calls, _, _ = distillation_client
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert len(proposal["changes"]) == 3
    assert len(proposal["conflicts"]) == 2  # property and owner's prose
    assert proposal["people"]["Nora"] == "People/nora-vale.md"
    assert proposal["people"]["Owen Reed"] == "People/owen-reed.md"
    assert proposal["people"]["Eli Brook"] is None
    assert calls[0]["model"] == "vault-fixture"
    assert "PRIVATE NEVER EXPORT" not in json.dumps(calls)
    assert "PRIVATE NEVER EXPORT" not in json.dumps(proposal)
    assert (await client.get(base(proposal))).json() == proposal
    listed = (await client.get("/v1/vault/distillations", params={"meeting_id": meeting})).json()
    assert listed["entries"][0]["id"] == proposal["id"]
    assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES


@pytest.mark.parametrize("choice", ["incoming", "current", "both"])
async def test_conflicts_apply_and_undo_with_later_edit(distillation_client, choice):
    client, root, meeting, _, _, _, _ = distillation_client
    proposal = await prepare(client, meeting)
    blocked = await client.post(base(proposal) + "/apply")
    assert blocked.status_code == 409 and blocked.json()["code"] == "distillation_undecided"
    proposal = (await decide(client, proposal, choice)).json()
    applied = await client.post(base(proposal) + "/apply")
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied"
    project = (root / "Projects/cedar-pilot.md").read_text()
    assert 'custom: {keep: "Exactly this", nested: [one, two]}' in project
    assert "Keep  this spacing.\tAnd this tab." in project
    assert "human:owen-reed" in project and "orbit-hub/" in project
    assert ("2026-11-02" in project) == (choice != "current")
    assert ("in discussion" in project) == (choice == "both")
    source = root / applied.json()["new_source"]["path"]
    assert source.exists() and "PRIVATE NEVER EXPORT" not in source.read_text()
    assert "sha256:" in source.read_text() and "Owen Reed:" in source.read_text()
    source_view = (
        await client.post(
            "/v1/vault/read", json={"operation": "read", "path": str(source.relative_to(root))}
        )
    ).json()
    assert (
        source_view["frontmatter"]["sha256"]
        == hashlib.sha256(source_view["body"].encode()).hexdigest()
    )
    assert "[Cedar review](/Meetings/cedar-review.md)" in (root / "index.md").read_text()
    assert " · create · " in (root / "log.md").read_text()
    assert " · update · " in (root / "log.md").read_text()
    assert (await client.post(base(proposal) + "/apply")).json()["status"] == "applied"
    (root / "Projects/cedar-pilot.md").write_text(project + "\nOwner edited later.\n")
    undo = await client.post(base(proposal) + "/undo")
    assert undo.status_code == 200, undo.text
    assert undo.json()["skipped"] == [
        {"path": "Projects/cedar-pilot.md", "code": "content_changed"}
    ]
    assert not (root / "Meetings/cedar-review.md").exists()
    assert (
        source.exists() and "Owner edited later." in (root / "Projects/cedar-pilot.md").read_text()
    )
    assert "Undo" in (root / "log.md").read_text()


async def test_hash_preflight_is_all_or_nothing_and_reprepare(distillation_client):
    client, root, meeting, _, _, _, _ = distillation_client
    proposal = (await decide(client, await prepare(client, meeting))).json()
    (root / "Projects/cedar-pilot.md").write_text(FILES["Projects/cedar-pilot.md"] + "\nChanged.\n")
    before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*.md")}
    response = await client.post(base(proposal) + "/apply")
    assert response.status_code == 409, response.text
    saved = (await client.get(base(proposal))).json()
    assert saved["changed_paths"] == ["Projects/cedar-pilot.md"] and saved["can_prepare_again"]
    assert before == {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*.md")}
    again = await client.post(base(proposal) + "/prepare")
    assert again.status_code == 200 and again.json()["id"] != proposal["id"]


@pytest.mark.parametrize("fault", ["missing", "schema", "quote", "source", "incomplete"])
async def test_invalid_model_never_applies(distillation_client, fault):
    client, root, meeting, responses, _, _, _ = distillation_client
    value = answer()
    if fault == "missing":
        del value["changes"]
    elif fault == "schema":
        value["changes"][0]["properties"][0]["after"] = "undeclared"
    elif fault == "quote":
        value["quotes"][0]["text"] = "Invented speech"
    elif fault == "source":
        value["changes"][0]["path"] = "Sources/overwrite.md"
    else:
        value = ProcessingError(
            "incomplete_completion", completion_tokens=4096, max_completion_tokens=4096
        )
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "failed" and proposal["error"]["code"]
    if fault == "incomplete":
        assert proposal["error"] == {
            "code": "incomplete_completion",
            "completion_tokens": 4096,
            "max_completion_tokens": 4096,
        }
    assert (await client.post(base(proposal) + "/apply")).status_code == 409
    assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES


@pytest.mark.parametrize("kind", ["api", "anthropic"])
@pytest.mark.parametrize(
    "repetitions,required_tokens,expected_limit",
    [(0, 9000, 12_288), (1000, 17_000, 20_480), (2000, 25_000, 32_768)],
    ids=["short", "one-hour-text", "two-hour-text"],
)
async def test_distillation_has_headroom_and_reports_the_effective_ceiling(
    environment, tmp_path, monkeypatch, kind, repetitions, required_tokens, expected_limit
):
    sent = []

    async def provider(_client, raw):
        body = json.loads(raw)
        limit = body["max_tokens"]
        sent.append(limit)
        required = required_tokens if len(sent) == 1 else expected_limit + 712
        fits = required <= limit
        return json.dumps(
            {
                "choices": [
                    {
                        "finish_reason": "stop" if fits else "length",
                        "message": {"content": json.dumps(answer()) if fits else '{"summary":'},
                    }
                ],
                "usage": {"completion_tokens": min(required, limit)},
            }
        ).encode(), 200

    monkeypatch.setattr(ProcessingClient, "_post", provider)
    transcript = TEXT + " The team checked the sample rack today." * repetitions
    async with vault_workspace(environment, tmp_path, transcript=transcript) as workspace:
        client, root, meeting, app, _ = workspace
        model = "claude-haiku-5-5"
        Registry(app.state.store).write(
            {
                "providers": {
                    "fixture": {
                        "name": "Fixture",
                        "kind": kind,
                        "base_url": "https://llm.example.test/v1",
                        "models": [{"id": model, "capabilities": ["text"]}],
                    }
                },
                "functions": {"vault": {"provider_id": "fixture", "model": model}},
            }
        )
        proposed = await prepare(client, meeting)
        assert proposed["status"] == "proposed", proposed["error"]
        assert len(proposed["changes"]) == 3

        truncated = await prepare(client, meeting)
        assert sent == [expected_limit, expected_limit]
        assert truncated["status"] == "failed"
        assert truncated["changes"] == []
        assert truncated["error"] == {
            "code": "incomplete_completion",
            "completion_tokens": expected_limit,
            "max_completion_tokens": expected_limit,
        }
        assert (await client.post(base(truncated) + "/apply")).status_code == 409
        assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES


@pytest.mark.parametrize("citation_count", [21, 32])
async def test_line_patch_preserves_all_citations_through_apply(
    distillation_client, citation_count
):
    client, root, meeting, responses, _, _, _ = distillation_client
    content = answer()
    original = content["quotes"][0]
    content["quotes"].extend(
        {**original, "id": f"q-r6-{index}", "text": original["text"][: index + 20]}
        for index in range(2, citation_count + 1)
    )
    ids = [quote["id"] for quote in content["quotes"]]
    content["changes"][0]["lines"][0]["quote_ids"] = ids
    responses.append(content)

    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    change = proposal["changes"][0]
    assert change["lines"][0]["quote_ids"] == ids
    assert [quote["id"] for quote in proposal["quotes"]] == ids

    reviewed = await decide(client, proposal)
    assert reviewed.status_code == 200
    applied = await client.post(base(proposal) + "/apply")
    assert applied.status_code == 200, applied.text
    note = (root / change["path"]).read_text()
    summary = next(line for line in note.splitlines() if line.startswith("The pilot starts on"))
    assert re.findall(r"\[\^s[0-9a-f]{12}-([a-z0-9-]+)\]", summary) == ids


@pytest.mark.parametrize(
    "fault,details",
    [
        (
            "item_count",
            {
                "field": "changes.*.lines.*.quote_ids",
                "rule": "too_long",
                "actual_length": 33,
                "max_length": 32,
            },
        ),
        (
            "property_item_count",
            {
                "field": "changes.*.properties.*.quote_ids",
                "rule": "too_long",
                "actual_length": 21,
                "max_length": 20,
            },
        ),
        (
            "text_length",
            {
                "field": "quotes.*.text",
                "rule": "string_too_long",
                "actual_length": 4097,
                "max_length": 4096,
            },
        ),
        (
            "time",
            {
                "field": "quotes.*.at_ms",
                "rule": "greater_than_equal",
                "actual_value": -5,
                "minimum": 0,
            },
        ),
        ("extra", {"field": "quotes.*.*", "rule": "extra_forbidden"}),
    ],
)
async def test_invalid_shape_reaches_review_with_its_safe_field_and_limits(
    distillation_client, fault, details
):
    client, root, meeting, responses, _, _, _ = distillation_client
    content = answer()
    if fault == "item_count":
        content["changes"][0]["lines"][0]["quote_ids"] = ["q1"] * 33
    elif fault == "property_item_count":
        content["changes"][0]["properties"][0]["quote_ids"] = ["q1"] * 21
    elif fault == "text_length":
        content["quotes"][0]["text"] = "é" * 4097
    elif fault == "time":
        content["quotes"][0]["at_ms"] = -5
    else:
        content["quotes"][0]["synthetic-private-key"] = "synthetic-private-value"
    responses.append(content)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "failed"
    assert proposal["changes"] == []
    assert proposal["error"] == {"code": "invalid_model_shape", **details}
    assert (await client.post(base(proposal) + "/apply")).status_code == 409
    assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES


@pytest.mark.parametrize("count", [0, 2])
async def test_failed_proposal_reports_how_many_meeting_notes_it_found(distillation_client, count):
    client, root, meeting, responses, calls, _, _ = distillation_client
    value = answer()
    meeting_change = value["changes"].pop(0)
    if count == 2:
        duplicate = deepcopy(meeting_change)
        duplicate["path"] = "Meetings/cedar-follow-up.md"
        value["changes"].extend([meeting_change, duplicate])
    responses.append(value)

    failed = await prepare(client, meeting)
    assert failed["status"] == "failed"
    assert failed["changes"] == [] and failed["conflicts"] == [] and failed["dropped"] == []
    saved = (await client.get(base(failed))).json()
    assert saved["error"] == {
        "code": "exactly_one_meeting_note_required",
        "meeting_notes": count,
    }
    assert len(calls) == 1
    assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES


async def test_discard_writes_nothing_and_deleted_meeting_removes_pending(distillation_client):
    client, root, meeting, _, _, _, _ = distillation_client
    proposal = await prepare(client, meeting)
    result = await client.post(base(proposal) + "/discard")
    assert result.json()["status"] == "discarded"
    assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES
    pending = await prepare(client, meeting)
    assert (await client.delete(f"/v1/recordings/{meeting}")).status_code == 200
    assert (await client.get(base(pending))).status_code == 404
    assert (await client.post(f"/v1/recordings/{meeting}/distillations")).status_code == 404
