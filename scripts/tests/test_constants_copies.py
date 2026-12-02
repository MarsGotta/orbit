"""Copies of shared bounds, located and measured by contracts/constants.json."""

import ast
import json
import operator
import re
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TIME_UNITS = {"seconds": 1_000_000_000, "milliseconds": 1_000_000, "nanoseconds": 1}
OPERATIONS = {
    ast.Add: operator.add,
    ast.Mult: operator.mul,
    ast.Div: operator.floordiv,
}


def read_constant(source, name):
    """Read string/integer declarations and arithmetic without executing source code."""

    def number(symbol, resolving):
        if symbol in resolving:
            raise ValueError(f"circular reference: {symbol}")
        declaration = re.search(
            rf"(?m)^[ \t]*(?:(?:pub(?:\([^)]*\))?|public|static|export|const|let)\s+)*"
            rf"{re.escape(symbol)}(?:\s*:[^=\n]+)?\s*=\s*([^;\n#]+)",
            source,
        )
        # The updater's regression test pins the ceiling in assert_eq! rather
        # than declaring another constant. It is a copy of the same number.
        assertion = re.search(rf"assert_eq!\(\s*{re.escape(symbol)}\s*,\s*([\d_]+)\s*,", source)
        match = declaration or assertion
        if match is None:
            raise ValueError(f"the definition of {symbol} is missing")
        return evaluate(ast.parse(match.group(1).strip(), mode="eval").body, (*resolving, symbol))

    def evaluate(node, resolving):
        if isinstance(node, ast.Constant) and type(node.value) in (int, str):
            return node.value
        if isinstance(node, (ast.Tuple, ast.List)):
            return [evaluate(element, resolving) for element in node.elts]
        if isinstance(node, ast.Dict) and None not in node.keys:
            return {
                evaluate(key, resolving): evaluate(value, resolving)
                for key, value in zip(node.keys, node.values, strict=True)
            }
        if isinstance(node, ast.Name):
            return number(node.id, resolving)
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATIONS:
            return OPERATIONS[type(node.op)](
                evaluate(node.left, resolving), evaluate(node.right, resolving)
            )
        raise ValueError(f"constant expression not supported: {ast.dump(node)}")

    # A tuple or list spans lines: parse the whole bracketed declaration.
    bracketed = re.search(
        rf"(?ms)^{re.escape(name)}(?:\s*:[^=\n]+)?\s*=\s*(\(.*?^\)|\[.*?^\])", source
    )
    if bracketed is not None:
        return evaluate(ast.parse(bracketed.group(1), mode="eval").body, (name,))
    # A TypeScript object of literals, `export const NAME = {` to the `}` that
    # starts a line; its bare keys are quoted to read it as a Python dict.
    exported = re.search(rf"(?ms)^export const {re.escape(name)} = (\{{.*?^\}})", source)
    if exported is not None:
        literal = re.sub(r"(?m)^(\s*)([A-Za-z_]\w*):", r'\1"\2":', exported.group(1))
        return evaluate(ast.parse(literal, mode="eval").body, (name,))
    return number(name, ())


def interface_texts(source, name):
    """The texts of the TypeScript object `name`, each up to its first `${…}`.

    `name: {` opens the object and the next line indented as deeply closes it.
    Every string or template literal inside is one text.
    """
    block = re.search(rf"(?ms)^([ \t]*){re.escape(name)}: \{{\n(.*?)^\1\}}", source)
    if block is None:
        raise ValueError(f"the object {name} is missing")
    literals = re.findall(r'"([^"\n]*)"|`([^`\n]*)`', block.group(2))
    return [(string or template).split("${")[0] for string, template in literals]


class ConstantsCopies(unittest.TestCase):
    def test_registered_copies_match(self):
        entries = json.loads((ROOT / "contracts/constants.json").read_text())
        for entry in entries:
            for copy in entry["copies"]:
                relative = copy["file"]
                # The hub's guard imports Python symbols in its own venv.
                # Prose copies are read here even when a server comment holds them.
                pattern = copy.get("pattern")
                if relative.startswith("server/") and pattern is None:
                    continue
                with self.subTest(file=relative, name=copy["name"]):
                    source = (ROOT / relative).read_text()
                    if copy["unit"] == "texts" and relative.endswith(".ts"):
                        # The interface holds whole texts; the registry, how
                        # each one starts, which is what the real test matches.
                        texts = interface_texts(source, copy["name"])
                        missing = [
                            start
                            for start in entry["value"]
                            if not any(text.startswith(start) for text in texts)
                        ]
                        self.assertEqual(
                            missing,
                            [],
                            f"{relative}:{copy['name']} has no text starting with these "
                            f"({entry['name']}); its texts are {texts}",
                        )
                        continue
                    if pattern is None:
                        actual = read_constant(source, copy["name"])
                    else:
                        match = re.search(pattern, source)
                        self.assertIsNotNone(match, f"{relative}:{copy['name']} is missing")
                        actual = int(match[1])
                    if copy["unit"] == entry["unit"]:
                        expected = entry["value"]
                    else:
                        expected = Fraction(
                            entry["value"] * TIME_UNITS[entry["unit"]],
                            TIME_UNITS[copy["unit"]],
                        )
                    self.assertEqual(
                        actual,
                        expected,
                        f"{relative}:{copy['name']}={actual} {copy['unit']}; "
                        f"expected {expected} {copy['unit']} ({entry['name']})",
                    )


if __name__ == "__main__":
    unittest.main()
