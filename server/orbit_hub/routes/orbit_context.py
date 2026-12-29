"""Authenticated Mac reads and writes for Orbit's conversation settings."""

from functools import partial

from fastapi import Request

from ..assistant import orbit_context as context
from ..assistant.backend import Instructions
from ..errors import HubError
from ..log import in_store
from ..notes.http import parse

# Six bytes per control character after JSON escaping, with 1 KiB for
# field names, language and delimiters. These bound HTTP input before
# decoding; the limits on the actual fields are independent.
_PREFERENCES_BODY_BYTES = 6 * (context.MAX_TONE_BYTES + context.MAX_ABOUT_YOU_BYTES) + 1024
_INSTRUCTIONS_BODY_BYTES = 6 * context.MAX_CONVERSATION_INSTRUCTIONS_BYTES + 1024


def _preferences_body(preferences: context.Preferences) -> dict:
    return {
        "preferences": preferences.model_dump(),
        "max_tone_bytes": context.MAX_TONE_BYTES,
        "max_about_you_bytes": context.MAX_ABOUT_YOU_BYTES,
    }


def _instructions_body(text: str) -> dict:
    return {"text": text, "max_bytes": context.MAX_CONVERSATION_INSTRUCTIONS_BYTES}


def mount(app, hub, identity, bounded_body):
    store, executor = hub.store, hub.store_executor

    def preferences():
        with store.read_snapshot() as db:
            return _preferences_body(context.read_preferences(store, db))

    def instructions(device, session):
        # A conversation's instructions are the conversation's: every paired
        # Mac of the person reads them, as it reads its messages. A Codex
        # draft, which is no conversation yet, stays its Mac's.
        with store.read_snapshot() as db:
            if not store.chat.session(None, session)["stored_id"]:
                store.chat.session(device, session)
            return _instructions_body(context.read_instructions(store, db, session))

    @app.get("/v1/settings/conversation-preferences")
    async def read_preferences(request: Request):
        identity(request)
        return await in_store(executor, preferences)

    @app.put("/v1/settings/conversation-preferences")
    async def write_preferences(request: Request):
        device = identity(request)
        value = parse(
            await bounded_body(request, _PREFERENCES_BODY_BYTES),
            context.Preferences,
            "invalid_conversation_context",
            "Preferences",
        )
        context.check_size("tone", value.tone, context.MAX_TONE_BYTES)
        context.check_size("about_you", value.about_you, context.MAX_ABOUT_YOU_BYTES)
        await in_store(executor, context.write_preferences, store, device, value)
        return _preferences_body(value)

    @app.get("/v1/sessions/{session_id}/instructions")
    async def read_instructions(session_id: str, request: Request):
        device = identity(request)
        if session_id == "new":
            return _instructions_body("")
        return await in_store(executor, instructions, device, session_id)

    @app.put("/v1/sessions/{session_id}/instructions")
    async def write_instructions(session_id: str, request: Request):
        device = identity(request)
        value = parse(
            await bounded_body(request, _INSTRUCTIONS_BODY_BYTES),
            context.ConversationInstructions,
            "invalid_conversation_context",
            "Instructions",
        )
        context.check_size("text", value.text, context.MAX_CONVERSATION_INSTRUCTIONS_BYTES)
        text = value.text if value.text.strip() else ""
        draft_agent = value.draft_agent_id
        if (
            draft_agent is not None
            and hub.agents.get(draft_agent).answers.instructions is not Instructions.ON_OPENING
        ):
            raise HubError(
                "invalid_conversation_context",
                "Only Codex takes instructions in a conversation draft",
            )
        write = partial(
            context.write_instructions,
            store,
            device,
            session_id,
            text,
            draft_agent,
            hub.now,
        )
        if draft_agent is not None or text or store.chat.session(None, session_id)["stored_id"]:
            await in_store(executor, write)
        elif (runtime := hub.runtimes.get(device)) is None:
            # Removing a draft must wait for a first send that is opening its
            # thread. With no device runtime, the small delete can run on the
            # loop before a socket can create one and start a send.
            write()
        else:
            async with (
                runtime.conversations.using(session_id) as conversation,
                conversation.admission,
            ):
                await in_store(executor, write)
        return _instructions_body(text)
