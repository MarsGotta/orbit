#!/usr/bin/env python3
"""The hub's modules form no import cycle, only the files that serve the
translator import it, and no module uses another's private names.

It reads the hub (`server/orbit_hub`) and the translator (`server/orbit_mcp`)
as text, with `ast`: nothing is imported, so it needs no environment.

  cycles              no two modules import each other, directly or through
                      others. An import inside a function counts as much as
                      one at the top: it hides a cycle, it does not undo it.
                      What does not run does not count: an import under
                      `if TYPE_CHECKING:`.
  translator_imports  the translator is built on the hub and runs as a
                      process of its own, so the dependency goes one way. Only
                      the hub files listed may import it, types included.
  private names       a name that starts with one underscore is its module's
                      own: another module neither imports it nor reads it as
                      `module._name`. Python's own `__names__` are not private.

hub_boundaries.toml, next to this guard, holds the exceptions to the first two
rules, each with its reason. Like boundaries.toml it is exact: what is not
listed fails, and an entry the code no longer needs fails too. The third rule
takes no exceptions: what another module needs gets a public name.

What it does not see: a module named in a string (`importlib.import_module`;
the hub has none), a private attribute reached through an object that is not a
module, and that importing `a.b` also runs `a/__init__.py`.

Exit status: 0 when the code keeps the rules, 1 when it does not, 2 when it
cannot check (an extra argument, no hub_boundaries.toml, a file that does not
parse, no modules where the hub should be).

Usage: hub_boundaries.py [ROOT]    ROOT defaults to the repository
"""

import ast
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True

REPOSITORY = Path(__file__).resolve().parents[2]
CONFIG = Path("scripts") / "check" / "hub_boundaries.toml"
SERVER = "server"
HUB = "orbit_hub"
TRANSLATOR = "orbit_mcp"


class CannotCheck(Exception):
    """The guard cannot compare the code with its rules (exit 2)."""


@dataclass
class Module:
    name: str
    file: str
    tree: ast.Module
    package: bool
    # Every module of the two packages it imports when it runs, at its first line.
    imports: dict[str, int] = field(default_factory=dict)
    # The first line that imports the translator, types included.
    translator_line: int | None = None
    # (line, the private name with its module's path).
    private: list[tuple[int, str]] = field(default_factory=list)


def only_for_types(node: ast.AST) -> bool:
    if not isinstance(node, ast.If):
        return False
    test = node.test
    name = test.attr if isinstance(test, ast.Attribute) else getattr(test, "id", None)
    return name == "TYPE_CHECKING"


def imports_of(node: ast.AST, typing: bool = False):
    """(statement, only for types) of every import under `node`, at any depth."""
    for name, value in ast.iter_fields(node):
        inside = typing or (name == "body" and only_for_types(node))
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, ast.Import | ast.ImportFrom):
                yield child, inside
            elif isinstance(child, ast.AST):
                yield from imports_of(child, inside)


def base_of(module: Module, statement: ast.ImportFrom) -> str:
    """The absolute path `from … import` starts at."""
    if not statement.level:
        return statement.module or ""
    parts = module.name.split(".")
    # One dot is the module's own package, which for a package is itself.
    up = statement.level - module.package
    parts = parts[: len(parts) - up]
    return ".".join(parts + ([statement.module] if statement.module else []))


def private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def dotted(node: ast.AST) -> str | None:
    """`a.b.c` as it is written; None for anything but names and attributes."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (value := dotted(node.value)) is not None:
        return f"{value}.{node.attr}"
    return None


def read_imports(module: Module, known: dict[str, Module]) -> None:
    """Fills in what `module` imports and the private names it uses."""
    # The names in this file that mean a module, as they are written in it.
    modules: dict[str, str] = {}
    for statement, typing in imports_of(module.tree):
        for alias in statement.names:
            if isinstance(statement, ast.Import):
                target = full = alias.name
                modules[alias.asname or full] = full
            else:
                base = base_of(module, statement)
                full = f"{base}.{alias.name}"
                target = full if full in known else base
                modules[alias.asname or alias.name] = full
                if target.partition(".")[0] in (HUB, TRANSLATOR) and private(alias.name):
                    module.private.append((statement.lineno, full))
            if target.partition(".")[0] == TRANSLATOR:
                module.translator_line = min(module.translator_line or statement.lineno, statement.lineno)
            if target in known and not typing:
                module.imports.setdefault(target, statement.lineno)
    for node in ast.walk(module.tree):
        if isinstance(node, ast.Attribute) and private(node.attr):
            written = dotted(node.value) or ""
            # `import a.b` binds the whole path; `from a import b`, its last name.
            head, dot, rest = written.partition(".")
            owner = modules.get(written) or modules.get(head, "") + dot + rest
            if owner in known:
                module.private.append((node.lineno, f"{owner}.{node.attr}"))


def read_modules(root: Path) -> dict[str, Module]:
    known = {}
    for package in (HUB, TRANSLATOR):
        folder = root / SERVER / package
        paths = sorted(folder.rglob("*.py"))
        if not paths:
            raise CannotCheck(f"there are no modules in {SERVER}/{package} under {root}")
        for path in paths:
            file = path.relative_to(root).as_posix()
            parts = path.relative_to(root / SERVER).with_suffix("").parts
            is_package = parts[-1] == "__init__"
            name = ".".join(parts[:-1] if is_package else parts)
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), file)
            except SyntaxError as error:
                raise CannotCheck(f"{file}:{error.lineno}: {error.msg}") from error
            known[name] = Module(name, file, tree, is_package)
    for module in known.values():
        read_imports(module, known)
    return known


def reachable(start: str, known: dict[str, Module]) -> set[str]:
    """The modules `start` ends up importing, itself included only through a cycle."""
    found, pending = set(), [start]
    while pending:
        for target in known[pending.pop()].imports:
            if target not in found:
                found.add(target)
                pending.append(target)
    return found


def cycles(known: dict[str, Module]) -> list[tuple[str, ...]]:
    """Each group of modules that reach one another, in order."""
    reach = {name: reachable(name, known) for name in known}
    groups = {
        tuple(sorted(other for other in reach[name] if name in reach[other]))
        for name in known
        if name in reach[name]
    }
    return sorted(groups)


def check_cycles(rules: dict, known: dict[str, Module], problems: list[str]) -> int:
    found = cycles(known)
    allowed = [tuple(sorted(entry["modules"])) for entry in rules.get("cycles", [])]
    for group in found:
        if group in allowed:
            continue
        imports = "; ".join(
            f"{name} -> {target} ({known[name].file}:{line})"
            for name in group
            for target, line in sorted(known[name].imports.items())
            if target in group
        )
        problems.append(
            f"import_cycle: {len(group)} modules import each other: {imports}. Move what closes "
            "the cycle to a module that imports neither; an import inside a function hides it."
        )
    for group in allowed:
        if group not in found:
            problems.append(
                f"cycle_allowance_unused: {', '.join(group)} are not a cycle any more, or not "
                "exactly those modules: remove the entry from [[cycles]] in hub_boundaries.toml."
            )
    return len(found)


def check_translator(rules: dict, known: dict[str, Module], problems: list[str]) -> int:
    importing = {
        module.file: module.translator_line
        for module in known.values()
        if module.name.partition(".")[0] == HUB and module.translator_line is not None
    }
    allowed = {entry["file"] for entry in rules.get("translator_imports", [])}
    for file in sorted(importing.keys() - allowed):
        problems.append(
            f"translator_import: {file}:{importing[file]} imports {TRANSLATOR}, which is built on "
            "the hub: define what both use in the hub and import it from there."
        )
    for file in sorted(allowed - importing.keys()):
        problems.append(
            f"translator_allowance_unused: {file} no longer imports {TRANSLATOR}: remove it from "
            "[[translator_imports]] in hub_boundaries.toml."
        )
    return len(importing)


def check_private_names(known: dict[str, Module], problems: list[str]) -> None:
    for module in known.values():
        for line, name in sorted(module.private):
            problems.append(
                f"private_name: {module.file}:{line} uses {name}, a private name of another "
                "module: give it a public name there, or use what that module offers."
            )


def read_rules(root: Path, problems: list[str]) -> dict:
    path = root / CONFIG
    try:
        rules = tomllib.loads(path.read_text(encoding="utf-8"))
        exceptions = [
            (table, ", ".join(entry[key]) if key == "modules" else entry[key], entry.get("reason"))
            for table, key in (("cycles", "modules"), ("translator_imports", "file"))
            for entry in rules.get(table, [])
        ]
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise CannotCheck(f"{CONFIG.as_posix()} cannot be read: {error}") from error
    except (KeyError, TypeError) as error:
        raise CannotCheck(f"{CONFIG.as_posix()} has an entry of the wrong shape: {error}") from error
    for table, what, reason in exceptions:
        if not isinstance(reason, str) or not reason.strip():
            problems.append(
                f"exception_without_reason: [[{table}]] lists {what} without saying why: add its "
                "reason to hub_boundaries.toml."
            )
    return rules


def check(root: Path) -> int:
    problems: list[str] = []
    rules = read_rules(root, problems)
    known = read_modules(root)
    groups = check_cycles(rules, known, problems)
    importing = check_translator(rules, known, problems)
    check_private_names(known, problems)
    imports = sum(len(module.imports) for module in known.values())
    print(
        f"{len(known)} modules, {imports} imports between them, {groups} cycles, "
        f"{importing} hub files that import the translator"
    )
    for problem in problems:
        print(f"  {problem}")
    if problems:
        print(f"{len(problems)} differences from the rules and {CONFIG.as_posix()}")
        return 1
    print(f"every cycle and import of the translator is one {CONFIG.as_posix()} explains")
    return 0


def main(arguments: list[str]) -> int:
    if len(arguments) > 1:
        print(f"hub_boundaries.py: too many arguments\n{__doc__}", file=sys.stderr)
        return 2
    root = Path(arguments[0]).resolve() if arguments else REPOSITORY
    try:
        return check(root)
    except CannotCheck as error:
        print(f"hub_boundaries.py cannot check: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
