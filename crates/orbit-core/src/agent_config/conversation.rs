//! Hub-owned conversation settings, carried through the existing agent bridge.
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub enum ResponseLanguage {
    Auto,
    En,
    Es,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct ConversationPreferences {
    pub language: ResponseLanguage,
    pub tone: String,
    pub about_you: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct ConversationPreferenceSettings {
    pub preferences: ConversationPreferences,
    #[cfg_attr(feature = "ts", ts(type = "number"))]
    pub max_tone_bytes: u64,
    #[cfg_attr(feature = "ts", ts(type = "number"))]
    pub max_about_you_bytes: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
pub struct ConversationInstructions {
    pub text: String,
    #[cfg_attr(feature = "ts", ts(type = "number"))]
    pub max_bytes: u64,
}
