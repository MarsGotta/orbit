use super::{FeatureAvailability, FeatureInput};
use crate::AppSnapshot;
use crate::topics::TopicFreshness;
use crate::{
    AssistantActivity, ChatMessage, ChatPending, ChatRole, VoiceNote, VoiceSnapshot, VoiceState,
};
use orbit_core::topics::{Knowledge, TopicData, TopicId, assistant::Activity};
use serde::{Deserialize, Serialize};
use ts_rs::TS;

pub type View = crate::ChatSnapshot;

pub fn project(input: &FeatureInput<'_>) -> View {
    let mut view = unobserved(input);
    queue(input, &mut view);
    let Some(cell) = input.topics.topic(TopicId::Assistant) else {
        return view;
    };
    let TopicData::Assistant(knowledge) = &cell.knowledge else {
        return view;
    };
    let value = match knowledge {
        Knowledge::Present { value, .. } => value,
        Knowledge::Unknown { why } => {
            let availability = FeatureAvailability::unknown_pending(why);
            view.availability = Some(availability.clone());
            view.voice.availability = Some(availability);
            return view;
        }
        Knowledge::Absent { refusal } => {
            let cause = refusal.to_string();
            view.availability = Some(FeatureAvailability::Absent {
                cause: cause.clone(),
            });
            view.voice.availability = Some(FeatureAvailability::Absent { cause });
            return view;
        }
    };
    view.availability = Some(match &cell.freshness {
        TopicFreshness::Current => FeatureAvailability::Current,
        TopicFreshness::Stale { since_ms } => FeatureAvailability::Stale {
            since_ms: *since_ms,
        },
    });
    view.session_id = value.session_id.clone();
    view.agent_id = value.agent_id.clone();
    view.speaking = value.speaking.clone();
    view.turn = value
        .turn
        .iter()
        .flat_map(|turn| std::iter::once(&turn.user).chain(turn.answer.as_ref()))
        .map(|message| chat_message(message, value.turn_in_flight && !message.complete))
        .collect();
    view.pending_voice = (!value.pending_voice.is_empty()).then(|| {
        value
            .pending_voice
            .iter()
            .map(|message| chat_message(message, false))
            .collect()
    });
    view.waiting_sessions.clone_from(&value.waiting_sessions);
    view.history_revision = value.history_revision;
    view.ui_actions.clone_from(&value.ui_actions);
    view.pending_contract = value.pending.as_ref().map(pending_contract);
    view.work = value.work.as_deref().cloned();
    view.warnings.clone_from(&value.warnings);
    view.device_id.clone_from(&value.device_id);
    view.devices.clone_from(&value.devices);
    // Voice input is the daemon's microphone. Whether the hub's voice can
    // read an answer aloud (`value.voice`, unknown until something is read)
    // says nothing about it; the call says that (`voice_unavailable`).
    view.voice.state = if value.voice_active {
        VoiceState::Listening
    } else {
        VoiceState::Idle
    };
    view.voice.too_short = value
        .short_voice_note
        .as_ref()
        .map(|short| crate::ShortVoiceNote {
            duration_ms: short.duration_ms,
            minimum_ms: short.minimum_ms,
        });
    view.voice.availability = view.availability.clone();
    view.activity = value.activity.as_ref().map(|activity| match activity {
        Activity::Transcribing => AssistantActivity::Transcribing,
        Activity::Thinking => AssistantActivity::Thinking,
        Activity::Responding => AssistantActivity::Responding,
        Activity::RetryingOpenai => AssistantActivity::RetryingOpenai,
        Activity::RetryingAnthropic => AssistantActivity::RetryingAnthropic,
    });
    view
}

/// The open conversation's queue, from its own topic; unknown until it
/// arrives, never «empty».
fn queue(input: &FeatureInput<'_>, view: &mut View) {
    if let Some(TopicData::ChatQueue(Knowledge::Present { value, .. })) = input
        .topics
        .topic(TopicId::ChatQueue)
        .map(|cell| &cell.knowledge)
    {
        view.queued.clone_from(&value.queued);
        view.queued_elsewhere.clone_from(&value.elsewhere);
        view.queued_total = Some(value.total);
    }
}

/// The chat before the assistant topic says anything: only the voice note
/// audio the app kept.
fn unobserved(input: &FeatureInput<'_>) -> View {
    View {
        availability: Some(FeatureAvailability::missing(input.topics)),
        session_id: None,
        agent_id: None,
        turn: Vec::new(),
        waiting_sessions: Default::default(),
        history_revision: None,
        ui_actions: Default::default(),
        pending_voice: None,
        queued: Vec::new(),
        queued_elsewhere: Vec::new(),
        queued_total: None,
        voice_audio: input.local.voice_audio.clone(),
        pending_contract: None,
        voice: VoiceSnapshot {
            state: VoiceState::Unknown,
            level: 0,
            availability: Some(FeatureAvailability::missing(input.topics)),
            too_short: None,
        },
        activity: None,
        speaking: None,
        work: None,
        warnings: Vec::new(),
        device_id: None,
        devices: None,
    }
}

/// What the assistant waits for from the user: an answer to its questions,
/// or an approval.
fn pending_contract(pending: &orbit_core::Approval) -> ChatPending {
    if pending.clarification {
        ChatPending::Clarify {
            id: pending.request_id.clone(),
            text: pending.description.clone(),
            choices: pending.choices.clone(),
            questions: pending
                .questions
                .iter()
                .map(|question| crate::ChatQuestion {
                    qid: question.qid.clone(),
                    question: question.question.clone(),
                    choices: question.choices.clone(),
                    multi_select: question.multi_select,
                })
                .collect(),
        }
    } else {
        ChatPending::Approval {
            id: pending.request_id.clone(),
            text: pending.description.clone(),
            choices: pending.choices.clone(),
            deletes: pending.deletes.map(|deletes| crate::ChatDeletion {
                paths: deletes.paths,
            }),
        }
    }
}

pub fn apply(view: &View, snapshot: &mut AppSnapshot) {
    snapshot.chat = view.clone();
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(tag = "command", rename_all = "snake_case")]
#[ts(export, export_to = "../../packages/orbit-ui/bridge/generated/")]
pub enum AssistantCommand {
    VoiceNoteAudio { message_id: String },
}

fn chat_message(message: &orbit_core::Message, streaming: bool) -> ChatMessage {
    ChatMessage {
        id: message.id.clone(),
        role: match message.role.as_str() {
            "user" => ChatRole::User,
            "assistant" => ChatRole::Assistant,
            _ => ChatRole::System,
        },
        text: message.text.clone(),
        at_ms: i64::try_from(message.at_ms).unwrap_or(i64::MAX),
        streaming,
        voice: message.voice.as_ref().map(|voice| VoiceNote {
            duration_ms: voice.duration_ms,
            transcript: voice.transcript.clone(),
            failure: voice
                .failure
                .as_ref()
                .map(|failure| crate::VoiceTranscriptionFailure {
                    code: failure.code.clone(),
                    provider_status: failure.provider_status,
                    hub_status: failure.hub_status,
                    timeout_ms: failure.timeout_ms,
                    bytes: failure.bytes.map(|bytes| bytes.to_string()),
                    max_bytes: failure.max_bytes.map(|bytes| bytes.to_string()),
                    attempts: failure.attempts,
                }),
            audio_available: voice.audio_available,
        }),
        receipts: Vec::new(),
        attachments: message.attachments.clone(),
        // The turn's work rides the topic beside it (`ChatSnapshot.work`).
        work: None,
        ui: None,
        ui_action: None,
    }
}
