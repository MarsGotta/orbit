"""Publish emit_ui with the same validator and durable assistant message."""

from ..errors import HubError
from ..genui.route import notify_surface
from ..genui.turn import UI_TURN_TTL_SECONDS
from ..genui.validation import make_surface


async def publish_surface(attempt, device, request):
    store = attempt.store
    call = attempt.call
    runtime = attempt.hub.runtimes.get(device)
    now_ms = round(attempt.hub.now() * 1000)
    surface = make_surface(request.spec, request.fallback)
    with store.transaction() as db:
        attempt.authorize(db)
        prompt = store.chat.current_prompt(db, call.conversation_id)
        if prompt is None:
            raise HubError("ui_turn_missing", "The turn has no admitted user message", 409)
        if now_ms - prompt["created_at_ms"] >= UI_TURN_TTL_SECONDS * 1000:
            raise HubError(
                "ui_turn_expired",
                "The turn's window for publishing a surface expired",
                409,
                {"ttl_seconds": UI_TURN_TTL_SECONDS},
            )
        if (
            store.chat.current_surface_answer(db, call.conversation_id) is None
            and db.execute(
                "SELECT message_id FROM external_turns WHERE conversation_id=? AND turn_id=?",
                (call.conversation_id, call.turn_id),
            ).fetchone()["message_id"]
            is not None
        ):
            raise HubError(
                "message_already_published", "Publish the surface before final text", 409
            )
        saved = store.chat.emit_ui(
            call.conversation_id,
            prompt["id"],
            surface,
            now_ms,
            transaction=db,
        )
    return await notify_surface(runtime, call.conversation_id, call.turn_id, *saved)
