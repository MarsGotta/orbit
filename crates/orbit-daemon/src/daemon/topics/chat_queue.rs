//! The open conversation's queue, and what the queue's ceiling counts.
use super::{ProjectTopic, TopicSource};
use orbit_core::{
    refusal::{Refusal, Resource},
    topics::{Knowledge, TopicData, TopicId, chat_queue::Value},
};

pub(super) struct Projector;

impl ProjectTopic for Projector {
    fn project(&self, source: &TopicSource<'_>) -> TopicData {
        let assistant = &source.state.durable.assistant;
        let data = TopicData::ChatQueue(Knowledge::Present {
            value: Value {
                // Only the open conversation's, never every conversation's.
                queued: assistant.open_conversation_queue().cloned().collect(),
                elsewhere: assistant.queue_elsewhere().cloned().collect(),
                total: assistant.queued_total() as u64,
            },
            as_of_ms: None,
        });
        match serde_json::to_vec(&data) {
            Ok(bytes) if bytes.len() <= TopicId::ChatQueue.max_bytes() => data,
            Ok(bytes) => TopicData::absent(
                TopicId::ChatQueue,
                Refusal::TooLarge {
                    resource: Resource::QueuedMessage,
                    bytes: bytes.len() as u64,
                    max_bytes: TopicId::ChatQueue.max_bytes() as u64,
                },
            ),
            Err(_error) => TopicData::absent(
                TopicId::ChatQueue,
                Refusal::EncodeFailed {
                    resource: Resource::IpcResponse,
                },
            ),
        }
    }
}

#[cfg(test)]
#[path = "chat_queue_tests.rs"]
mod tests;
