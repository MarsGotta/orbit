"""The Mac side of check 27: the run's own folder in ~/Documents, the macOS
panel that adds it, what its disk holds, and its cleanup. Python 3.9.

The folder is the run's alone, named with the run's id, inside Documents on
purpose: Documents is a place macOS protects, where the check measures that
the folder's permission lets the assistant change it. Nothing else of
Documents is listed, read or changed; of the Trash only the names this run
sent there, each with the run's id in it, are looked at and removed. No other
name of either ever leaves the Mac.

The panel is Orbit's own «Añadir carpeta», shown by its helper OrbitNative:
Orbit Pruebas Teclas (keys.swift) sends it ⌘⇧G, the folder's path and Return,
then Return on «Añadir carpeta», each key once its field has the focus. The
evidence of the panel is the daemon listing the folder (FOLDER_WAITS).
"""

from __future__ import annotations

import hashlib
import json
import shutil

from mac_controls import MacFailure

PREFIX = "Orbit Pruebas carpetas "
# The run's invented files: one to move over, one that is there, one to throw away.
FILES = {
    "acta.txt": "Invented minutes of the Maple garden: watering on Tuesdays.\n",
    "plan.txt": "Invented plan of the Maple garden: tomatoes and basil.\n",
}
TRASHED = "borrador {run}.txt"
TRASHED_TEXT = "Invented draft to throw away.\n"
# Roles of a field that takes typing. The panel's own search field has the
# subrole AXSearchField: «Go to folder»'s field is told apart by it.
TEXT_ROLES = ("AXTextField", "AXComboBox", "AXTextArea")
SEARCH = "AXSearchField"
# How long the panel takes to show a field once its key is pressed. Provisional:
# not measured; AppKit animates a sheet in about a third of a second.
PANEL_S = 10
# One key event carries a short string: CGEventKeyboardSetUnicodeString keeps
# about 20 UTF-16 units of one event, so the path goes in pieces of 20. The
# limit is the commonly reported one, not measured on the run's Mac.
TYPED_UNITS = 20
# The largest file of the run whose text comes back: the run's are a line or two.
MAX_TEXT_BYTES = 4096


def folder_name(run: str) -> str:
    return PREFIX + run


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _chunks(text: str):
    piece = ""
    for character in text:
        if len((piece + character).encode("utf-16-le")) // 2 > TYPED_UNITS:
            yield piece
            piece = ""
        piece += character
    if piece:
        yield piece


def _own(run: str, names) -> list:
    """The Trash names of this run only: direct children, with its id in them."""
    for name in names:
        if run not in name or "/" in name or name in (".", ".."):
            raise MacFailure(f"«{name}» is not a name this run sent to the Trash")
    return list(names)


def _private(action: str, cause: OSError) -> MacFailure:
    return MacFailure(
        f"{action}: {cause.strerror} (errno {cause.errno}); macOS keeps Documents and the "
        "Trash from a session without access to them: give Remote Login full disk access "
        "(System Settings › General › Sharing › Remote Login)"
    )


class MacFolders:
    def _folder(self, run: str):
        return self.paths.documents / folder_name(run)

    def folders_prepare(self, run: str) -> dict:
        folder = self._folder(run)
        try:
            folder.mkdir(mode=0o700)
            for name, text in FILES.items():
                (folder / name).write_text(text, encoding="utf-8")
            (folder / TRASHED.format(run=run)).write_text(TRASHED_TEXT, encoding="utf-8")
        except FileExistsError:
            raise MacFailure(f"«{folder.name}» already exists in Documents") from None
        except FileNotFoundError:
            raise MacFailure(f"there is no {folder.parent} to make the run's folder in") from None
        except PermissionError as cause:
            raise _private("the run's folder in Documents could not be made", cause) from None
        return {"folder": str(folder), "name": folder.name, "trashed": TRASHED.format(run=run)}

    def folders_disk(self, run: str, trashed) -> dict:
        """What the run's folder holds, by relative path, and which of the
        run's Trash names are there."""
        folder = self._folder(run)
        try:
            entries = {}
            if folder.is_dir():
                for path in sorted(folder.rglob("*")):
                    entries[path.relative_to(folder).as_posix()] = self._entry(path)
            trash = {}
            for name in _own(run, trashed):
                path = self._in_trash(name)
                trash[name] = _sha(path) if path is not None and path.is_file() else None
        except PermissionError as cause:
            raise _private("the run's folder or the Trash could not be read", cause) from None
        return {"exists": folder.is_dir(), "entries": entries, "trash": trash}

    def _in_trash(self, name: str):
        """Where in the Trash the run's item `name` is: the home Trash or
        iCloud Drive's, as macOS chose by volume; None when in neither."""
        for place in self.paths.trash_places:
            if (place / name).exists():
                return place / name
        return None

    @staticmethod
    def _entry(path) -> dict:
        if path.is_dir():
            return {"kind": "folder"}
        data = path.read_bytes()
        entry = {"kind": "file", "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        if len(data) <= MAX_TEXT_BYTES:
            entry["text"] = data.decode("utf-8", errors="replace")
        return entry

    def folders_cleanup(self, run: str, trashed) -> dict:
        """Removes the run's folder and the run's names from the Trash, nothing else."""
        folder = self._folder(run)
        removed, left = [], []
        try:
            if folder.is_dir():
                shutil.rmtree(folder)
            for name in _own(run, trashed):
                for place in self.paths.trash_places:
                    path = place / name
                    if path.is_dir():
                        shutil.rmtree(path)
                    elif path.exists():
                        path.unlink()
                (left if self._in_trash(name) is not None else removed).append(name)
        except PermissionError as cause:
            raise _private(
                "the run's folder or its Trash items could not be removed", cause
            ) from None
        return {"folder_removed": not folder.exists(), "trash_removed": removed, "trash_left": left}

    def folders(self, action: str, run: str, data: str | None = None) -> dict:
        """One action of check 27 on the run's folder; `data` names its Trash items."""
        if action in ("prepare", "pick") and data is None:
            return getattr(self, f"folders_{action}")(run)
        if action in ("disk", "cleanup") and data is not None:
            return getattr(self, f"folders_{action}")(run, json.loads(data))
        raise MacFailure(f"unknown folders action: {action}")

    def _helper_pid(self) -> int:
        helper = str(self.paths.app / "Contents" / "MacOS" / "OrbitNative")
        pids = [pid for pid, command in self.system.processes() if command == helper]
        if len(pids) != 1:
            raise MacFailure(f"there are {len(pids)} processes of {helper}, not one")
        return pids[0]

    def _panel_focus(self, pid: int, wanted, what: str, seen: list) -> None:
        start = self.system.now()
        while True:
            focus = self.native_key("focus", pid=pid)
            if not seen or seen[-1] != focus:
                seen.append(focus)
            if wanted(focus):
                return
            if self.system.now() - start >= PANEL_S:
                raise MacFailure(f"the folder panel did not show {what} within {PANEL_S} s")
            self.system.pause(0.2)

    def folders_pick(self, run: str) -> dict:
        """«Añadir carpeta»'s panel, already open: goes to the run's folder and adds it."""
        helper, seen = self._helper_pid(), []

        def going(focus):
            return focus.get("focused") in TEXT_ROLES and focus.get("subrole") != SEARCH

        try:
            # In front with a focused element: the panel, ready for its keys.
            self._panel_focus(
                helper,
                lambda f: f.get("front") is True and f.get("focused") != "none",
                "itself in front",
                seen,
            )
            self.native_key("goto", pid=helper)
            self._panel_focus(helper, going, "its «Go to folder» field", seen)
            for piece in _chunks(f"~/Documents/{folder_name(run)}"):
                self.native_key("text", piece, pid=helper)
            self.native_key("return", pid=helper)
            self._panel_focus(helper, lambda f: not going(f), "the folder", seen)
            self.native_key("return", pid=helper)
        except MacFailure as cause:
            # A panel left open would hold «Añadir carpeta» for the rest of the run.
            for _ in range(2):
                try:
                    self.native_key("escape", pid=helper)
                except MacFailure:
                    break
            raise MacFailure(f"{cause}; focus seen: {json.dumps(seen)}") from None
        return {"focus": seen}


def _folders(mac, rest: list) -> dict:
    if 2 <= len(rest) <= 3:
        return mac.folders(*rest)
    raise MacFailure(f"unknown folders action: {' '.join(rest)[:80]}")


COMMANDS = {"folders": _folders}


# ── What the daemon says of the folder (its `control` topic) ────────────────


def _listed(state: dict, name: str):
    known = (state.get("control") or {}).get("value") or {}
    folders = known.get("folders") or {}
    if (state.get("control") or {}).get("state") != "present" or folders.get("state") != "present":
        state["seen"] = f"the folders are «{folders.get('state')}»"
        return None, False
    found = [f for f in folders.get("value") or [] if f.get("path", "").endswith("/" + name)]
    return (found[0] if found else None), True


def folder_added(state: dict, name):
    folder, known = _listed(state, name)
    if folder is None:
        if known:
            state["seen"] = f"«{name}» is not among the folders"
        return None
    access = folder.get("access") or {}
    if access.get("state") == "unavailable":
        raise MacFailure(f"«{name}» was added but does not open: {json.dumps(access)}")
    if access.get("state") != "accessible":
        state["seen"] = f"«{name}» is «{access.get('state')}»"
        return None
    return {"id": folder.get("id"), "level": folder.get("level")}


def folder_level(state: dict, argument):
    wanted = json.loads(argument)
    folder, _ = _listed(state, wanted["name"])
    if folder is None:
        raise MacFailure(f"«{wanted['name']}» is no longer among the folders")
    level_state = folder.get("level_state") or {}
    if level_state.get("state") in ("refused", "stored_unreadable"):
        raise MacFailure(f"the level did not change: {json.dumps(level_state)}")
    if folder.get("level") == wanted["level"] and not level_state:
        return {"level": folder["level"]}
    state["seen"] = f"level «{folder.get('level')}», {json.dumps(level_state)}"
    return None


def folder_removed(state: dict, name):
    folder, known = _listed(state, name)
    if known and folder is None:
        return {"removed": True}
    if folder is not None:
        state["seen"] = f"«{name}» is still among the folders"
    return None


FOLDER_WAITS = {
    "folder-added": (("control",), folder_added, None),
    "folder-level": (("control",), folder_level, None),
    "folder-removed": (("control",), folder_removed, None),
}
