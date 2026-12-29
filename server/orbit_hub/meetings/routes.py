"""The personal hub's meeting routes, authenticated with a paired device token.

Every refusal is a `HubError` with its code and numbers; the app's handler
renders it in the step-2 format, with the request's `op`.
"""

from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..errors import HubError
from ..identifiers import canonical_uuid
from ..log import current_op, get_logger, in_store
from ..notes.http import parse
from ..notes.models import MAX_PRIVATE_NOTES_CHARS, MAX_SPEAKERS, TemplateId
from ..notes.series_key import SeriesKeyError, valid_series_key
from . import deletion, dictionaries, ownership, repository, series, turns, views, voice_names

logger = get_logger(__name__)

# Bodies of the small requests: one name (≤ 128 characters), a few voices'
# names, a meeting's title (≤ 256) or a language code. Each character
# escaped as `\uXXXX` takes six bytes, so 16 KiB holds the largest valid one
# many times over and refuses anything else with its size before it is parsed.
MAX_SMALL_BODY_BYTES = 16 * 1024
# Private notes: their character ceiling with every character escaped (six
# bytes), plus 1 KiB for the field names and the revision.
MAX_PRIVATE_NOTES_BODY_BYTES = 6 * MAX_PRIVATE_NOTES_CHARS + 1024


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class ProfileRequest(Strict):
    owner_name: str


class SelectedTurn(Strict):
    at_ms: int = Field(ge=0)
    speaker_key: str = Field(min_length=1, max_length=256)


class SpeakersRequest(Strict):
    names: dict[str, str | None] = Field(max_length=MAX_SPEAKERS)
    turn: SelectedTurn | None = None


class PrivateNotesRequest(Strict):
    text: str = Field(max_length=MAX_PRIVATE_NOTES_CHARS)
    base_revision: int = Field(ge=0)


class TitleRequest(Strict):
    # Bounded by `repository.meeting_title`, which refuses with the numbers.
    title: str


class SeriesRequest(Strict):
    """“Use the same for the whole series”: no dictionary leaves the series without one.

    `dictionary_id` is one, as Macs up to 0.10.1 send it; `dictionary_ids`
    is the whole list. One of the two (`dictionaries.named_ids`).
    """

    template_id: TemplateId
    dictionary_id: str | None = None
    dictionary_ids: list[str] | None = None


class LanguageRequest(Strict):
    # ISO 639-1, the shape `[meeting_transcription] language` takes.
    language: str = Field(pattern=r"^[a-z]{2}$")


def recording_of(value: str, field: str = "recording_id") -> str:
    try:
        return canonical_uuid(value)
    except ValueError:
        raise HubError(
            "invalid_parameters",
            f"Invalid recording identifier in {field}",
            numbers={"field": field},
        ) from None


def series_of(value: str | None) -> str:
    """A calendar series key from a query, or a refusal naming the field and its numbers."""
    if value is None:
        raise HubError(
            "invalid_parameters",
            "calendar_item_id missing: the calendar series",
            numbers={"field": "calendar_item_id"},
        )
    try:
        return valid_series_key(value)
    except SeriesKeyError as error:
        raise HubError(
            "invalid_parameters",
            f"Invalid calendar_item_id: {error.reason}",
            numbers={"field": "calendar_item_id", **error.numbers},
        ) from None


def digest_of(value: str | None) -> str | None:
    """A title's digest from a query (`series.title_digest`), or a refusal naming the field."""
    if value is None:
        return None
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise HubError(
            "invalid_parameters",
            "Invalid title_digest: expected the title SHA-256 in hexadecimal",
            numbers={"field": "title_digest", "chars": len(value), "expected_chars": 64},
        )
    return value


def since_of(value: str | None) -> int:
    """A change number from a query: ASCII digits only, so that neither a sign,
    spaces, `_` nor other scripts' digits pass as one."""
    if value is not None and value.isascii() and value.isdigit():
        # Past the 4,300 digits `int` reads it refuses, as for any other text.
        with suppress(ValueError):
            return int(value)
    raise HubError(
        "invalid_parameters",
        "since must be a whole number: the latest change the Mac read",
        numbers={"field": "since"},
    )


def integer(value: str | None, field: str, *, default: int, minimum: int, maximum: int) -> int:
    if value is None:
        return default
    try:
        number = int(value)
    except ValueError:
        number = None
    if number is None or not minimum <= number <= maximum:
        raise HubError(
            "invalid_parameters",
            f"{field} outside range: between {minimum} y {maximum}",
            numbers={"field": field, "min": minimum, "max": maximum},
        )
    return number


@dataclass(frozen=True)
class _Routes:
    """What the meeting routes share: the store, the device's identity, and the
    hub's own clock, settings and signals."""

    store: Any
    identity: Any
    bounded_body: Any
    store_executor: Any
    now: Any
    notes: Any
    default_language: str | None
    recording_changed: Any
    transcription_signal: Any
    diarization_configured: bool
    # The plugins' tables keyed by device and recording, deleted with a meeting.
    plugin_tables: tuple[str, ...]

    async def run(self, function):
        return await in_store(self.store_executor, function)

    async def body_of(self, request: Request, model, maximum: int):
        return parse(
            await self.bounded_body(request, maximum), model, "invalid_parameters", "Request"
        )

    async def read(self, function):
        """`function(db)` in one snapshot of the store."""

        def reading():
            with self.store.read_snapshot() as db:
                return function(db)

        return await self.run(reading)

    async def recording_device(self, request, recording):
        caller = self.identity(request)
        return await self.read(lambda db: ownership.device_for(db, recording, caller))

    def transcript(self, db, device, recording):
        repository.require(db, device, recording)
        return turns.read(self.store, db, device, recording, default_language=self.default_language)


def mount(
    app,
    store,
    identity,
    bounded_body,
    store_executor,
    now,
    notes,
    default_language,
    recording_changed,
    transcription_signal,
    diarization_configured,
    changes,
    plugin_tables,
):
    routes = _Routes(
        store,
        identity,
        bounded_body,
        store_executor,
        now,
        notes,
        default_language,
        recording_changed,
        transcription_signal,
        diarization_configured,
        plugin_tables,
    )
    dictionaries.mount(app, store, identity, bounded_body, routes.run)
    _mount_listing(app, routes)
    # Before `/v1/recordings/{recording_id}`, which would take «changes» as an id.
    _mount_changes(app, routes.identity, changes)
    _mount_recording(app, routes)
    _mount_final_pass(app, routes)
    _mount_user_edits(app, routes)


def _mount_listing(app, routes: _Routes):
    """The owner's name, the list of recordings and what a series shares."""

    @app.put("/v1/device/profile")
    async def put_profile(request: Request):
        device = routes.identity(request)
        payload = await routes.body_of(request, ProfileRequest, MAX_SMALL_BODY_BYTES)
        name = await routes.run(
            lambda: repository.set_owner_name(
                routes.store, device, payload.owner_name, routes.now()
            )
        )
        return JSONResponse({"owner_name": name})

    @app.get("/v1/recordings")
    async def list_recordings(
        request: Request,
        before_ms: str | None = None,
        before_id: str | None = None,
        limit: str | None = None,
    ):
        device = routes.identity(request)
        before = integer(before_ms, "before_ms", default=None, minimum=1, maximum=2**63 - 1)
        after = None if before_id is None else recording_of(before_id, "before_id")
        page = integer(
            limit, "limit", default=views.MAX_LIST_PAGE, minimum=1, maximum=views.MAX_LIST_PAGE
        )
        return JSONResponse(
            await routes.read(
                lambda db: views.device_listing(
                    routes.store, routes.notes.repository, db, device, before, page, after
                )
            )
        )

    @app.get("/v1/series/previous-meeting")
    async def previous_meeting(
        request: Request,
        calendar_item_id: str | None = None,
        before_ms: str | None = None,
        title_digest: str | None = None,
    ):
        """The earlier meeting of a series (or, failing that, of the same title)
        and its note's tasks, for Hoy."""
        device, key = routes.identity(request), series_of(calendar_item_id)
        title = digest_of(title_digest)
        if before_ms is None:
            raise HubError(
                "invalid_parameters",
                "before_ms missing: the next meeting's start",
                numbers={"field": "before_ms"},
            )
        before = integer(before_ms, "before_ms", default=None, minimum=1, maximum=2**63 - 1)
        found = await routes.read(
            lambda db: series.previous(
                routes.store, routes.notes.repository, db, device, key, before, title
            )
        )
        return JSONResponse({"calendar_item_id": key, "before_ms": before, "previous": found})

    @app.put("/v1/recordings/{recording_id}/series")
    async def put_series(recording_id: str, request: Request):
        """The template and the dictionaries of the meeting's series, saved together."""
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        payload = await routes.body_of(request, SeriesRequest, MAX_SMALL_BODY_BYTES)
        chosen = dictionaries.named_ids(payload, required=False, code="invalid_parameters")
        saved = await routes.run(
            lambda: series.use_for_series(
                routes.store,
                routes.notes.templates,
                device,
                recording,
                payload.template_id,
                chosen,
                routes.now(),
            )
        )
        return JSONResponse(saved)


def _mount_changes(app, identity, changes):
    """Which meetings changed after a number this hub gave (`runtime.recording_changes`)."""

    @app.get("/v1/recordings/changes")
    async def changed_recordings(request: Request, since: str | None = None):
        # The token before anything else: no answer, not even `latest`, without it.
        identity(request)
        number = since_of(since)
        return JSONResponse({"latest": changes.latest, "recordings": changes.since(number)})


def _mount_recording(app, routes: _Routes):
    """One recording: read, deleted, its turns, its voices and its final pass."""

    @app.get("/v1/recordings/{recording_id}")
    async def read_recording(recording_id: str, request: Request):
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        return JSONResponse(
            await routes.read(
                lambda db: views.document(
                    routes.store,
                    routes.notes.repository,
                    db,
                    device,
                    recording,
                    default_language=routes.default_language,
                )
            )
        )

    @app.delete("/v1/recordings/{recording_id}")
    async def delete_recording(recording_id: str, request: Request):
        """“Delete meeting” and “End without saving”: the recording and all
        that was made from it; done again, or never held, is done too."""
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        removed = await routes.run(
            lambda: deletion.delete(
                routes.store, device, recording, routes.now(), routes.plugin_tables
            )
        )
        # Counts only: never the title nor anything of the meeting.
        logger.info(
            "recording_deleted",
            extra={
                "event": "recording_deleted",
                "code": "recording_deleted",
                "op": current_op(),
                "device": device,
                "numbers": {
                    "chunks": removed["chunks"],
                    "groups": removed["transcription_groups"],
                    "notes": removed["recording_notes"],
                },
            },
        )
        routes.recording_changed(device, recording)
        return JSONResponse({"recording_id": recording, "deleted": True})

    @app.get("/v1/recordings/{recording_id}/turns")
    async def read_turns(recording_id: str, request: Request, offset: str | None = None):
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        start = integer(offset, "offset", default=0, minimum=0, maximum=2**31 - 1)
        return JSONResponse(
            await routes.read(
                lambda db: views.turns_page(routes.transcript(db, device, recording), start)
            )
        )

    @app.put("/v1/recordings/{recording_id}/speakers")
    async def put_speakers(recording_id: str, request: Request):
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        payload = await routes.body_of(request, SpeakersRequest, MAX_SMALL_BODY_BYTES)
        before = await routes.read(lambda db: routes.transcript(db, device, recording))
        keys = {speaker.key for speaker in before.speakers}
        await routes.run(
            lambda: voice_names.rename(
                routes.store,
                device,
                recording,
                payload.names,
                keys,
                routes.now(),
                turn=payload.turn,
            )
        )
        after = await routes.read(lambda db: routes.transcript(db, device, recording))
        routes.recording_changed(device, recording)
        return JSONResponse({"speakers": views.speakers(after)})


def _mount_final_pass(app, routes: _Routes):
    @app.post("/v1/recordings/{recording_id}/final-pass")
    async def request_final_pass(recording_id: str, request: Request):
        from ..meeting_final_pass import FinalPassRepository

        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        from ..transcription_preferences import final_pass_model

        model = await final_pass_model(request)
        await routes.run(
            lambda: FinalPassRepository(routes.store).request(
                device, recording, configured=routes.diarization_configured, model=model
            )
        )
        # The note stays as it is: «Rehacer resumen» is its own order
        # (`POST …/note`), which keeps the version edited by hand.
        routes.recording_changed(device, recording)
        return JSONResponse({"recording_id": recording, "requested": True})


def _mount_user_edits(app, routes: _Routes):
    """What the user writes on a recording: private notes, title and language."""

    @app.put("/v1/recordings/{recording_id}/private-notes")
    async def put_private_notes(recording_id: str, request: Request):
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        payload = await routes.body_of(request, PrivateNotesRequest, MAX_PRIVATE_NOTES_BODY_BYTES)
        revision = await routes.run(
            lambda: repository.save_private_notes(
                routes.store, device, recording, payload.text, payload.base_revision, routes.now()
            )
        )
        routes.recording_changed(device, recording)
        return JSONResponse({"revision": revision})

    @app.put("/v1/recordings/{recording_id}/title")
    async def put_title(recording_id: str, request: Request):
        """The user's name for the meeting; an empty one gives it back its own."""
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        payload = await routes.body_of(request, TitleRequest, MAX_SMALL_BODY_BYTES)
        await routes.run(
            lambda: repository.set_title(
                routes.store, device, recording, payload.title, routes.now()
            )
        )
        head = await routes.read(
            lambda db: views.heading(routes.store, routes.notes.repository, db, device, recording)
        )
        routes.recording_changed(device, recording)
        return JSONResponse({"title": head["title"]})

    @app.put("/v1/recordings/{recording_id}/language")
    async def put_language(recording_id: str, request: Request):
        """Transcribe the meeting in this language, and again what it has.

        The note, if one was asked for, is written again once the transcript
        is complete, with its template; the user's edits are set aside as when the
        template changes.
        """
        recording = recording_of(recording_id)
        device = await routes.recording_device(request, recording)
        payload = await routes.body_of(request, LanguageRequest, MAX_SMALL_BODY_BYTES)
        repeated = await routes.run(
            lambda: repository.change_language(
                routes.store,
                device,
                recording,
                payload.language,
                routes.default_language,
                routes.now(),
            )
        )
        if repeated:
            routes.transcription_signal.set()
            asked = await routes.read(
                lambda db: routes.notes.repository.inputs(device, recording, db=db)
            )
            if asked is not None:
                await routes.run(
                    lambda: routes.notes.repository.request(
                        device,
                        recording,
                        routes.now(),
                        routes.notes.configured,
                        template_id=asked.template_id,
                    )
                )
                routes.notes.signal.set()
        routes.recording_changed(device, recording)
        return JSONResponse({"language": payload.language, "requeued": repeated})
