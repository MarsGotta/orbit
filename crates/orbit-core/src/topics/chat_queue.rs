//! The chat's queue: the messages the person wrote in the open conversation
//! while the agent was busy, waiting on this Mac (`AssistantState::queue`).
//! Its own topic, beside the assistant's: that one already carries a turn
//! and its work at their ceilings within its own.
use serde::{Deserialize, Serialize};

/// The topic's ceiling, in bytes of one frame. The queue at its ceilings —
/// four messages of 32 KiB (`MAX_TEXT_BYTES`) in characters that escape to
/// two bytes, each with ten files (the hub's `MAX_MESSAGE_ATTACHMENTS`)
/// named in 255 four-byte characters, in a conversation whose id is at its
/// 121 bytes and with a refusal — measured 313,433 bytes on 2026-12-24
/// (the daemon's `the_queue_at_its_ceilings_fits_its_topic`). Text of
/// control characters escapes to six bytes; such a queue is refused with its
/// size, as the assistant topic refuses such a turn. It protects one
/// subscriber's frame, below the largest topic (the assistant's, 432 KiB),
/// so the transport is no larger; it limits neither the queue nor a message.
pub const MAX_BYTES: usize = 352 * 1024;
/// Published as soon as it changes: it changes when the person sends,
/// removes or a turn ends, never while text streams.
pub const MIN_INTERVAL_MS: u64 = 0;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Value {
    /// The open conversation's waiting messages, oldest first; never another
    /// conversation's.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub queued: Vec<crate::QueuedMessage>,
    /// Every other conversation's, oldest first: listed apart, so none
    /// waits unseen, and each can be removed from here. Every message is in
    /// one list or the other, so the ceiling measured above holds whatever
    /// the split.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub elsewhere: Vec<crate::QueuedMessage>,
    /// What the queue's ceiling (`MAX_QUEUED_MESSAGES`) counts, every
    /// conversation's included: the interface says the queue is full with it.
    pub total: u64,
}
