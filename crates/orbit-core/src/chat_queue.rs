//! The messages the person wrote while the agent was busy, waiting on this
//! Mac in the order they were written (`AssistantState::queue`), each for
//! the conversation it was written in.
use crate::attachments::Attachment;
use crate::notice::Notice;
use crate::transition::AssistantState;
use serde::{Deserialize, Serialize};

/// Messages waiting on this Mac, across every conversation, the one sent
/// from the queue that the hub has not kept yet included. What it protects:
/// the encrypted `settings.snapshot` row, which holds each one whole (up to
/// `MAX_TEXT_BYTES`, 32 KiB, and its files' names) beside the turn, so four
/// add at most about 128 KiB of text to a row bounded at 1 MiB; and what the
/// person can review at a glance above the composer. Why 4: the same number
/// as the hub's waiting messages per conversation (`MAX_WAITING_TURNS` in
/// `server/orbit_hub/runtime/send.py`), which this queue never fills, since
/// it sends one at a time. It does not limit how long a message waits, the
/// turns the agent runs, nor what the hub keeps.
pub const MAX_QUEUED_MESSAGES: usize = 4;

/// What the person does with a message of the queue.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub enum QueuedAction {
    /// «Enviar ya»: it goes at once, interrupting the turn under way.
    SendNow,
    /// «Quitar»: it leaves the queue without being sent.
    Remove,
}

/// A message waiting for the turn under way to end.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct QueuedMessage {
    /// Its own id, which its turn keeps (`chat.send`'s id): sent again
    /// after a refusal, the hub never runs it twice.
    pub id: String,
    pub text: String,
    /// The files the hub already holds for it.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    #[cfg_attr(feature = "ts", ts(as = "Option<Vec<Attachment>>", optional))]
    pub attachments: Vec<Attachment>,
    #[cfg_attr(feature = "ts", ts(type = "number"))]
    pub at_ms: u64,
    /// The conversation it was written in; `None` is a new conversation of
    /// `agent_id` the hub has not named yet, which its first turn names.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub session_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub agent_id: Option<String>,
    /// Why the hub did not take it when it left the queue, as the turn's
    /// failure said it. While the first message of its conversation has a
    /// cause, nothing of that conversation leaves by itself: the person
    /// sends it now or removes it.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    #[cfg_attr(feature = "ts", ts(optional))]
    pub refused: Option<Notice>,
}

impl QueuedMessage {
    /// Whether it was written in the conversation open in `assistant`.
    pub fn belongs_to(&self, assistant: &AssistantState) -> bool {
        match &self.session_id {
            Some(session) => assistant.session_id.as_deref() == Some(session.as_str()),
            None => assistant.session_id.is_none() && assistant.agent_id == self.agent_id,
        }
    }
}
