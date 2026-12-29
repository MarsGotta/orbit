"""The hub's module guard, scripts/check/hub_boundaries.py, on small invented trees.

Each test writes a `server/orbit_hub`, a `server/orbit_mcp` and the guard's own
hub_boundaries.toml to a temporary directory and runs the guard on it by its
command line, the way the gate runs it on the repository with no argument.
Every problem is one line that starts with its cause and names the module or
the file with its line.
"""

import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "scripts" / "check" / "hub_boundaries.py"
TIMEOUT = 60

HUB = "server/orbit_hub/"
MCP = "server/orbit_mcp/"
# A hub that keeps every rule but for two written exceptions: `registry` and
# `garden.plot` import each other, and `serving` serves the translator.
SOURCES = {
    HUB + "__init__.py": "",
    HUB + "errors.py": "class HubError(Exception):\n    _status = 500\n",
    HUB + "registry.py": """
        from .errors import HubError

        def plots():
            from .garden.plot import Plot
            return [Plot]
    """,
    HUB + "garden/__init__.py": '"""A package."""\n',
    HUB + "garden/seeds.py": "def sow(row):\n    return _spread(row)\n\n\ndef _spread(row):\n    return row\n",
    HUB + "garden/plot.py": """
        from ..registry import plots
        from . import seeds

        class Plot:
            def sow(self):
                return seeds.sow(self._row)
    """,
    HUB + "serving.py": "from orbit_mcp.server import build\n",
    MCP + "__init__.py": "",
    MCP + "server.py": "from orbit_hub.garden import seeds\n\n\ndef build():\n    return seeds.sow(1)\n",
}
RULES = """
    [[cycles]]
    modules = ["orbit_hub.garden.plot", "orbit_hub.registry"]
    reason = "The registry builds plots and a plot reads the registry."

    [[translator_imports]]
    file = "server/orbit_hub/serving.py"
    reason = "It serves the translator's tools."
"""


class HubBoundaries(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = dict(SOURCES)
        self.rules = RULES

    def run_guard(self) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {**self.sources, "scripts/check/hub_boundaries.toml": self.rules}
            for relative, text in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-B", str(GUARD), str(root)],
                check=False,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
            )

    def problems(self) -> list[str]:
        """The problem lines of a run that must fail with exit code 1."""
        result = self.run_guard()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        return [line.strip() for line in result.stdout.splitlines() if line.startswith("  ")]

    def assert_passes(self) -> None:
        result = self.run_guard()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class Cycles(HubBoundaries):
    def test_a_hub_that_keeps_the_rules_passes(self) -> None:
        self.assert_passes()

    def test_two_modules_that_import_each_other_fail_with_both_lines(self) -> None:
        self.sources[HUB + "errors.py"] = "from . import paths\n"
        self.sources[HUB + "paths.py"] = "import os\n\nfrom .errors import HubError\n"
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("import_cycle: 2 modules"), problem)
        self.assertIn(
            "orbit_hub.errors -> orbit_hub.paths (server/orbit_hub/errors.py:1)", problem
        )
        self.assertIn(
            "orbit_hub.paths -> orbit_hub.errors (server/orbit_hub/paths.py:3)", problem
        )

    def test_an_import_inside_a_function_closes_a_cycle_too(self) -> None:
        self.sources[HUB + "garden/seeds.py"] = """
            def sow(row):
                from ..garden.soil import turn
                return turn(row)
        """
        self.sources[HUB + "garden/soil.py"] = "from .seeds import sow\n"
        (problem,) = self.problems()
        self.assertIn("orbit_hub.garden.seeds -> orbit_hub.garden.soil", problem)
        self.assertIn("(server/orbit_hub/garden/seeds.py:2)", problem)

    def test_a_cycle_through_the_translator_fails(self) -> None:
        self.sources[HUB + "garden/seeds.py"] = "from ..serving import build\n"
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("import_cycle: 3 modules"), problem)
        self.assertIn("orbit_hub.serving -> orbit_mcp.server", problem)

    def test_an_import_only_for_types_is_not_a_cycle(self) -> None:
        for guard in ("TYPE_CHECKING", "typing.TYPE_CHECKING"):
            with self.subTest(guard=guard):
                self.sources[HUB + "errors.py"] = f"""
                    import typing
                    from typing import TYPE_CHECKING

                    if {guard}:
                        from .paths import Folder
                """
                self.sources[HUB + "paths.py"] = "from .errors import HubError\n"
                self.assert_passes()

    def test_the_other_branch_of_a_type_check_counts(self) -> None:
        self.sources[HUB + "errors.py"] = """
            from typing import TYPE_CHECKING

            if TYPE_CHECKING:
                Folder = object
            else:
                from .paths import Folder
        """
        self.sources[HUB + "paths.py"] = "from .errors import HubError\n"
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("import_cycle: 2 modules"), problem)

    def test_a_module_that_joins_an_allowed_cycle_fails(self) -> None:
        """An exception is its exact modules: it does not cover a longer cycle."""
        self.sources[HUB + "garden/seeds.py"] = "from ..registry import plots\n"
        cycle, unused = self.problems()
        self.assertTrue(cycle.startswith("import_cycle: 3 modules"), cycle)
        self.assertTrue(unused.startswith("cycle_allowance_unused:"), unused)

    def test_an_allowed_cycle_the_code_no_longer_has_fails(self) -> None:
        self.sources[HUB + "registry.py"] = "def plots():\n    return []\n"
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("cycle_allowance_unused:"), problem)
        self.assertIn("orbit_hub.garden.plot, orbit_hub.registry", problem)


class Translator(HubBoundaries):
    def test_a_file_outside_the_list_that_imports_the_translator_fails(self) -> None:
        for text, line in (
            ("import json\nfrom orbit_mcp import server\n", 2),
            ("import orbit_mcp.server\n", 1),
            ("def late():\n    from orbit_mcp.server import build\n    return build\n", 2),
            (
                "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n"
                "    from orbit_mcp.server import build\n",
                4,
            ),
        ):
            with self.subTest(text=text):
                self.sources[HUB + "macs.py"] = text
                (problem,) = self.problems()
                self.assertTrue(
                    problem.startswith(f"translator_import: server/orbit_hub/macs.py:{line} "),
                    problem,
                )

    def test_an_allowed_file_that_no_longer_imports_the_translator_fails(self) -> None:
        self.sources[HUB + "serving.py"] = "import json\n"
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("translator_allowance_unused:"), problem)
        self.assertIn("server/orbit_hub/serving.py", problem)


class PrivateNames(HubBoundaries):
    def test_a_private_name_of_another_module_fails(self) -> None:
        for text, line in (
            ("from .garden.seeds import _spread\n", 1),
            ("from .garden.seeds import _spread as spread\n", 1),
            ("from .garden import seeds\n\nROW = seeds._spread(1)\n", 3),
            ("from .garden import seeds as rows\n\nROW = rows._spread(1)\n", 3),
            ("from orbit_hub import garden\n\nROW = garden.seeds._spread(1)\n", 3),
            ("import orbit_hub.garden.seeds\n\nROW = orbit_hub.garden.seeds._spread(1)\n", 3),
        ):
            with self.subTest(text=text):
                self.sources[HUB + "walk.py"] = text
                (problem,) = self.problems()
                self.assertTrue(
                    problem.startswith(f"private_name: server/orbit_hub/walk.py:{line} "), problem
                )
                self.assertIn("orbit_hub.garden.seeds._spread", problem)

    def test_the_translator_does_not_use_the_hubs_private_names_either(self) -> None:
        self.sources[MCP + "tools.py"] = "from orbit_hub.garden.seeds import _spread\n"
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("private_name: server/orbit_mcp/tools.py:1 "), problem)

    def test_its_own_private_names_and_those_of_a_library_pass(self) -> None:
        self.sources[HUB + "walk.py"] = """
            import sys

            from . import __doc__ as about
            from .garden import seeds

            class Walk:
                def step(self):
                    return self._pace, _pace(seeds.sow(1)), sys._getframe(), about

            def _pace(row):
                return row
        """
        self.assert_passes()


class Rules(HubBoundaries):
    def test_an_exception_without_a_reason_fails(self) -> None:
        self.rules = RULES.replace("It serves the translator's tools.", " ")
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("exception_without_reason:"), problem)
        self.assertIn("server/orbit_hub/serving.py", problem)

    def test_without_a_hub_to_read_it_cannot_check(self) -> None:
        """An empty scan would pass every rule."""
        self.sources = {}
        result = self.run_guard()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("server/orbit_hub", result.stderr)

    def test_the_gate_runs_the_guard_in_the_guards_zone(self) -> None:
        for arguments in (["--plan"], ["--plan", "guards"]):
            result = subprocess.run(
                ["bash", "scripts/check.sh", *arguments],
                check=False,
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            steps = {line.split("\t")[0]: line for line in result.stdout.splitlines()}
            self.assertIn("scripts/check/hub_boundaries.py", steps["guards-hub-boundaries"])


if __name__ == "__main__":
    unittest.main()
