"""Public Anthropic schema rules modeled at the fake HTTP boundary.

https://platform.claude.com/docs/en/build-with-claude/structured-outputs#json-schema-limitations
The published grammar-size and compilation-time limits have no deterministic
schema-only check. The explicit schema complexity limits are checked here.
"""

import re
from collections import Counter
from urllib.parse import unquote

TYPES = frozenset({"object", "array", "string", "integer", "number", "boolean", "null"})
FORMATS = frozenset(
    {
        "date-time",
        "time",
        "date",
        "duration",
        "email",
        "hostname",
        "uri",
        "ipv4",
        "ipv6",
        "uuid",
    }
)
ANNOTATIONS = frozenset(
    {"title", "description", "default", "examples", "$comment", "$defs", "definitions"}
)
KEYWORDS = ANNOTATIONS | {
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "minItems",
    "enum",
    "const",
    "anyOf",
    "allOf",
    "$ref",
    "format",
    "pattern",
}
SCALARS = (str, int, float, bool, type(None))
UNSUPPORTED_PATTERN = re.compile(r"\\(?:[1-9]|[bB]|k<)|\(\?(?:[=!]|<[=!])|\{\d*,\d{4,}\}")
# The provider gives no exact cutoff for complex ranges. The fake rejects
# conspicuously large upper bounds in addition to the documented regex constructs.

EMPTY_SCHEMA = "Empty schema ({}) that accepts any JSON value is not supported. Please specify a concrete type."


class UnsupportedSchema(ValueError):
    pass


def pointer(root, reference):
    if reference == "#":
        return root
    if not isinstance(reference, str) or not reference.startswith("#/"):
        raise UnsupportedSchema("External $ref is not supported.")
    target = root
    try:
        for encoded in unquote(reference[2:]).split("/"):
            key = encoded.replace("~1", "/").replace("~0", "~")
            target = target[int(key)] if isinstance(target, list) else target[key]
    except (IndexError, KeyError, ValueError, TypeError):
        raise UnsupportedSchema("Unresolved $ref.") from None
    return target


def types_in(schema):
    types = schema.get("type")
    result = set(types if isinstance(types, list) else [types]) if types else set(TYPES)
    if "number" in result:
        result.add("integer")
    return result


def scalar_values(schema):
    values = schema.get("enum")
    if values is None and "const" in schema:
        values = [schema["const"]]
    if values is None:
        return None
    if any(type(value) not in SCALARS for value in values):
        raise UnsupportedSchema("Enum and const values must be scalars.")
    # JSON booleans and numbers are different values despite Python equality.
    return {(type(value) is bool, value) for value in values}


def check_intersection(branches):
    """Check allOf conflicts for types, finite values and required fields."""
    if not set.intersection(*(types_in(branch) for branch in branches)):
        raise UnsupportedSchema("Conflicting allOf types are not supported.")
    finite = [values for branch in branches if (values := scalar_values(branch)) is not None]
    if finite and not set.intersection(*finite):
        raise UnsupportedSchema("Conflicting allOf values are not supported.")

    required = {key for branch in branches for key in branch.get("required", [])}
    for branch in branches:
        if (
            branch.get("additionalProperties") is False
            and required - branch.get("properties", {}).keys()
        ):
            raise UnsupportedSchema("Conflicting allOf properties are not supported.")
    for key in required:
        fields = [
            branch["properties"][key] for branch in branches if key in branch.get("properties", {})
        ]
        if len(fields) > 1:
            check_intersection(fields)


def check_keywords(schema):
    unknown = schema.keys() - KEYWORDS
    if unknown:
        keyword = "maxItems" if "maxItems" in unknown else min(unknown)
        kind = schema.get("type", "field")
        raise UnsupportedSchema(f"For '{kind}' type, property '{keyword}' is not supported")
    if not schema.keys() - ANNOTATIONS:
        raise UnsupportedSchema(EMPTY_SCHEMA)
    if not types_in(schema) <= TYPES:
        raise UnsupportedSchema("A supported JSON type is required.")
    scalar_values(schema)
    if schema.get("minItems", 0) not in (0, 1):
        raise UnsupportedSchema("minItems supports only 0 and 1.")
    if "format" in schema and schema["format"] not in FORMATS:
        raise UnsupportedSchema("Unsupported string format.")
    if "pattern" in schema and UNSUPPORTED_PATTERN.search(schema["pattern"]):
        raise UnsupportedSchema("Unsupported regex construct.")
    if "additionalProperties" in schema and schema["additionalProperties"] is not False:
        raise UnsupportedSchema("additionalProperties must be false.")
    if (
        schema.get("type") == "object"
        or "object" in (schema.get("type") or [])
        or "properties" in schema
    ) and schema.get("additionalProperties") is not False:
        raise UnsupportedSchema("Object schemas must set additionalProperties to false.")
    if "anyOf" in schema and schema.keys() - ANNOTATIONS - {"anyOf"}:
        raise UnsupportedSchema(
            "anyOf cannot be combined with schema constraints at the same level."
        )
    if len(schema.get("allOf", [])) > 1 and any(
        {"$ref", "anyOf", "allOf"}.intersection(branch) for branch in schema["allOf"]
    ):
        raise UnsupportedSchema(
            "An allOf with multiple branches cannot directly use a ref or union."
        )


def visit(schema, root, active, complexity):
    if not isinstance(schema, dict):
        raise UnsupportedSchema("A concrete JSON schema object is required.")
    if id(schema) in active:
        raise UnsupportedSchema("Recursive schemas are not supported.")
    check_keywords(schema)
    active = active | {id(schema)}

    if "$ref" in schema:
        visit(pointer(root, schema["$ref"]), root, active, complexity)
    properties = schema.get("properties", {})
    if complexity is not None:
        complexity["optional"] += len(properties.keys() - set(schema.get("required", [])))
        complexity["union"] += int("anyOf" in schema or isinstance(schema.get("type"), list))
    for child in properties.values():
        visit(child, root, active, complexity)
    if "items" in schema:
        visit(schema["items"], root, active, complexity)
    for branch in [*schema.get("anyOf", []), *schema.get("allOf", [])]:
        visit(branch, root, active, complexity)
    if len(schema.get("allOf", [])) > 1:
        check_intersection(schema["allOf"])
    # The API also checks unused definitions. Their parameters only count
    # towards complexity when reached from the root via a reference.
    for key in ("$defs", "definitions"):
        for definition in schema.get(key, {}).values():
            visit(definition, root, active, None)


def schema_refusal(schema):
    """Return a synthetic provider refusal, or None for a valid strict schema."""
    complexity = Counter()
    try:
        visit(schema, schema, set(), complexity)
        if complexity["optional"] > 24:
            raise UnsupportedSchema("At most 24 optional parameters are supported.")
        if complexity["union"] > 16:
            raise UnsupportedSchema("At most 16 union parameters are supported.")
    except UnsupportedSchema as refusal:
        return f"response_format.json_schema.schema: {refusal}"
    return None
