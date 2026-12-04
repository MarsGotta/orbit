//! Hub-owned providers. Credentials are write-only and redact Debug output.
use crate::transcription_config::TranscriptionKey;
use serde::{Deserialize, Serialize};

macro_rules! wire_type {
    ($item:item) => {
        #[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
        #[cfg_attr(feature = "ts", derive(ts_rs::TS))]
        #[cfg_attr(
            feature = "ts",
            ts(export_to = "../../packages/orbit-ui/bridge/generated/")
        )]
        $item
    };
}

wire_type! {
    pub struct AiModel {
        pub id: String,
        pub capabilities: Vec<String>,
    }
}
wire_type! {
    pub struct AiProviderInput {
        pub name: String,
        pub kind: String,
        pub base_url: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub api_key: Option<TranscriptionKey>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub models: Option<Vec<AiModel>>,
    }
}
wire_type! {
    pub struct AiProvider {
        pub id: String,
        pub name: String,
        pub kind: String,
        pub base_url: Option<String>,
        pub key_configured: bool,
        pub models: Vec<AiModel>,
    }
}
wire_type! {
    pub struct AiChoice {
        pub provider_id: String,
        pub model: String,
    }
}
wire_type! {
    pub struct OrbitVoiceInput {
        pub provider_id: String,
        pub model: String,
        pub voice: String,
    }
}
wire_type! {
    pub struct OrbitVoice {
        pub id: String,
        pub provider_id: String,
        pub model: String,
        pub voice: String,
    }
}
wire_type! {
    pub struct PrivacyCopy {
        pub code: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub material: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub destination: Option<String>,
    }
}
wire_type! {
    pub struct AiFunction {
        pub id: String,
        pub provider_id: String,
        pub model: String,
        pub capability: String,
        pub privacy: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub privacy_copies: Option<Vec<PrivacyCopy>>,
    }
}
wire_type! {
    pub struct AiSettings {
        pub providers: Vec<AiProvider>,
        pub functions: Vec<AiFunction>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub agent_models: Option<bool>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub voices: Option<Vec<OrbitVoice>>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub default_voice_id: Option<String>,
    }
}
wire_type! {
    pub struct AgentModelChoice {
        pub provider_id: Option<String>,
        pub model: String,
    }
}
wire_type! {
    pub struct AgentModelItem {
        pub id: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub label: Option<String>,
    }
}
wire_type! {
    pub struct AgentModelGroup {
        pub provider_id: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub label: Option<String>,
        pub models: Vec<AgentModelItem>,
    }
}
wire_type! {
    pub struct AgentModels {
        pub default_model: Option<String>,
        pub choice: Option<AgentModelChoice>,
        pub options: Vec<AgentModelGroup>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        #[cfg_attr(feature = "ts", ts(optional))]
        pub catalogue_refusal: Option<crate::agent_config::AgentRefusal>,
    }
}
