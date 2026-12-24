//! What the person writes while the agent is busy: kept in order on this
//! Mac, sent one per turn in the conversation it was written in, sent now
//! («Enviar ya», which interrupts the turn under way) or removed
//! («Quitar»), and put back first, with the hub's cause, when the hub
//! refuses one that left the queue.
use super::{AssistantState, chat};
use crate::attachments::Attachment;
use crate::chat_queue::{MAX_QUEUED_MESSAGES, QueuedMessage};
use crate::model::{DurableState, MAX_TEXT_BYTES};
use crate::notice::Notice;
use crate::refusal::{Operation, Refusal, Resource};
use crate::transition::Step;

/// The person sends what they wrote: now, when nothing is under way in the
/// open conversation and nothing of it waits; otherwise behind what waits.
/// `voice_in_progress` is the daemon's: a voice note or a call turn being
/// captured or transcribed.
pub(in crate::transition) fn write(
    assistant: &mut AssistantState,
    id: String,
    text: String,
    attachments: Vec<Attachment>,
    voice_in_progress: bool,
    cx: &mut Step,
) -> Result<(), Refusal> {
    let waits = voice_in_progress
        || occupied(assistant, cx.before)
        || assistant
            .queue
            .iter()
            .any(|queued| queued.belongs_to(assistant));
    if !waits {
        return chat::submit(assistant, id, text, attachments, cx);
    }
    cx.before.privacy.ensure_active()?;
    cx.before.link.ensure_online()?;
    let received_bytes = text.len();
    let text = text.trim().to_owned();
    if (text.is_empty() && attachments.is_empty()) || text.len() > MAX_TEXT_BYTES {
        return Err(chat::text_length(received_bytes));
    }
    let count = assistant.queued_total();
    if count >= MAX_QUEUED_MESSAGES {
        return Err(Refusal::TooMany {
            resource: Resource::QueuedMessage,
            count: count as u64,
            max: MAX_QUEUED_MESSAGES as u64,
        });
    }
    assistant.queue.push(QueuedMessage {
        id,
        text,
        attachments,
        at_ms: chat::observed_at_ms(cx.now_ms),
        session_id: assistant.session_id.clone(),
        agent_id: assistant.agent_id.clone(),
        refused: None,
    });
    Ok(())
}

/// The next message to leave the queue, by its position: the first of the
/// open conversation, once nothing is under way and the hub can take it.
/// A first message the hub refused holds the rest.
pub(crate) fn next(state: &DurableState) -> Option<usize> {
    let assistant = &state.assistant;
    if state.privacy.stopped() || state.link.ensure_online().is_err() || occupied(assistant, state)
    {
        return None;
    }
    assistant
        .queue
        .iter()
        .position(|queued| queued.belongs_to(assistant))
        .filter(|&at| assistant.queue[at].refused.is_none())
}

/// The next message goes, as a turn of its own; nothing goes while a turn
/// is under way or the first message waits for the person.
pub(in crate::transition) fn send_next(
    assistant: &mut AssistantState,
    cx: &mut Step,
) -> Result<(), Refusal> {
    match next(cx.before) {
        Some(at) => send(assistant, at, cx),
        None => Ok(()),
    }
}

/// «Enviar ya»: the turn under way is interrupted, as «Interrumpir» does,
/// and this message goes at once, before the others.
pub(in crate::transition) fn send_now(
    assistant: &mut AssistantState,
    id: &str,
    cx: &mut Step,
) -> Result<(), Refusal> {
    cx.before.privacy.ensure_active()?;
    cx.before.link.ensure_online()?;
    if cx.before.voice.recording_voice_note() {
        return Err(busy(Operation::Audio));
    }
    if transcribing(assistant) {
        return Err(busy(Operation::VoiceTranscription));
    }
    let at = position(assistant, id)?;
    if assistant.active_request.is_some() {
        super::interrupt(assistant, cx);
    }
    send(assistant, at, cx)
}

/// «Quitar»: the message leaves the queue without being sent, from the
/// open conversation or from the line that lists the others' (one never
/// opened again would otherwise hold its place under the ceiling forever).
pub(in crate::transition) fn remove(
    assistant: &mut AssistantState,
    id: &str,
) -> Result<(), Refusal> {
    let at = assistant
        .queue
        .iter()
        .position(|queued| queued.id == id)
        .ok_or(Refusal::NotFound {
            resource: Resource::QueuedMessage,
        })?;
    assistant.queue.remove(at);
    Ok(())
}

/// The hub kept the message of the turn `id` (`chat.session` under its
/// id): from now on its turn ends as any other, and never comes back.
pub(in crate::transition) fn kept(assistant: &mut AssistantState, id: &str) {
    assistant.queue_sent.take_if(|sent| sent == id);
}

/// The turn under way failed before the hub kept its message, which had
/// left the queue: it goes back first, with the cause, and holds the rest.
/// It is never sent again by itself; its turn leaves the thread, since the
/// hub has no such message.
pub(super) fn send_back(assistant: &mut AssistantState, cause: &Notice) {
    let Some(id) = assistant.queue_sent.take() else {
        return;
    };
    if assistant.active_request.as_deref() != Some(id.as_str()) {
        return;
    }
    let Some(turn) = assistant.turn.take_if(|turn| turn.user.id == id) else {
        return;
    };
    let message = QueuedMessage {
        id,
        text: turn.user.text,
        attachments: turn.user.attachments,
        at_ms: turn.user.at_ms,
        session_id: assistant.session_id.clone(),
        agent_id: assistant.agent_id.clone(),
        refused: Some(cause.clone()),
    };
    assistant.queue.insert(0, message);
}

/// The hub no longer has the open conversation, which is left for a new
/// one: what waited for it waits in the new one, held until the person
/// sends it, with the cause.
pub(super) fn follow_lost_conversation(assistant: &mut AssistantState, cause: &Notice) {
    let Some(session) = assistant.session_id.clone() else {
        return;
    };
    let mut held = false;
    for queued in assistant
        .queue
        .iter_mut()
        .filter(|queued| queued.session_id.as_deref() == Some(session.as_str()))
    {
        queued.session_id = None;
        if !held && queued.refused.is_none() {
            queued.refused = Some(cause.clone());
        }
        held = true;
    }
}

/// The new conversation of the open agent has just been named `id`: what
/// was written in it before it existed is now that conversation's.
pub(super) fn adopt_new_conversation(assistant: &mut AssistantState, id: &str) {
    let agent = assistant.agent_id.clone();
    for queued in assistant
        .queue
        .iter_mut()
        .filter(|queued| queued.session_id.is_none() && queued.agent_id == agent)
    {
        queued.session_id = Some(id.to_owned());
    }
}

fn send(assistant: &mut AssistantState, at: usize, cx: &mut Step) -> Result<(), Refusal> {
    let message = assistant.queue.remove(at);
    let id = message.id.clone();
    chat::submit(assistant, message.id, message.text, message.attachments, cx)?;
    assistant.queue_sent = Some(id);
    Ok(())
}

/// The open conversation's message `id`; another conversation's is not
/// sent from this one, where it would land in the wrong conversation.
fn position(assistant: &AssistantState, id: &str) -> Result<usize, Refusal> {
    assistant
        .queue
        .iter()
        .position(|queued| queued.id == id && queued.belongs_to(assistant))
        .ok_or(Refusal::NotFound {
            resource: Resource::QueuedMessage,
        })
}

/// Something is under way that a message waits for: a turn, the agent's
/// question, a voice note being recorded or transcribed.
fn occupied(assistant: &AssistantState, state: &DurableState) -> bool {
    assistant.active_request.is_some()
        || assistant.pending_approval.is_some()
        || state.voice.recording_voice_note()
        || transcribing(assistant)
}

/// The turn's voice note has no words yet and has not failed.
fn transcribing(assistant: &AssistantState) -> bool {
    assistant.turn.as_ref().is_some_and(|turn| {
        turn.user
            .voice
            .as_ref()
            .is_some_and(|voice| voice.transcript.is_none() && voice.failure.is_none())
    })
}

fn busy(operation: Operation) -> Refusal {
    Refusal::Busy {
        operation,
        retry_after_ms: None,
    }
}
