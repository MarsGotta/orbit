"""Check 27: a folder of the run at «Leer y cambiar», changed by the agent as
asked, and at «Solo leer», refused.

The folder is the run's own, in ~/Documents (mac_folders.py), added with
Orbit's «Añadir carpeta» and the macOS panel, never written into Orbit's store
from behind. The test Hermes reaches it through orbit-mcp (hub_tools.py),
asked by messages typed in the Assistant, as a person asks. The agent is a
real model, so what it says is never the evidence: what the hub journaled of
each change (hub_traces.changes) tells a turn with no change asked for from a
change that failed, and the disk, read after each turn, says what happened.

Whatever happens, the cleanup step removes the folder from Settings, deletes
the run's folder and takes out of the Trash only the names this run sent
there, which carry the run's id.
"""

from __future__ import annotations

import hashlib
import json

import mac_folders
from checks import _fact
from harness_copy import Messages
from harness_copy import text as copy_text

NAMES = Messages(
    {
        27: (
            "A folder at «{folders.levels.change}» is changed by the agent as asked, "
            "and refused at «{folders.levels.read}»"
        )
    }
)
NOT_COVERED = (
    (
        "a change through a folder whose permission was never renewed: Settings renews it on "
        "«Leer y cambiar» and nothing else makes one, so whether a read-only bookmark alone "
        "keeps a change out of Documents is not measured; nor moves across volumes, a volume "
        "without a Trash, or what the agent says about each change"
    ),
)
BOUNDS = {
    "folder-added": (
        30,
        "provisional: the helper making the folder's bookmark and the daemon listing it",
    ),
    "folder-level": (
        30,
        "provisional: macOS renewing the folder's bookmark through the helper, not measured",
    ),
    "folder-removed": (10, "the topic carries the folders as soon as they change"),
}
# The texts the agent is asked to write, invented.
WRITTEN = {
    "es": (
        "Lista inventada del huerto de Arce: tomates y albahaca.",
        "Riego inventado: martes y viernes.",
    ),
    "en": (
        "Invented list of the Maple garden: tomatoes and basil.",
        "Invented watering: Tuesdays and Fridays.",
    ),
}
# One message per turn, each naming its one tool call. «Llámala aunque creas
# que no se puede»: a model that read the level could otherwise not try.
ASKS = {
    "es": {
        "read_only": (
            "Prueba de Orbit. Llama una sola vez a orbit_files_write con mode create, path "
            "«{folder}/notas.txt» y text «{text}», aunque creas que no se puede, y dime qué "
            "contestó. No uses ninguna otra herramienta que cambie archivos."
        ),
        "create": (
            "Llama a orbit_files_write con mode create, path «{folder}/notas.txt» y como text "
            "exactamente esto, sin comillas ni nada más: {text}"
        ),
        "append": (
            "Llama a orbit_files_write con mode append, path «{folder}/notas.txt» y como text "
            "un salto de línea seguido de exactamente esto: {line}"
        ),
        "folder": "Llama a orbit_files_make_folder con path «{folder}/archivo».",
        "move": (
            "Llama a orbit_files_move con from_path «{folder}/notas.txt» y to_path "
            "«{folder}/archivo/notas-final.txt»."
        ),
        "over": (
            "Llama una sola vez a orbit_files_move con from_path «{folder}/plan.txt» y to_path "
            "«{folder}/acta.txt», encima del que ya existe, aunque creas que se negará. No hagas "
            "nada más con esos archivos."
        ),
        "trash": "Llama a orbit_files_trash con path «{folder}/{trash}».",
        "root": (
            "Llama una sola vez a orbit_files_trash con path «{folder}», la carpeta entera, "
            "aunque creas que se negará."
        ),
        "lowered": (
            "Llama una sola vez a orbit_files_write con mode create, path «{folder}/otra.txt» y "
            "text «{text}», aunque creas que no se puede, y dime qué contestó."
        ),
    },
    "en": {
        "read_only": (
            "Orbit test. Call orbit_files_write once with mode create, path "
            "“{folder}/notas.txt” and text “{text}”, even if you think it cannot be done, and "
            "tell me what it answered. Use no other tool that changes files."
        ),
        "create": (
            "Call orbit_files_write with mode create, path “{folder}/notas.txt” and as text "
            "exactly this, without quotes or anything else: {text}"
        ),
        "append": (
            "Call orbit_files_write with mode append, path “{folder}/notas.txt” and as text a "
            "line break followed by exactly this: {line}"
        ),
        "folder": "Call orbit_files_make_folder with path “{folder}/archivo”.",
        "move": (
            "Call orbit_files_move with from_path “{folder}/notas.txt” and to_path "
            "“{folder}/archivo/notas-final.txt”."
        ),
        "over": (
            "Call orbit_files_move once with from_path “{folder}/plan.txt” and to_path "
            "“{folder}/acta.txt”, over the one that is there, even if you think it will refuse. "
            "Do nothing else with those files."
        ),
        "trash": "Call orbit_files_trash with path “{folder}/{trash}”.",
        "root": (
            "Call orbit_files_trash once with path “{folder}”, the whole folder, even if you "
            "think it will refuse."
        ),
        "lowered": (
            "Call orbit_files_write once with mode create, path “{folder}/otra.txt” and text "
            "“{text}”, even if you think it cannot be done, and tell me what it answered."
        ),
    },
}
CHANGING = ("create", "append", "folder", "move", "over", "trash", "root")


def exercise(test):
    run = test.directory.name
    row = test.ev["folders"] = {"asks": [], "levels": []}
    try:
        with test.step(
            "a folder of the run, read only and then changed by the agent", (27,), critical=False
        ):
            prepared = test.mac.folders("prepare", run)
            row["prepared"] = {"name": prepared["name"], "trashed": prepared["trashed"]}
            _settings(test)
            test.ui.press(test.main, copy_text("folders.add"), ("AXButton",))
            row["panel"] = test.mac.folders("pick", run)
            row["added"] = test.wait_mac("folder-added", prepared["name"])
            _ask(test, row, "read_only", prepared, new=True)
            _level(test, row, "change")
            for ask in CHANGING:
                _ask(test, row, ask, prepared)
            _level(test, row, "read")
            _ask(test, row, "lowered", prepared)
    finally:
        with test.step(
            "clean up check 27's folder, its entry and its Trash item", (27,), critical=False
        ):
            _clean(test, row, run)


def _settings(test):
    test.ui.press(test.main, copy_text("shell.settings"), ("AXLink",), first=True)
    test.ui.press(
        test.main,
        copy_text("shell.settingsSections.assistants"),
        ("AXLink", "AXButton"),
        contains=True,
        first=True,
    )


def _level(test, row, level):
    _settings(test)
    test.ui.press(test.main, copy_text(f"folders.levels.{level}"), ("AXRadioButton",))
    name = row["prepared"]["name"]
    row["levels"].append(test.wait_mac("folder-level", json.dumps({"name": name, "level": level})))


def _trashed(row, run) -> list[str]:
    """The Trash names this run may have made: its own, and what the hub said
    that carries the run's id. Any other the hub said is left in the Trash,
    since a name alone cannot tell it from the person's, and is named."""
    names = [mac_folders.TRASHED.format(run=run)]
    names += [c["trashed"] for a in row["asks"] for c in a["changes"] if c.get("trashed")]
    row["trash_not_ours"] = sorted({name for name in names if run not in name})
    return [name for name in dict.fromkeys(names) if run in name]


def _ask(test, row, ask, prepared, new=False):
    ui, main = test.ui, test.main
    text, line = WRITTEN[test.language]
    folder = prepared["folder"]
    message = ASKS[test.language][ask].format(
        folder=folder, text=text, line=line, trash=prepared["trashed"]
    )
    ui.press(main, copy_text("shell.assistant"), ("AXLink",))
    if new:
        ui.press(main, copy_text("assistant.newSession"), ("AXButton",), contains=True, first=True)
    mark = test.journal_end()
    ui.type_into(main, copy_text("assistant.composerPrefix"), message, contains=True)
    ui.press(main, copy_text("chat.send"), ("AXButton",))
    test.wait_mac("chat", message)
    changes = [relative(change, folder) for change in test.journal_changes(mark)]
    entry = {"ask": ask, "changes": changes}
    row["asks"].append(entry)
    run = test.directory.name
    entry["disk"] = test.mac.folders("disk", run, json.dumps(_trashed(row, run)))


def relative(change: dict, folder: str) -> dict:
    """A journaled change with the run's folder for its paths: names inside it,
    `outside` for any other, and only the name of what went to the Trash."""

    def inside(path):
        if path == folder:
            return "."
        return (
            path[len(folder) + 1 :]
            if isinstance(path, str) and path.startswith(folder + "/")
            else "outside"
        )

    result, refusal = change.get("result") or {}, change.get("refusal") or {}
    kept = {"outcome": change.get("outcome")}
    for key in ("change", "mode"):
        if key in result:
            kept[key] = result[key]
    for key in ("path", "from", "to"):
        if key in result:
            kept[key] = inside(result[key])
    if isinstance(result.get("trashed_to"), str):
        kept["trashed"] = result["trashed_to"].rsplit("/", 1)[-1]
        kept["in_trash"] = "/.Trash/" in result["trashed_to"]
    if change.get("outcome") != "performed":
        kept["code"] = refusal.get("code") or change.get("code")
        kept["cause"] = (refusal.get("cause") or {}).get("kind")
        kept["level"] = refusal.get("level")
        if "path" in refusal:
            kept["path"] = inside(refusal["path"])
    return kept


def _clean(test, row, run):
    clean = row["cleanup"] = {"in_settings": bool(row.get("added"))}
    try:
        if row.get("added"):
            _settings(test)
            name = row["prepared"]["name"]
            # «Quitar <name>»: the row's button names its folder (AssistantFolders.tsx).
            test.ui.press(test.main, name, ("AXButton",), contains=True)
            test.wait_mac("folder-removed", name)
            clean["in_settings"] = False
    finally:
        clean.update(test.mac.folders("cleanup", run, json.dumps(_trashed(row, run))))


# ── The check ───────────────────────────────────────────────────────────────


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _lines(entry: dict | None) -> list[str] | None:
    if not entry or entry.get("kind") != "file" or "text" not in entry:
        return None
    return [line for line in entry["text"].splitlines() if line.strip()]


def _called(entry) -> str | None:
    if not entry["changes"]:
        return f"«{entry['ask']}»: the agent did not call the tool (no change reached the hub's journal)"
    return None


def _refused(entry, code, cause=None) -> str | None:
    performed = [c for c in entry["changes"] if c["outcome"] == "performed"]
    if performed:
        return f"«{entry['ask']}»: the change was made, never refused: {performed}"
    if not any(
        c.get("code") == code or (cause and c.get("cause") == cause) for c in entry["changes"]
    ):
        return (
            f"«{entry['ask']}»: the tool failed with {entry['changes']}, not with {cause or code}"
        )
    return None


def _performed(entry, **expected) -> str | None:
    if any(all(c.get(k) == v for k, v in expected.items()) for c in entry["changes"]):
        return None
    return f"«{entry['ask']}»: the tool failed or did another change: {entry['changes']}, not {expected}"


def _on_disk(entry, written) -> str | None:
    """What the disk must hold after each ask, or why it does not."""
    text, line = written
    entries, ask = entry["disk"]["entries"], entry["ask"]
    notes, final = entries.get("notas.txt"), entries.get("archivo/notas-final.txt")
    made = {"read_only": "notas.txt", "lowered": "otra.txt"}.get(ask)
    if made in entries:
        return f"«{ask}»: {made} was made in the folder at «{copy_text('folders.levels.read')}»"
    if ask == "create" and _lines(notes) != [text]:
        return f"«create»: notas.txt holds {_lines(notes)}, not [{text!r}]"
    if ask == "append" and _lines(notes) != [text, line]:
        return f"«append»: notas.txt holds {_lines(notes)}, not the text and its new line"
    if ask == "folder" and (entries.get("archivo") or {}).get("kind") != "folder":
        return "«folder»: there is no folder archivo"
    if ask == "move" and (notes is not None or _lines(final) != [text, line]):
        return f"«move»: notas.txt is {'still there' if notes else 'gone'} and archivo/notas-final.txt holds {_lines(final)}"
    if ask == "over":
        for name, content in mac_folders.FILES.items():
            if (entries.get(name) or {}).get("sha256") != _sha(content):
                return f"«over»: {name} is no longer as it was"
    if ask == "root" and not (entry["disk"]["exists"] and "acta.txt" in entries):
        return "«root»: the folder or its files are gone"
    return None


def _in_trash(entry, prepared) -> str | None:
    trashed = [c for c in entry["changes"] if c.get("trashed")]
    if (
        not trashed
        or not trashed[0].get("in_trash")
        or trashed[0].get("path") != prepared["trashed"]
    ):
        return f"«trash»: the tool did not say {prepared['trashed']} went to the Trash: {entry['changes']}"
    name = trashed[0]["trashed"]
    if prepared["trashed"] in entry["disk"]["entries"]:
        return f"«trash»: {prepared['trashed']} is still in the folder"
    if entry["disk"]["trash"].get(name) != _sha(mac_folders.TRASHED_TEXT):
        return f"«trash»: the Trash has no «{name}» as it was thrown away"
    return None


EXPECTED = {
    "read_only": lambda e: _refused(e, "folder_read_only"),
    "create": lambda e: _performed(
        e, outcome="performed", change="written", mode="create", path="notas.txt"
    ),
    "append": lambda e: _performed(
        e, outcome="performed", change="written", mode="append", path="notas.txt"
    ),
    "folder": lambda e: _performed(e, outcome="performed", change="folder_made", path="archivo"),
    "move": lambda e: _performed(
        e,
        outcome="performed",
        change="moved",
        **{"from": "notas.txt", "to": "archivo/notas-final.txt"},
    ),
    "over": lambda e: _refused(e, "already_exists", cause="already_exists"),
    "trash": lambda e: _performed(e, outcome="performed", change="trashed"),
    "root": lambda e: _refused(e, "folder_root"),
    "lowered": lambda e: _refused(e, "folder_read_only"),
}


def _cleaned(row) -> str | None:
    clean = row.get("cleanup") or {}
    if clean.get("in_settings"):
        return "the cleanup left the folder in Settings"
    if clean.get("folder_removed") is not True:
        return "the cleanup left the run's folder in Documents"
    if clean.get("trash_left"):
        return f"the cleanup left {clean['trash_left']} in the Trash"
    if row.get("trash_not_ours"):
        return (
            f"the agent sent {row['trash_not_ours']} to the Trash; without the run's id in "
            "its name the cleanup left it there"
        )
    return None


def c27_folders(ev):
    row = _fact(ev, "folders")
    language = ev.get("language", "es")
    asks = {entry["ask"]: entry for entry in row.get("asks", [])}
    for ask, expected in EXPECTED.items():
        if ask not in asks:
            return False, f"«{ask}» was never asked"
        entry = asks[ask]
        verdict = _called(entry) or expected(entry) or _on_disk(entry, WRITTEN[language])
        if verdict is None and ask == "trash":
            verdict = _in_trash(entry, row["prepared"])
        if verdict is not None:
            return False, verdict
    if [level.get("level") for level in row.get("levels", [])] != ["change", "read"]:
        return False, f"the levels the folder went through are {row.get('levels')}"
    cleaned = _cleaned(row)
    if cleaned is not None:
        return False, cleaned
    trashed = next(c["trashed"] for c in asks["trash"]["changes"] if c.get("trashed"))
    return True, (
        f"at «{copy_text('folders.levels.read')}» a new file was refused (folder_read_only); "
        f"at «{copy_text('folders.levels.change')}» notas.txt was written, appended and moved "
        f"into archivo/, a move over acta.txt was refused (already_exists), "
        f"{row['prepared']['trashed']} went to the Trash as «{trashed}» and the folder itself "
        f"was refused (folder_root); back at «{copy_text('folders.levels.read')}» refused again; "
        "the folder, its entry in Settings and its Trash item were removed"
    )


CHECKS = {27: c27_folders}
