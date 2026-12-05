"""Bounded review contracts; model output contains patches, never whole replacements."""

from typing import Literal

from pydantic import Field, JsonValue, ValidationError

from ..vault.models import MAX_NOTE_BYTES, Strict

# Twenty-four touched notes accommodates a normal meeting's people/projects,
# while bounding review size and write recovery. It does not limit vault size.
MAX_CHANGES = 24
# Proposal patches and their before images need a separate budget from read envelopes.
MAX_PROPOSAL_BYTES = 8 * 1024 * 1024
# Background catalogue/capture and commit I/O has no app reply deadline. Two
# minutes admits hundreds of round trips while bounding occupation of the job
# worker; this is not the seven-second budget of an ordinary app read.
CONNECTOR_JOB_SECONDS = 120
# Every eligible Markdown line gets one footnote marker per cited quote.
# Hour-long probes rejected five patches with 21 IDs, and valid answers had
# up to 24 quotes in total. Allow those 24 plus eight, bounding the added
# markup to 1 824 bytes per line at the longest current marker. The proposal's
# total quote count and note byte limit are separate.
MAX_LINE_QUOTE_IDS = 32


class Quote(Strict):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    at_ms: int = Field(ge=0)
    speaker: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1, max_length=4096)


class Property(Strict):
    key: str = Field(min_length=1, max_length=128)
    after: JsonValue
    # Keep the existing 20-reference review budget for evidence of one value.
    quote_ids: list[str] = Field(min_length=1, max_length=20)


class Lines(Strict):
    section: str = Field(max_length=256)
    before: str = Field(max_length=MAX_NOTE_BYTES)
    after: str = Field(max_length=MAX_NOTE_BYTES)
    quote_ids: list[str] = Field(min_length=1, max_length=MAX_LINE_QUOTE_IDS)


class Change(Strict):
    path: str = Field(min_length=1, max_length=4096)
    title: str = Field(min_length=1, max_length=256)
    properties: list[Property] = Field(max_length=40)
    lines: list[Lines] = Field(max_length=80)


class Answer(Strict):
    summary: str = Field(min_length=1, max_length=4096)
    quotes: list[Quote] = Field(min_length=1, max_length=200)
    changes: list[Change] = Field(min_length=1, max_length=MAX_CHANGES)


ANSWER_FIELDS = frozenset(
    field for model in (Answer, Quote, Property, Lines, Change) for field in model.model_fields
)


def answer_error_details(failure: ValidationError) -> dict[str, int | str]:
    """Keep the first violation's schema path and measurements, never model text."""
    problem = failure.errors(include_url=False)[0]
    rule, location = problem["type"], problem["loc"]
    if rule == "extra_forbidden":
        location = (*location[:-1], "*")
    parts = []
    for part in location:
        parts.append(part if part in ANSWER_FIELDS else "*")
        if part == "after":
            # Keys inside the model's free-form JSON value are payload data.
            break
    field = ".".join(parts) or "response"
    details: dict[str, int | str] = {"field": field, "rule": rule}
    context = problem.get("ctx", {})
    value = problem["input"]
    if rule in {"too_long", "string_too_long", "too_short", "string_too_short"}:
        limit = "max_length" if rule.endswith("too_long") else "min_length"
        bound = context.get(limit)
        if type(bound) is int:
            details[limit] = bound
        if isinstance(value, (str, list)):
            details["actual_length"] = len(value)
    if rule == "greater_than_equal" and field == "quotes.*.at_ms" and type(value) is int:
        details["actual_value"] = value
        minimum = context.get("ge")
        if type(minimum) is int:
            details["minimum"] = minimum
    return details


class ChangeEdit(Strict):
    include: bool | None = None
    properties: dict[str, JsonValue] = Field(default_factory=dict, max_length=40)
    lines: dict[str, str] = Field(default_factory=dict, max_length=80)


class Review(Strict):
    revision: int = Field(ge=0)
    changes: dict[str, ChangeEdit] = Field(default_factory=dict, max_length=MAX_CHANGES)
    decisions: dict[str, Literal["incoming", "current", "both"]] = Field(
        default_factory=dict, max_length=200
    )
