"""The test hub on the test profile of Hermes, whatever the operator's shell
exports.

orbit_hub/config.py (Settings.load) takes some values from the environment
over the hub's orbit.toml. The operator's shell may export production's: an
inherited ORBIT_HUB_PROFILE once made the test hub open its Hermes sessions
with the live profile, whose orbit-mcp is the published one. So the test hub
starts without them (`inherited`), and refuses to serve if the profile it
would ask Hermes for is not its orbit.toml's (`refusal`).
"""

from __future__ import annotations

import tomllib
from pathlib import Path

# Every variable Settings.load reads over orbit.toml; a test holds this to config.py.
CONFIG_OVERRIDES = ("ORBIT_HUB_PROFILE", "ORBIT_HUB_ASSISTANT_NAME")


def inherited(environment) -> dict[str, str]:
    """The operator's environment without CONFIG_OVERRIDES."""
    return {k: v for k, v in environment.items() if k not in CONFIG_OVERRIDES}


def refusal(settings, config: Path) -> str | None:
    """Why the hub would open Hermes sessions with a profile its orbit.toml
    does not name, or None. Checked before it serves: no turn of the test
    may reach another profile, whatever overrides the file."""
    with config.open("rb") as file:
        written = tomllib.load(file).get("profile")
    agent = settings.hermes_agent()
    asked = agent.settings.profile if agent is not None else None
    if asked != written:
        return (
            f"the test hub would ask Hermes for profile {asked!r}, not {written!r} of {config.name}"
        )
    return None
