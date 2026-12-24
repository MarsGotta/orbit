"""The dry run's stand-ins for checks 27 and 28: what Orbit and the test hub
would have done, replayed from dry-run-examples/<example>/folders.json and
queue.json.

The run's folder, its files and the Trash are real directories of the dry
run's Mac home, made and removed by mac_folders.py itself; only what Orbit's
helper would have changed in them after each request (`effects`) is applied
here, as the hub's journal of that request is replayed. The real readers run
first against the dry run's own hub, which no agent ever reaches: they must
find nothing.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import mac_folders
from interface import StepFailed


class DryJournal:
    """The hub's journal of file changes, one request at a time, in the
    order the run asks them."""

    def __init__(self, example, home: Path, run: str, real_end, real_changes):
        self.asks = list(example.json("folders.json")["asks"].items())
        self.home, self.run = home, run
        self.real_end, self.real_changes = real_end, real_changes

    @property
    def folder(self) -> Path:
        return self.home / "Documents" / mac_folders.folder_name(self.run)

    def end(self) -> int:
        return self.real_end()

    def changes(self, after: int) -> list[dict]:
        if self.real_changes(after):
            raise StepFailed("the dry run's hub journaled a file change no agent asked for")
        if not self.asks:
            raise StepFailed("the dry run has no journal left for this request")
        _, ask = self.asks.pop(0)
        for effect in ask["effects"]:
            self._apply(*effect)
        text = json.dumps(ask["journal"])
        text = text.replace("{folder}", str(self.folder)).replace("{home}", str(self.home))
        return json.loads(text.replace("{run}", self.run))

    def _apply(self, kind: str, path: str, value: str | None = None) -> None:
        target = self.folder / path.replace("{run}", self.run)
        if kind == "write":
            target.write_text(value, encoding="utf-8")
        elif kind == "append_line":
            with target.open("a", encoding="utf-8") as file:
                file.write("\n" + value)
        elif kind == "mkdir":
            target.mkdir()
        elif kind == "move":
            target.rename(self.folder / value)
        elif kind == "trash":
            (self.home / ".Trash").mkdir(exist_ok=True)
            shutil.move(target, self.home / ".Trash" / target.name)
        else:
            raise ValueError(f"unknown effect {kind}")


class DryFrames:
    """The hub's chat frames with the Mac, which no Mac reaches in the dry run."""

    def __init__(self, example, real):
        self.frames = example.json("queue.json")["frames"]
        self.real = real

    def __call__(self, ids: set[str]) -> list[dict]:
        if self.real(ids):
            raise StepFailed("the dry run's hub passed chat frames of check 28's turns")
        return self.frames


def panel_key(system, action: str, text: str | None) -> dict:
    """The folder panel of Orbit's helper: its list, «Go to folder», closed."""
    example = system.example
    panel = getattr(example, "panel", "list")
    if action == "focus":
        focused = "AXTextField" if panel == "goto" else "AXOutline"
        return {"front": panel != "closed", "focused": focused, "subrole": "none"}
    if action == "goto" and example.json("folders.json").get("goto_field", True):
        example.panel = "goto"
    elif action == "text":
        example.panel_path = getattr(example, "panel_path", "") + text
    elif action == "return":
        example.panel = "list" if panel == "goto" else "closed"
    elif action == "escape":
        example.panel = "closed"
    return {"posted": True}


def install(test, example, home: Path) -> None:
    # A Mac's home has its Documents; the dry run's begins empty.
    (home / "Documents").mkdir(parents=True, exist_ok=True)
    journal = DryJournal(example, home, test.directory.name, test.journal_end, test.journal_changes)
    test.journal_end, test.journal_changes = journal.end, journal.changes
    test.hub_frames = DryFrames(example, test.hub_frames)
