"""A small model's slips are repaired without invention; what still fails is dropped, not all."""

import pytest
from support_distillation import FILES, answer, distillation_client, prepare

# Re-export the fixture for pytest without hiding its public HTTP setup.
__all__ = ["distillation_client"]


def meeting_text(proposal):
    change = next(c for c in proposal["changes"] if c["path"] == "Meetings/cedar-review.md")
    return change["lines"][0]["after"]


async def test_obsidian_links_become_vault_links_or_plain_text(distillation_client):
    # Recorded from a Spanish meeting: the model wrote Obsidian links.
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][0]["lines"][0]["after"] = (
        "## Resumen\nEl piloto empieza el 2 de noviembre.\n\n"
        "## Personas\n[[Owen Reed]], [[Nora Vale|Nora]], [[Eli Brook]] y [[Ivy Marsh]].\n\n"
        "## Tareas\n- [ ] [[Nora Vale]] Enviar el plan 📅 2026-11-02 🆔 plan\n"
        "- [ ] Lanzar [[Cedar pilot|el piloto]] ⛔ plan\n"
    )
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == []
    text = meeting_text(proposal)
    assert "[[" not in text and "]]" not in text
    assert "[Owen Reed](/People/owen-reed.md)" in text
    assert "[Nora](/People/nora-vale.md)" in text
    # A note this proposal creates is a target too; nothing names Ivy Marsh.
    assert "[Eli Brook](/People/eli-brook.md) y Ivy Marsh." in text
    assert "- [ ] [Nora Vale](/People/nora-vale.md) Enviar el plan 📅 2026-11-02" in text
    assert "Lanzar [el piloto](/Projects/cedar-pilot.md) ⛔ plan" in text


async def test_an_invalid_task_date_is_removed_and_the_task_kept(distillation_client):
    # Recorded from an English meeting: dates the vault cannot read.
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][0]["lines"][0]["after"] = (
        "## Summary\nThe pilot starts soon.\n\n## Tasks\n"
        "- [ ] [Nora Vale](/People/nora-vale.md) Send the plan 📅 next Friday 🆔 plan\n"
        "- [ ] Book the room 📅 2026-11-31\n"
        "- [ ] Launch [Cedar pilot](/Projects/cedar-pilot.md) 📅 2026-11-09 ⛔ plan\n"
    )
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == []
    assert meeting_text(proposal).endswith(
        "## Tasks\n"
        "- [ ] [Nora Vale](/People/nora-vale.md) Send the plan 🆔 plan\n"
        "- [ ] Book the room\n"
        "- [ ] Launch [Cedar pilot](/Projects/cedar-pilot.md) 📅 2026-11-09 ⛔ plan\n"
    )


def _invalid_person(value):
    value["changes"][2]["properties"][0]["after"] = "undeclared"
    return "People/eli-brook.md", "type_or_role_not_writable", 2


def _broken_project_link(value):
    value["changes"][1]["lines"][0]["after"] = "See [Birch](/Projects/birch.md)."
    return "Projects/cedar-pilot.md", "new_link_target_missing", 0


@pytest.mark.parametrize("fault", [_invalid_person, _broken_project_link])
async def test_an_invalid_note_is_dropped_with_its_cause_and_the_rest_proposed(
    distillation_client, fault
):
    client, root, meeting, responses, _, _, _ = distillation_client
    value = answer()
    path, code, conflicts = fault(value)
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == [{"path": path, "code": code}]
    assert path not in [c["path"] for c in proposal["changes"]]
    assert len(proposal["changes"]) == 2 and len(proposal["conflicts"]) == conflicts
    if path == "People/eli-brook.md":
        # A link to a note that is no longer created stays as its words.
        assert "[Nora Vale](/People/nora-vale.md), Eli Brook." in meeting_text(proposal)
    decided = await client.patch(
        "/v1/vault/distillations/" + proposal["id"],
        json={
            "revision": proposal["revision"],
            "decisions": {c["id"]: "incoming" for c in proposal["conflicts"]},
        },
    )
    assert decided.status_code == 200, decided.text
    applied = await client.post("/v1/vault/distillations/" + proposal["id"] + "/apply")
    assert applied.status_code == 200 and applied.json()["status"] == "applied", applied.text
    assert (root / "Meetings/cedar-review.md").exists()
    if path in FILES:
        assert (root / path).read_text() == FILES[path]
    else:
        assert not (root / path).exists()


async def test_nothing_valid_left_fails_with_the_cause(distillation_client):
    client, root, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][0]["properties"][0]["after"] = "undeclared"
    value["changes"][1]["lines"][0]["before"] = "Text that is not in the note."
    value["changes"][2]["properties"][0]["after"] = "undeclared"
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "failed"
    assert proposal["error"] == {"code": "type_or_role_not_writable"}
    assert proposal["changes"] == [] and proposal["conflicts"] == []
    assert (
        await client.post("/v1/vault/distillations/" + proposal["id"] + "/apply")
    ).status_code == 409
    assert {p: (root / p).read_bytes().decode() for p in FILES} == FILES


async def test_a_colon_in_a_new_note_name_becomes_a_hyphen(distillation_client):
    # Recorded: the model named the meeting note after a title with its time.
    client, root, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][0]["path"] = "Meetings/Cedar review 10:30.md"
    value["changes"][1]["lines"][0]["after"] = (
        "Nora is preparing the plan ([[Cedar review 10:30]], "
        "[review](/Meetings/Cedar%20review%2010:30.md))."
    )
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == []
    paths = [c["path"] for c in proposal["changes"]]
    assert paths[0] == "Meetings/Cedar review 10-30.md"
    project = proposal["changes"][1]["lines"][0]["after"]
    assert project == (
        "Nora is preparing the plan ([Cedar review 10:30](/Meetings/Cedar%20review%2010-30.md), "
        "[review](/Meetings/Cedar%20review%2010-30.md))."
    )
    decided = await client.patch(
        "/v1/vault/distillations/" + proposal["id"],
        json={
            "revision": proposal["revision"],
            "decisions": {c["id"]: "incoming" for c in proposal["conflicts"]},
        },
    )
    assert decided.status_code == 200, decided.text
    applied = await client.post("/v1/vault/distillations/" + proposal["id"] + "/apply")
    assert applied.status_code == 200 and applied.json()["status"] == "applied", applied.text
    assert (root / "Meetings/Cedar review 10-30.md").exists()
    assert "[Cedar review](/Meetings/Cedar%20review%2010-30.md)" in (root / "index.md").read_text()


async def test_relative_markdown_links_to_known_notes_become_vault_absolute(distillation_client):
    client, root, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][0]["lines"][0]["after"] = (
        "## Summary\n[Nora](../People/nora-vale#Assignments) and [Eli](../People/eli-brook.md).\n"
        "[Section](#summary) and [Guide](https://example.test/guide).\n"
    )
    value["changes"][1]["lines"][0]["after"] = "[Cedar](./cedar-pilot.md) is preparing the plan."
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == []
    text = meeting_text(proposal)
    assert "[Nora](/People/nora-vale.md#Assignments) and [Eli](/People/eli-brook.md)." in text
    assert "[Section](#summary) and [Guide](https://example.test/guide)." in text
    assert proposal["changes"][1]["lines"][0]["after"].startswith(
        "[Cedar](/Projects/cedar-pilot.md)"
    )
    proposal_id = "/v1/vault/distillations/" + proposal["id"]
    decided = await client.patch(
        proposal_id,
        json={
            "revision": proposal["revision"],
            "decisions": {c["id"]: "incoming" for c in proposal["conflicts"]},
        },
    )
    assert decided.status_code == 200, decided.text
    applied = await client.post(proposal_id + "/apply")
    assert applied.status_code == 200 and applied.json()["status"] == "applied", applied.text
    assert (
        "[Nora](/People/nora-vale.md#Assignments)"
        in (root / "Meetings/cedar-review.md").read_text()
    )


@pytest.mark.parametrize(
    "target", ["../People/unknown", "../../People/nora-vale.md", "nora-vale.md"]
)
async def test_a_relative_link_without_a_vault_target_is_still_refused(distillation_client, target):
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][0]["lines"][0]["after"] = f"[Nora]({target})"
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "failed"
    assert proposal["error"] == {"code": "new_links_must_be_vault_absolute"}


@pytest.mark.parametrize(
    ("path", "target", "kind", "code"),
    [
        ("/People/eli-brook.md", "/People/eli-brook.md#identity", "contact", "vault_path_refused"),
        ("Peo:ple/eli-brook.md", "/Peo:ple/eli-brook.md#identity", "contact", "vault_path_refused"),
        ("People/eli:brook.md", "/People/eli:brook.md", "undeclared", "type_or_role_not_writable"),
    ],
)
async def test_a_link_to_a_dropped_draft_keeps_its_label_and_the_meeting(
    distillation_client, path, target, kind, code
):
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][2]["path"] = path
    value["changes"][2]["properties"][0]["after"] = kind
    line = value["changes"][0]["lines"][0]
    line["after"] = line["after"].replace("/People/eli-brook.md", target)
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == [{"path": path, "code": code}]
    assert "[Nora Vale](/People/nora-vale.md), Eli Brook." in meeting_text(proposal)
    assert len(proposal["changes"]) == 2
    assert any(c["property"] == "kickoff" for c in proposal["conflicts"])


async def test_a_refused_meeting_path_still_prevents_preparation(distillation_client):
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][0]["path"] = "/Meetings/cedar-review.md"
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "failed"
    assert proposal["error"] == {"code": "vault_path_refused"}
    assert proposal["changes"] == []


async def test_a_link_to_an_existing_note_survives_a_refused_draft_at_its_path(distillation_client):
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][2]["path"] = "/People/nora-vale.md"
    line = value["changes"][0]["lines"][0]
    line["after"] = line["after"].replace("[Eli Brook](/People/eli-brook.md)", "Eli Brook")
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == [{"path": "/People/nora-vale.md", "code": "vault_path_refused"}]
    assert "[Nora Vale](/People/nora-vale.md), Eli Brook." in meeting_text(proposal)


@pytest.mark.parametrize(
    "path",
    [
        "/People/eli-brook.md",
        "People/.eli-brook.md",
        "People/../eli-brook.md",
        "Peo:ple/eli-brook.md",
        # Repaired, it would name an existing note: never a new target.
        "People/nora:vale.md",
    ],
)
async def test_an_unsafe_new_note_path_is_still_refused(distillation_client, path):
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["changes"][2]["path"] = path
    # Only the path is under test: the meeting names Eli without a link.
    meeting_lines = value["changes"][0]["lines"][0]
    meeting_lines["after"] = meeting_lines["after"].replace(
        "[Eli Brook](/People/eli-brook.md)", "Eli Brook"
    )
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert proposal["dropped"] == [{"path": path, "code": "vault_path_refused"}]
    assert [c["path"] for c in proposal["changes"]] == [
        "Meetings/cedar-review.md",
        "Projects/cedar-pilot.md",
    ]


async def test_an_invented_quote_is_removed_and_what_only_it_supports_dropped(
    distillation_client,
):
    # Recorded: the model cited a sentence nobody said.
    client, _, meeting, responses, _, _, _ = distillation_client
    value = answer()
    value["quotes"].append(
        {"id": "q9", "at_ms": 1000, "speaker": "Nora", "text": "The pilot is cancelled."}
    )
    value["changes"][0]["lines"][0]["quote_ids"] = ["q1", "q9"]
    for patch in [*value["changes"][1]["properties"], *value["changes"][1]["lines"]]:
        patch["quote_ids"] = ["q9"]
    responses.append(value)
    proposal = await prepare(client, meeting)
    assert proposal["status"] == "proposed", proposal["error"]
    assert [q["id"] for q in proposal["quotes"]] == ["q1"]
    assert proposal["dropped"] == [
        {"path": "Projects/cedar-pilot.md", "code": "quote_not_in_transcript"}
    ]
    assert proposal["conflicts"] == []
    assert [c["path"] for c in proposal["changes"]] == [
        "Meetings/cedar-review.md",
        "People/eli-brook.md",
    ]
    assert proposal["changes"][0]["lines"][0]["quote_ids"] == ["q1"]
    assert "The pilot is cancelled." not in str(proposal)
