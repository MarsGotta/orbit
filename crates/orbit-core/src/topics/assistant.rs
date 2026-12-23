//! The live turn: the open conversation, the turn in progress and
//! what is pending. The conversation's messages are read from the hub.
use crate::{
    Approval, Turn,
    topics::{Knowledge, Pending},
};
use serde::{Deserialize, Serialize};

/// The topic's ceiling, in bytes of one frame. Each ceiling protects one
/// subscriber's frame allocation and actor serialization time, using the
/// measured payloads; none limits stored data or grants permission.
///
/// One turn, never the conversation (the app reads that from the
/// hub), and the agent's work in it. A turn at its ceilings — a 32 KiB
/// question, a 96 KiB answer (`MAX_TEXT_BYTES` and three times it) and a
/// 16 KB pending description — in characters that escape to two bytes
/// (quotes, line breaks) measured 294,695 bytes; with its work at its
/// ceilings (`agent_work`: every step kept, in four-byte characters, and
/// the one plan) 419,779 (407,761 when first measured). The Macs the
/// steps name add theirs at their ceilings (`hub_devices`: each step's,
/// the turn's eight and the 64 a `devices` event may list): 437,914 on
/// 2026-12-23, under 432 KiB (442,368; the daemon's
/// `a_turn_and_its_work_at_their_ceilings_fit_the_topic`). Control
/// characters escape to six bytes; such a turn is refused with its size.
pub const MAX_BYTES: usize = 432 * 1024;
/// 100 ms bounds streamed-text redraws, not hub message throughput.
pub const MIN_INTERVAL_MS: u64 = 100;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Activity {
    Transcribing,
    Thinking,
    Responding,
    RetryingOpenai,
    RetryingAnthropic,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VoiceAbsence {
    SpeechUnavailable,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum VoiceAvailability {
    Unknown { why: Pending },
    Absent { code: VoiceAbsence },
    Present,
}

/// The result of one command from this interface. The action and fields do
/// not travel with its progress or refusal.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(
    feature = "ts",
    derive(ts_rs::TS),
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct UiActionStatus {
    pub submission_id: String,
    #[serde(flatten)]
    pub outcome: UiActionOutcome,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "state", rename_all = "snake_case")]
#[cfg_attr(
    feature = "ts",
    derive(ts_rs::TS),
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub enum UiActionOutcome {
    Pending,
    Accepted,
    Refused { refusal: UiActionRefusal },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(
    feature = "ts",
    derive(ts_rs::TS),
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct UiActionRefusal {
    pub code: String,
    #[cfg_attr(feature = "ts", ts(type = "Record<string, number | undefined>"))]
    pub numbers: std::collections::BTreeMap<String, u64>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Value {
    /// The open conversation, `None` before its first turn.
    pub session_id: Option<String>,
    /// The agent the open conversation is with; `None` is the default one.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub agent_id: Option<String>,
    /// The turn in progress, or the last one until another begins. Boxed:
    /// two messages would make every topic frame as large as this one.
    pub turn: Option<Box<Turn>>,
    /// Voice notes the hub has not taken yet that a later turn replaced,
    /// kept on this Mac (`DurableState::pending_voice`).
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub pending_voice: Vec<crate::Message>,
    pub pending: Option<Approval>,
    #[serde(default, skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub waiting_sessions: std::collections::BTreeMap<String, String>,
    /// Changes when the open conversation should reread the hub's history.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub history_revision: Option<u64>,
    #[serde(default, skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub ui_actions: std::collections::BTreeMap<String, UiActionStatus>,
    pub voice_active: bool,
    pub turn_in_flight: bool,
    pub activity: Option<Activity>,
    pub voice: VoiceAvailability,
    /// The answer being read aloud at the user's request («Escuchar»), by
    /// its message id, from the order until the helper says it ended.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub speaking: Option<String>,
    #[serde(default = "unknown_call")]
    pub call: Knowledge<Option<crate::voice::CallState>>,
    /// The last voice note not sent for being too short, with its numbers.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub short_voice_note: Option<crate::voice::ShortVoiceNote>,
    /// What the agent did in the turn in progress, or the last one.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub work: Option<Box<crate::agent_work::AgentWork>>,
    /// The call's microphone is muted («Silenciar»), as the Mac confirmed
    /// it: the assistant does not hear the user, who still hears it.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub microphone_muted: bool,
    /// The open call has heard at least one microphone frame. `listening`
    /// only says the microphone opened: macOS may stop the engine as it
    /// starts and the helper start it again, seconds without a frame. False
    /// before the first frame and outside a call.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub call_heard_audio: bool,
    /// The hub's warnings about the open conversation, in the hub's words,
    /// oldest first: shown as they came, never translated.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub warnings: Vec<String>,
    /// This Mac, by the hub's id for it (`ready.device_id`): a step that
    /// used it names no Mac.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub device_id: Option<String>,
    /// Whether each of the hub's Macs is connected, by id, as the hub's
    /// last `devices` on this link said (`hub_devices`). `None` before it
    /// arrives, from an older hub and once the link is lost: every Mac is
    /// then unknown, as is one the event did not list.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub devices: Option<std::collections::BTreeMap<String, crate::hub_devices::DeviceLink>>,
}

fn unknown_call() -> Knowledge<Option<crate::voice::CallState>> {
    Knowledge::Unknown {
        why: Pending::NotObservedYet,
    }
}
