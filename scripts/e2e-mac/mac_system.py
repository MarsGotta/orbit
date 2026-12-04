"""The Mac's commands and processes for the real test's Mac side: run a
command, list the processes, signal one and wait on its exit, the clock.

`Mac` (mac.py) takes a `System`; the dry run swaps in one that answers like a
Mac would. Copied to the Mac with mac.py, which imports it; runs with the
Mac's python3, so it stays within Python 3.9.
"""

from __future__ import annotations

import json
import os
import re
import select
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from mac_controls import MacFailure

BLACKHOLE = "BlackHole 2ch"


def is_builtin_audio(name: str) -> bool:
    return any(
        part in name.casefold()
        for part in ("macbook", "built-in", "internal", "integrad", "interno")
    )


class System:
    def run(self, *command: str) -> tuple[int, str, str]:
        """Runs a command to its end: exit code, stdout and stderr."""
        done = subprocess.run(list(command), capture_output=True, text=True, check=False)
        return done.returncode, done.stdout, done.stderr

    def run_checked(self, *command: str) -> str:
        code, output, errors = self.run(*command)
        if code != 0:
            raise MacFailure(f"«{command[0]}» exited with {code}: {errors.strip()[:300]}")
        return output

    def has_command(self, name: str) -> bool:
        return shutil.which(name) is not None

    def say_output_id(self, name: str) -> str:
        # macOS 27.2 can crash when say compares an output name to a shorter name.
        listing = self.run_checked("say", "-a", "?")
        devices = {}
        for line in listing.splitlines():
            fields = line.strip().split(None, 1)
            if len(fields) == 2 and re.fullmatch(r"[0-9]+", fields[0]):
                device_id, device_name = fields
                devices.setdefault(device_name, device_id)
        if name not in devices:
            raise MacFailure(f"«{name}» is missing from say -a ?; listed outputs: {list(devices)}")
        return devices[name]

    def prepared_say_output_id(self, path: Path) -> str:
        try:
            device_id = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            raise MacFailure(
                f"prepare must resolve the «{BLACKHOLE}» output before speech"
            ) from None
        if not re.fullmatch(r"[0-9]+", device_id):
            raise MacFailure(f"the prepared «{BLACKHOLE}» output ID is invalid; run prepare again")
        return device_id

    def audio_devices(self, direction: str) -> dict[str, str]:
        listing = self.run_checked("SwitchAudioSource", "-a", "-t", direction, "-f", "cli")
        devices = {}
        for line in listing.splitlines():
            # The last field is the UID, which can itself contain commas.
            match = re.fullmatch(rf"(.+),{direction},([0-9]+),.*", line)
            if match:
                name, device_id = match.groups()
                devices.setdefault(name, device_id)
        return devices

    def select_audio_device(self, direction: str, device_id: str) -> None:
        self.run_checked("SwitchAudioSource", "-t", direction, "-i", device_id)

    def current_audio_device(self, direction: str) -> str:
        return self.run_checked("SwitchAudioSource", "-c", "-t", direction).strip()

    def restore_audio_device(self, direction: str, previous: str) -> tuple[str, str | None]:
        devices = self.audio_devices(direction)
        if previous not in devices:
            cause = (
                f"«{previous}» output disconnected"
                if direction == "output"
                else f"«{previous}» is no longer connected"
            )
        elif direction == "output" and previous.casefold().startswith("blackhole"):
            cause = f"previous output «{previous}» is a BlackHole device"
        else:
            try:
                self.select_audio_device(direction, devices[previous])
                if self.current_audio_device(direction) == previous:
                    return previous, None
                cause = f"«{previous}» {direction} did not become current"
            except MacFailure as failure:
                cause = f"could not restore «{previous}» {direction}: {failure}"
            devices = self.audio_devices(direction)

        physical = {
            name: ident
            for name, ident in devices.items()
            if not name.casefold().startswith("blackhole")
        }
        effects = ""
        if direction == "output":
            code, name, _ = self.run("SwitchAudioSource", "-c", "-t", "system")
            if code == 0:
                effects = name.strip()
        alternatives = dict.fromkeys(
            [effects, *(name for name in physical if is_builtin_audio(name))]
        )
        current = self.current_audio_device(direction)
        for name in alternatives:
            if name not in physical:
                continue
            if name != current:
                try:
                    self.select_audio_device(direction, physical[name])
                except MacFailure as failure:
                    cause += f". Could not select «{name}» ({failure})"
                current = self.current_audio_device(direction)
            if current == name:
                return name, f"{cause}. Using «{name}»"
        fallback = (
            "system-effects or built-in output" if direction == "output" else "built-in input"
        )
        detail = f"{cause}. No usable {fallback}. Listed {direction}s {list(devices)}"
        if current in physical:
            return current, f"{detail}. Keeping current {direction} «{current}»"
        raise MacFailure(f"{detail}. Current {direction} is still «{current}»")

    def processes(self) -> list[tuple[int, str]]:
        output = self.run_checked("ps", "-axo", "pid=,comm=")
        rows = []
        for line in output.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and parts[0].isdigit():
                rows.append((int(parts[0]), parts[1]))
        return rows

    def signal(self, pid: int, number: int) -> None:
        try:
            os.kill(pid, number)
        except ProcessLookupError:
            pass

    def wait_exit(self, pids: list[int], max_s: float) -> list[int]:
        """Waits on the exit of each process (kqueue NOTE_EXIT); returns the
        ones still alive at the bound."""
        queue = select.kqueue()
        alive = set()
        for pid in pids:
            event = select.kevent(
                pid,
                select.KQ_FILTER_PROC,
                select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                select.KQ_NOTE_EXIT,
            )
            try:
                queue.control([event], 0, 0)
                alive.add(pid)
            except ProcessLookupError:
                continue
        deadline = time.monotonic() + max_s
        while alive:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            for event in queue.control(None, len(alive), left):
                alive.discard(event.ident)
        queue.close()
        return sorted(alive)

    def now(self) -> float:
        return time.monotonic()

    def wall_ms(self) -> int:
        return int(time.time() * 1000)

    def pause(self, seconds: float) -> None:
        time.sleep(seconds)

    def local_time(self, seconds: float) -> time.struct_time:
        """The Mac's local time, the clock the app names a conversation by."""
        return time.localtime(seconds)

    def audio_state(self, logs, pid):
        latest = None
        for name in ("daemon.log.1", "daemon.log"):
            path = logs / name
            if not path.exists():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("event") != "acceptance_audio_state" or row.get("pid") != pid:
                    continue
                fields = row.get("fields", {})
                keys = ("privacy_stopped", "microphone", "system_audio", "playing")
                if all(fields.get(k) in ("true", "false") for k in keys):
                    latest = {k: fields[k] == "true" for k in keys}
        return latest

    @contextmanager
    def speaking(self, paths, text):
        # A finite passage lasts beyond these short native checks, with no
        # speaker output. The child is owned by this call and always reaped.
        passage = " ".join(f"{text} Passage {n}." for n in range(100))
        process = subprocess.Popen(
            ["say", "-a", self.prepared_say_output_id(paths.say_output), passage],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            yield process
            if process.poll() is not None:
                raise MacFailure("fixture speech ended before the native check completed")
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=10)

    @contextmanager
    def silent_output(self):
        outputs = self.audio_devices("output")
        if BLACKHOLE not in outputs:
            raise MacFailure(f"missing «{BLACKHOLE}» output; listed outputs: {list(outputs)}")
        previous = self.current_audio_device("output")
        if previous not in outputs:
            raise MacFailure(
                f"current «{previous}» output missing; listed outputs: {list(outputs)}"
            )
        restoration = {}
        failure = None
        try:
            self.select_audio_device("output", outputs[BLACKHOLE])
            observed = self.current_audio_device("output")
            if observed != BLACKHOLE:
                raise MacFailure("playback is not routed to BlackHole; no playback started")
            yield restoration
        except (MacFailure, OSError, ValueError, KeyError) as cause:
            failure = cause
            raise
        finally:
            _, note = self.restore_audio_device("output", previous)
            if note:
                if failure is not None:
                    raise MacFailure(f"{failure}. Audio restoration note · {note}") from failure
                restoration["output_restore_note"] = note

    def clear_clipboard(self):
        subprocess.run(["pbcopy"], input=b"", check=True, timeout=10)
