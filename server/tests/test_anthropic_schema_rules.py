"""Contract checks for the test provider's independent schema rules."""

import pytest
from support_anthropic_schema import FORMATS, schema_refusal


def object_schema(properties, required=()):
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(required),
    }


@pytest.mark.parametrize(
    ("schema", "reason"),
    [
        ({}, "Empty schema"),
        ({"title": "Anything"}, "Empty schema"),
        ({"type": "object"}, "additionalProperties"),
        ({"type": "object", "additionalProperties": True}, "additionalProperties"),
        ({"type": "object", "additionalProperties": {"type": "string"}}, "additionalProperties"),
        ({"$ref": "https://schemas.example.test/note.json"}, "External $ref"),
        ({"$ref": "#/$defs/missing"}, "Unresolved $ref"),
        ({"type": "array", "items": {"$ref": "#"}}, "Recursive schemas"),
        (
            {
                "$ref": "#/$defs/A",
                "$defs": {
                    "A": {"type": "array", "items": {"$ref": "#/$defs/B"}},
                    "B": {"$ref": "#/$defs/A"},
                },
            },
            "Recursive schemas",
        ),
        ({"type": "date"}, "supported JSON type"),
        ({"enum": [1, {"id": 2}]}, "must be scalars"),
        ({"const": [1]}, "must be scalars"),
        ({"oneOf": [{"type": "string"}]}, "oneOf"),
        ({"not": {"type": "null"}}, "not"),
        ({"type": "string", "anyOf": [{"type": "string"}]}, "anyOf cannot"),
        ({"allOf": [{"type": "string"}, {"type": "integer"}]}, "Conflicting allOf types"),
        ({"allOf": [{"const": "a"}, {"enum": ["b"]}]}, "Conflicting allOf values"),
        (
            {
                "allOf": [
                    object_schema({"name": {"type": "string"}}, ["name"]),
                    object_schema({"name": {"type": "integer"}}, ["name"]),
                ]
            },
            "Conflicting allOf types",
        ),
        (
            {"allOf": [object_schema({"name": {"type": "string"}}, ["name"]), object_schema({})]},
            "Conflicting allOf properties",
        ),
        (
            {
                "$defs": {"A": {"type": "string"}},
                "allOf": [
                    {"$ref": "#/$defs/A"},
                    {"type": "string"},
                ],
            },
            "multiple branches",
        ),
        ({"allOf": [{"anyOf": [{"type": "string"}]}, {"type": "string"}]}, "multiple branches"),
        ({"allOf": [{"allOf": [{"type": "string"}]}, {"type": "string"}]}, "multiple branches"),
        ({"type": "string", "format": "uri-reference"}, "Unsupported string format"),
        ({"type": "string", "pattern": r"^(a)\1$"}, "Unsupported regex"),
        ({"type": "string", "pattern": r"a(?=b)"}, "Unsupported regex"),
        ({"type": "string", "pattern": r"(?<=a)b"}, "Unsupported regex"),
        ({"type": "string", "pattern": r"\bcedar\b"}, "Unsupported regex"),
        ({"type": "string", "pattern": r"a{1,10000}"}, "Unsupported regex"),
        ({"type": "array", "items": {"type": "string"}, "minItems": 2}, "minItems"),
        ({"type": "array", "items": {"type": "string"}, "maxItems": 2}, "maxItems"),
        ({"type": "string", "maxLength": 20}, "maxLength"),
        ({"type": "integer", "minimum": 1}, "minimum"),
        (
            object_schema({f"field{i}": {"type": "string"} for i in range(25)}),
            "optional parameters",
        ),
        (
            object_schema(
                {f"field{i}": {"anyOf": [{"type": "string"}, {"type": "null"}]} for i in range(17)}
            ),
            "union parameters",
        ),
    ],
)
def test_fake_rejects_unsupported_schema_features(schema, reason):
    assert reason in (schema_refusal(schema) or "")


def test_fake_accepts_supported_grammar_and_shared_nonrecursive_refs():
    fields = {fmt: {"type": "string", "format": fmt} for fmt in FORMATS}
    fields.update(
        first={"$ref": "#/$defs/label"},
        second={"$ref": "#/$defs/label"},
        choices={
            "description": "A name or an empty choice.",
            "anyOf": [
                {"type": "array", "minItems": 1, "items": {"type": "string"}},
                {"type": "null", "default": None},
            ],
        },
        count={"allOf": [{"type": "number"}, {"type": "integer"}]},
        flags={"type": "boolean", "enum": [True, False]},
        bag=object_schema({}),
        zero={"type": "array", "minItems": 0, "items": {"type": "number"}},
    )
    schema = object_schema(fields, fields)
    schema["$defs"] = {"label": {"type": "string", "pattern": "^[a-zA-Z0-9_-]{1,40}$"}}
    assert schema_refusal(schema) is None
