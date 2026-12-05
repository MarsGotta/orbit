"""The Anthropic wire schema describes unsupported limits without changing the source."""

import json
from copy import deepcopy

import httpx
import pytest
from jsonschema import Draft202012Validator
from pydantic import SecretStr
from test_processing import completion, configuration, reply

from orbit_hub.processing import ProcessingClient
from orbit_hub.processing.anthropic import anthropic_schema


@pytest.mark.parametrize(
    ("keyword", "value", "hint"),
    [
        ("minimum", 0, "At least 0."),
        ("maximum", 12, "At most 12."),
        ("exclusiveMinimum", 1, "Greater than 1."),
        ("exclusiveMaximum", 3.5, "Less than 3.5."),
        ("multipleOf", 5, "A multiple of 5."),
        ("minLength", 2, "At least 2 characters."),
        ("maxLength", 2000, "At most 2000 characters."),
        ("minItems", 2, "At least 2 items."),
        ("maxItems", 12, "At most 12 items."),
        ("uniqueItems", True, "All items must be unique."),
        ("uniqueItems", False, "Duplicate items are allowed."),
        (
            "contains",
            {"const": "cedar"},
            'Match this JSON Schema within the array: {"const": "cedar"}.',
        ),
        ("minContains", 2, "At least 2 items must match that schema."),
        ("maxContains", 3, "At most 3 items must match that schema."),
    ],
)
def test_each_unsupported_limit_becomes_a_hint(keyword, value, hint):
    original = {"description": "Use public meeting facts.", keyword: value}
    snapshot = deepcopy(original)
    assert anthropic_schema(original) == {"description": f"Use public meeting facts. {hint}"}
    assert original == snapshot


@pytest.mark.parametrize("min_items", [0, 1])
def test_supported_array_minimum_stays_structural(min_items):
    schema = {"type": "array", "minItems": min_items, "items": {"type": "string"}}
    assert anthropic_schema(schema) == schema


@pytest.mark.parametrize("field", ["summary", "key", "speaker", "path", "before"])
def test_distillation_wire_schema_distinguishes_empty_from_required_text(field):
    from support_distillation import answer

    from orbit_hub.distillation.material import answer_schema

    content = answer()
    validator = Draft202012Validator(anthropic_schema(answer_schema()))
    validator.validate(content)
    target = {
        "summary": content,
        "key": content["changes"][0]["properties"][0],
        "speaker": content["quotes"][0],
        "path": content["changes"][0],
        "before": content["changes"][0]["lines"][0],
    }[field]
    target[field] = "\n"
    assert validator.is_valid(content)  # A single line break still has one character.
    target[field] = ""
    assert validator.is_valid(content) is (field == "before")  # Empty before means append.


def test_nested_schemas_are_adapted_but_names_and_data_are_retained():
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["maxItems", "choices"],
        "properties": {
            "maxItems": {"type": "string", "maxLength": 1},
            "choices": {
                "type": "array",
                "maxItems": 12,
                "items": {"anyOf": [{"$ref": "#/$defs/Label"}, {"type": "null"}]},
            },
        },
        "$defs": {
            "Label": {
                "allOf": [
                    {"type": "string", "maxLength": 20},
                    {"pattern": "^[a-z]+$"},
                ]
            },
        },
        "definitions": {"Count": {"type": "integer", "minimum": 0}},
        "examples": [{"maxItems": "a", "choices": ["approved"]}],
    }
    snapshot = deepcopy(schema)
    adapted = anthropic_schema(schema)
    assert adapted == {
        "type": "object",
        "additionalProperties": False,
        "required": ["maxItems", "choices"],
        "properties": {
            "maxItems": {"type": "string", "description": "At most 1 character."},
            "choices": {
                "type": "array",
                "description": "At most 12 items.",
                "items": {"anyOf": [{"$ref": "#/$defs/Label"}, {"type": "null"}]},
            },
        },
        "$defs": {
            "Label": {
                "allOf": [
                    {"type": "string", "description": "At most 20 characters."},
                    {"pattern": "^[a-z]+$"},
                ]
            },
        },
        "definitions": {"Count": {"type": "integer", "description": "At least 0."}},
        "examples": [{"maxItems": "a", "choices": ["approved"]}],
    }
    assert schema == snapshot


@pytest.mark.parametrize("kind", [None, "api", "local", "openrouter"])
async def test_other_provider_kinds_keep_the_schema_on_the_same_host(kind):
    schema = {"type": "object", "properties": {"title": {"type": "string", "maxLength": 200}}}

    # A mock transport exercises request serialization with no outbound connection.
    def reply_to(request):
        body = json.loads(request.content)
        assert body["response_format"]["json_schema"]["schema"] == schema
        return reply(200, json_body=completion('{"title": "Cedar review"}'))

    client = ProcessingClient(
        configuration(endpoint="https://api.anthropic.com/v1/chat/completions"),
        credential=SecretStr("synthetic-processing-key"),
        provider_kind=kind,
        transport=httpx.MockTransport(reply_to),
    )
    try:
        result = await client.complete_json(
            purpose="note", messages=[], schema_name="orbit_note", schema=schema
        )
        assert result.content == {"title": "Cedar review"}
    finally:
        await client.close()


def test_structured_json_values_round_trip_and_keep_native_scalars():
    from orbit_hub.distillation.material import answer_schema
    from orbit_hub.processing.anthropic import restore_json_values

    schema = answer_schema()
    snapshot = deepcopy(schema)
    values = [
        "cedar",
        3,
        0.25,
        False,
        None,
        {},
        [],
        {"json": ["quoted", {"key": True}]},
    ]
    wire = [
        {"json": json.dumps(value)} if isinstance(value, (dict, list)) else value
        for value in values
    ]
    content = {"changes": [{"properties": [{"after": value} for value in wire]}]}
    restored = restore_json_values(content, schema)
    assert [prop["after"] for prop in restored["changes"][0]["properties"]] == values
    assert [prop["after"] for prop in content["changes"][0]["properties"]] == wire
    assert anthropic_schema(schema)["$defs"]["JsonValue"]["anyOf"]
    assert schema == snapshot


@pytest.mark.parametrize("value", [{"json": "malformed"}, {"json": '"scalar"'}, {"json": "[NaN]"}])
async def test_bad_encoded_json_reaches_the_caller_as_a_redacted_shape_refusal(value):
    from orbit_hub.distillation.material import answer_schema
    from orbit_hub.processing import ProcessingError

    answer = {"changes": [{"properties": [{"after": value}]}]}
    client = ProcessingClient(
        configuration(),
        credential=SecretStr("synthetic-processing-key"),
        provider_kind="anthropic",
        transport=httpx.MockTransport(
            lambda _: reply(200, json_body=completion(json.dumps(answer)))
        ),
    )
    try:
        with pytest.raises(ProcessingError) as failure:
            await client.complete_json(
                purpose="vault_distillation",
                messages=[],
                schema_name="orbit_distillation",
                schema=answer_schema(),
            )
        assert failure.value.as_dict() == {
            "code": "invalid_model_shape",
            "field": "changes.*.properties.*.after",
            "rule": "json_invalid",
        }
    finally:
        await client.close()
