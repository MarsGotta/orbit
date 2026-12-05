"""Adapt the structured-output schema sent to Anthropic."""

import json
from copy import deepcopy
from typing import Any

# Numeric, string and array constraints rejected by Anthropic structured outputs.
# Array minItems is supported only at 0 and 1.
# https://platform.claude.com/docs/en/build-with-claude/structured-outputs#json-schema-limitations
LIMIT_DESCRIPTIONS = {
    "minimum": "At least {}.",
    "maximum": "At most {}.",
    "exclusiveMinimum": "Greater than {}.",
    "exclusiveMaximum": "Less than {}.",
    "multipleOf": "A multiple of {}.",
    "minLength": "At least {0} character{1}.",
    "maxLength": "At most {0} character{1}.",
    "minItems": "At least {0} item{1}.",
    "maxItems": "At most {0} item{1}.",
    "uniqueItems": "All items must be unique.",
    "contains": "Match this JSON Schema within the array: {}.",
    "minContains": "At least {0} item{1} must match that schema.",
    "maxContains": "At most {0} item{1} must match that schema.",
}

JSON_VALUE_REFERENCE = "#/$defs/JsonValue"
# Strict output cannot express an open object or recursive JSON. Use native
# scalars and carry compounds as JSON text in a closed, distinguishable branch.
JSON_VALUE_SCHEMA = {
    "description": (
        "Use native JSON strings, numbers, booleans or null. For an array or object, "
        'return an object with a single "json" field containing its JSON text.'
    ),
    "anyOf": [
        {"type": "string"},
        {"type": "number"},
        {"type": "boolean"},
        {"type": "null"},
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["json"],
            "properties": {"json": {"type": "string"}},
        },
    ],
}


class InvalidEncodedJson(ValueError):
    """The exception carries only the affected schema field."""


def _describe_limits(schema: Any) -> None:
    if not isinstance(schema, dict):
        return
    hints = []
    for keyword, template in LIMIT_DESCRIPTIONS.items():
        if keyword not in schema or (keyword == "minItems" and schema[keyword] in (0, 1)):
            continue
        value = schema.pop(keyword)
        if (
            keyword == "minLength"
            and value == 1
            and schema.get("type") == "string"
            and "pattern" not in schema
        ):
            # An unanchored character class also matches a line break.
            schema["pattern"] = r"[\s\S]"
            continue
        if keyword == "uniqueItems" and not value:
            hints.append("Duplicate items are allowed.")
        elif keyword == "contains":
            hints.append(template.format(json.dumps(value, ensure_ascii=False)))
        else:
            hints.append(template.format(value, "" if value == 1 else "s"))
    if hints:
        description = schema.get("description", "")
        schema["description"] = " ".join([description, *hints]).strip()

    # These are schema positions, unlike property names, defaults or enum data.
    for key in ("properties", "$defs", "definitions"):
        for child in schema.get(key, {}).values():
            _describe_limits(child)
    for key in ("anyOf", "allOf"):
        for child in schema.get(key, []):
            _describe_limits(child)
    _describe_limits(schema.get("items"))


def anthropic_schema(schema: dict[str, Any]) -> dict[str, Any]:
    adapted = deepcopy(schema)
    if schema.get("$defs", {}).get("JsonValue") == {}:
        adapted["$defs"]["JsonValue"] = deepcopy(JSON_VALUE_SCHEMA)
    _describe_limits(adapted)
    return adapted


def _reject_json_constant(_: str) -> Any:
    raise ValueError("Expected standard JSON")


def _decode_json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict) and value.keys() == {"json"} and isinstance(value["json"], str):
        decoded = json.loads(value["json"], parse_constant=_reject_json_constant)
        if isinstance(decoded, (dict, list)):
            return decoded
    raise ValueError("Expected a JSON array or object in the wrapper")


def _restore(value: Any, schema: dict, definitions: dict, field: str) -> Any:
    ref = schema.get("$ref", "")
    if ref == JSON_VALUE_REFERENCE:
        try:
            return _decode_json_value(value)
        except (ValueError, RecursionError):
            raise InvalidEncodedJson(field) from None
    if ref.startswith("#/$defs/"):
        return _restore(value, definitions[ref.removeprefix("#/$defs/")], definitions, field)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        return {
            name: _restore(item, properties[name], definitions, f"{field}.{name}")
            if name in properties
            else item
            for name, item in value.items()
        }
    if isinstance(value, list) and "items" in schema:
        return [_restore(item, schema["items"], definitions, f"{field}.*") for item in value]
    return value


def restore_json_values(content: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    definitions = schema.get("$defs", {})
    if definitions.get("JsonValue") != {}:
        return content
    result = content.copy()
    for field, child in schema.get("properties", {}).items():
        if field in content:
            try:
                result[field] = _restore(content[field], child, definitions, field)
            except RecursionError:
                raise InvalidEncodedJson(field) from None
    return result
