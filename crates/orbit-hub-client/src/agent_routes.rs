//! HTTP paths and request bodies for agent and AI settings calls.
use orbit_core::{
    agent_config::AgentCall,
    ai_config::{AiChoice, AiProviderInput, OrbitVoiceInput},
};
use reqwest::{Method, Url};
use serde_json::{Value, json};

pub(super) struct HubRoute {
    pub(super) method: Method,
    segments: Vec<String>,
    pub(super) body: Option<Value>,
}

impl HubRoute {
    pub(super) fn url(&self, base: &Url) -> Result<Url, ()> {
        let mut url = base.clone();
        url.path_segments_mut()?
            .pop_if_empty()
            // Each segment is percent-encoded: a name is never a path.
            .extend(&self.segments);
        Ok(url)
    }
}

type RouteParts = (Method, Vec<String>, Option<Value>);

pub(super) fn route(call: &AgentCall) -> HubRoute {
    let (method, segments, body) = route_parts(call);
    HubRoute {
        method,
        segments,
        body,
    }
}

fn route_parts(call: &AgentCall) -> RouteParts {
    use AgentCall::*;

    let agent = |tail: &[&str]| agent_segments(agent_id(call), tail);
    match call {
        ConversationPreferences => preferences_route(Method::GET, None),
        SaveConversationPreferences { preferences } => {
            preferences_route(Method::PUT, Some(serde_json::json!(preferences)))
        }
        ConversationInstructions { session_id } => {
            instructions_route(Method::GET, session_id, None)
        }
        SaveConversationInstructions {
            session_id,
            text,
            draft_agent_id,
        } => {
            let mut body = json!({ "text": text });
            if let Some(agent_id) = draft_agent_id {
                body["draft_agent_id"] = json!(agent_id);
            }
            instructions_route(Method::PUT, session_id, Some(body))
        }
        AiSettings => read_route(),
        AiProviderSave {
            provider_id,
            provider,
        } => provider_route(provider_id, provider),
        AiFunctionSave { function, choice } => function_route(function, choice),
        AiVoiceSave { voice_id, voice } => save_voice_route(voice_id, voice),
        AiDefaultVoice { voice_id } => default_voice_route(voice_id),
        Voice { voice_id, .. } => voice_choice_route(agent(&["voice"]), voice_id),
        Models { .. } => (Method::GET, agent(&["model"]), None),
        ModelSave { choice, .. } => put(agent(&["model"]), json!({ "choice": choice })),
        TranscriptionSettings => transcription_route(Method::GET, None),
        TranscriptionSave { model, api_key } => transcription_route(
            Method::PUT,
            Some(serde_json::json!({ "model": model, "api_key": api_key })),
        ),
        Config { .. } => (Method::GET, agent(&["config"]), None),
        WorkingFolder { path, .. } => working_folder_route(agent(&["working-folder"]), path),
        Personality { text, .. } => put(agent(&["personality"]), json!({ "text": text })),
        Access { groups, .. } => put(agent(&["access"]), json!({ "groups": groups })),
        Skill { name, .. } => (Method::GET, agent(&["skills", name]), None),
        SkillSave { name, content, .. } => {
            put(agent(&["skills", name]), json!({ "content": content }))
        }
        SkillEnabled { name, enabled, .. } => put(
            agent(&["skills", name, "enabled"]),
            json!({ "enabled": enabled }),
        ),
        SkillDelete { name, .. } => (Method::DELETE, agent(&["skills", name]), None),
        Profile {
            name,
            description,
            color,
            primary,
            ..
        } => profile_route(agent(&["profile"]), name, description, color, *primary),
        Add {
            service,
            name,
            description,
            color,
            access,
        } => add_route(service, name, description, color, access),
        Remove { .. } => (Method::DELETE, agent(&[]), None),
        SignIn { .. } => (Method::POST, agent(&["sign-in"]), None),
        SignInStatus { .. } => (Method::GET, agent(&["sign-in"]), None),
        SignInCode { code, .. } => (
            Method::POST,
            agent(&["sign-in", "code"]),
            Some(serde_json::json!({ "code": code })),
        ),
        SignInCancel { .. } => (Method::DELETE, agent(&["sign-in"]), None),
        SignOut { .. } => (Method::POST, agent(&["sign-out"]), None),
    }
}

/// The agent named by a call scoped to an existing agent.
fn agent_id(call: &AgentCall) -> Option<&str> {
    use AgentCall::*;

    match call {
        Config { agent_id }
        | WorkingFolder { agent_id, .. }
        | Voice { agent_id, .. }
        | Models { agent_id }
        | ModelSave { agent_id, .. }
        | Personality { agent_id, .. }
        | Access { agent_id, .. }
        | Skill { agent_id, .. }
        | SkillSave { agent_id, .. }
        | SkillEnabled { agent_id, .. }
        | SkillDelete { agent_id, .. }
        | Profile { agent_id, .. }
        | Remove { agent_id }
        | SignIn { agent_id }
        | SignInStatus { agent_id }
        | SignInCode { agent_id, .. }
        | SignInCancel { agent_id }
        | SignOut { agent_id } => Some(agent_id),
        ConversationPreferences
        | SaveConversationPreferences { .. }
        | ConversationInstructions { .. }
        | SaveConversationInstructions { .. }
        | AiSettings
        | AiProviderSave { .. }
        | AiFunctionSave { .. }
        | AiVoiceSave { .. }
        | AiDefaultVoice { .. }
        | Add { .. }
        | TranscriptionSettings
        | TranscriptionSave { .. } => None,
    }
}

fn save_voice_route(id: &str, voice: &OrbitVoiceInput) -> RouteParts {
    (
        Method::PUT,
        ["v1", "settings", "ai", "voices", id]
            .map(str::to_owned)
            .into(),
        Some(serde_json::json!(voice)),
    )
}

fn default_voice_route(voice_id: &Option<String>) -> RouteParts {
    voice_choice_route(
        ["v1", "settings", "ai", "default-voice"]
            .map(str::to_owned)
            .into(),
        voice_id,
    )
}

fn voice_choice_route(segments: Vec<String>, voice_id: &Option<String>) -> RouteParts {
    (
        Method::PUT,
        segments,
        Some(serde_json::json!({ "voice_id": voice_id })),
    )
}

fn add_route(
    service: &str,
    name: &str,
    description: &str,
    color: &str,
    access: &orbit_core::agent_config::AccessGroups,
) -> RouteParts {
    (
        Method::POST,
        agent_segments(None, &[]),
        Some(serde_json::json!({
            "service": service, "name": name, "description": description,
            "color": color, "access": access
        })),
    )
}

fn working_folder_route(segments: Vec<String>, path: &str) -> RouteParts {
    (
        Method::PUT,
        segments,
        Some(serde_json::json!({ "path": path })),
    )
}

fn put(segments: Vec<String>, body: Value) -> RouteParts {
    (Method::PUT, segments, Some(body))
}

fn preferences_route(method: Method, body: Option<Value>) -> RouteParts {
    (
        method,
        ["v1", "settings", "conversation-preferences"]
            .map(str::to_owned)
            .into(),
        body,
    )
}

fn instructions_route(method: Method, session: &str, body: Option<Value>) -> RouteParts {
    (
        method,
        ["v1", "sessions", session, "instructions"]
            .map(str::to_owned)
            .into(),
        body,
    )
}

fn transcription_route(method: Method, body: Option<Value>) -> RouteParts {
    (
        method,
        ["v1", "settings", "transcription"]
            .map(str::to_owned)
            .into(),
        body,
    )
}

fn profile_route(
    segments: Vec<String>,
    name: &str,
    description: &str,
    color: &str,
    primary: bool,
) -> RouteParts {
    (
        Method::PUT,
        segments,
        Some(
            serde_json::json!({"name": name, "description": description, "color": color, "primary": primary}),
        ),
    )
}

fn agent_segments(agent_id: Option<&str>, tail: &[&str]) -> Vec<String> {
    ["v1", "agents"]
        .into_iter()
        .chain(agent_id)
        .chain(tail.iter().copied())
        .map(str::to_owned)
        .collect()
}

fn read_route() -> RouteParts {
    (
        Method::GET,
        vec!["v1".into(), "settings".into(), "ai".into()],
        None,
    )
}

fn provider_route(id: &str, provider: &AiProviderInput) -> RouteParts {
    let body = serde_json::json!({"name": provider.name, "kind": provider.kind, "base_url": provider.base_url, "api_key": provider.api_key, "models": provider.models});
    save_route("providers", id, body)
}

fn function_route(id: &str, choice: &AiChoice) -> RouteParts {
    save_route(
        "functions",
        id,
        serde_json::json!({"provider_id": choice.provider_id, "model": choice.model}),
    )
}

fn save_route(kind: &str, id: &str, body: Value) -> RouteParts {
    (
        Method::PUT,
        vec![
            "v1".into(),
            "settings".into(),
            "ai".into(),
            kind.into(),
            id.into(),
        ],
        Some(body),
    )
}

#[cfg(test)]
mod tests {
    #![allow(clippy::expect_used)] // Fixture assertions only.

    use super::*;
    use orbit_core::agent_config::{AccessGroups, AgentConfig};
    use serde_json::json;

    #[test]
    fn model_calls_read_and_write_only_the_named_assistant() {
        for (request, method, body) in [
            (
                json!({"call": "models", "agent_id": "vega"}),
                Method::GET,
                None,
            ),
            (
                json!({"call": "model_save", "agent_id": "vega", "choice": null}),
                Method::PUT,
                Some(json!({"choice": null})),
            ),
            (
                json!({"call": "model_save", "agent_id": "vega",
                       "choice": {"provider_id": "cedar", "model": "cedar-tools"}}),
                Method::PUT,
                Some(json!({"choice": {"provider_id": "cedar", "model": "cedar-tools"}})),
            ),
        ] {
            let call = serde_json::from_value(request).expect("model call");
            let routed = route(&call);
            assert_eq!(routed.method, method);
            assert_eq!(routed.segments, ["v1", "agents", "vega", "model"]);
            assert_eq!(routed.body, body);
        }
    }

    #[test]
    fn each_call_names_its_route_method_and_body() {
        let groups = AccessGroups {
            screen: false,
            control: true,
            calendar: true,
            meetings: false,
            files: true,
            notes: true,
        };
        let cases = [
            (
                AgentCall::Config {
                    agent_id: "vega".into(),
                },
                Method::GET,
                vec!["v1", "agents", "vega", "config"],
                None,
            ),
            (
                AgentCall::Personality {
                    agent_id: "vega".into(),
                    text: "Sé breve.".into(),
                },
                Method::PUT,
                vec!["v1", "agents", "vega", "personality"],
                Some(json!({"text": "Sé breve."})),
            ),
            (
                AgentCall::Access {
                    agent_id: "vega".into(),
                    groups,
                },
                Method::PUT,
                vec!["v1", "agents", "vega", "access"],
                Some(
                    json!({"groups": {"screen": false, "control": true, "calendar": true,
                                       "meetings": false, "files": true, "notes": true}}),
                ),
            ),
            (
                AgentCall::Skill {
                    agent_id: "vega".into(),
                    name: "resumen-diario".into(),
                },
                Method::GET,
                vec!["v1", "agents", "vega", "skills", "resumen-diario"],
                None,
            ),
            (
                AgentCall::SkillSave {
                    agent_id: "vega".into(),
                    name: "resumen-diario".into(),
                    content: "---\nname: resumen-diario\n---\n".into(),
                },
                Method::PUT,
                vec!["v1", "agents", "vega", "skills", "resumen-diario"],
                Some(json!({"content": "---\nname: resumen-diario\n---\n"})),
            ),
            (
                AgentCall::SkillEnabled {
                    agent_id: "vega".into(),
                    name: "resumen-diario".into(),
                    enabled: false,
                },
                Method::PUT,
                vec![
                    "v1",
                    "agents",
                    "vega",
                    "skills",
                    "resumen-diario",
                    "enabled",
                ],
                Some(json!({"enabled": false})),
            ),
            (
                AgentCall::SkillDelete {
                    agent_id: "vega".into(),
                    name: "resumen-diario".into(),
                },
                Method::DELETE,
                vec!["v1", "agents", "vega", "skills", "resumen-diario"],
                None,
            ),
        ];
        for (call, method, segments, body) in cases {
            let route = route(&call);
            assert_eq!(route.method, method, "{call:?}");
            assert_eq!(route.segments, segments, "{call:?}");
            assert_eq!(route.body, body, "{call:?}");
        }

        let call = AgentCall::Skill {
            agent_id: "vega/lab".into(),
            name: "../resumen #día".into(),
        };
        let base = Url::parse("https://hub.example/").expect("hub fixture");
        let url = route(&call).url(&base).expect("HTTP fixture");
        assert_eq!(
            url.as_str(),
            "https://hub.example/v1/agents/vega%2Flab/skills/..%2Fresumen%20%23d%C3%ADa"
        );
    }

    #[test]
    fn each_assistant_call_names_its_route_method_and_body() {
        let groups = AccessGroups {
            screen: true,
            control: false,
            calendar: true,
            meetings: true,
            files: true,
            notes: true,
        };
        let cases = [
            (
                AgentCall::Profile {
                    agent_id: "vega".into(),
                    name: "Nova".into(),
                    description: "Programa conmigo".into(),
                    color: "c2".into(),
                    primary: true,
                },
                Method::PUT,
                vec!["v1", "agents", "vega", "profile"],
                Some(
                    json!({"name": "Nova", "description": "Programa conmigo", "color": "c2",
                            "primary": true}),
                ),
            ),
            (
                AgentCall::Add {
                    service: "codex".into(),
                    name: "Nova".into(),
                    description: String::new(),
                    color: "c3".into(),
                    access: groups,
                },
                Method::POST,
                vec!["v1", "agents"],
                Some(
                    json!({"service": "codex", "name": "Nova", "description": "", "color": "c3",
                            "access": {"screen": true, "control": false, "calendar": true,
                                       "meetings": true, "files": true, "notes": true}}),
                ),
            ),
            (
                AgentCall::Remove {
                    agent_id: "codex-1a2b3c4d".into(),
                },
                Method::DELETE,
                vec!["v1", "agents", "codex-1a2b3c4d"],
                None,
            ),
            (
                AgentCall::SignIn {
                    agent_id: "vega".into(),
                },
                Method::POST,
                vec!["v1", "agents", "vega", "sign-in"],
                None,
            ),
            (
                AgentCall::SignInStatus {
                    agent_id: "vega".into(),
                },
                Method::GET,
                vec!["v1", "agents", "vega", "sign-in"],
                None,
            ),
            (
                AgentCall::SignInCode {
                    agent_id: "vega".into(),
                    code: "codigo#estado".into(),
                },
                Method::POST,
                vec!["v1", "agents", "vega", "sign-in", "code"],
                Some(json!({"code": "codigo#estado"})),
            ),
            (
                AgentCall::SignInCancel {
                    agent_id: "vega".into(),
                },
                Method::DELETE,
                vec!["v1", "agents", "vega", "sign-in"],
                None,
            ),
            (
                AgentCall::SignOut {
                    agent_id: "vega".into(),
                },
                Method::POST,
                vec!["v1", "agents", "vega", "sign-out"],
                None,
            ),
        ];
        for (call, method, segments, body) in cases {
            let route = route(&call);
            assert_eq!(route.method, method, "{call:?}");
            assert_eq!(route.segments, segments, "{call:?}");
            assert_eq!(route.body, body, "{call:?}");
        }
    }

    #[test]
    fn workspace_is_an_optional_hub_path_and_sent_unchanged() {
        let mut value = json!({
            "agent_id": "vega",
            "kind": "hermes",
            "personality": {"text": "", "editable": true, "max_bytes": 65536},
            "access": {
                "groups": {"screen": true, "control": false, "calendar": true,
                           "meetings": true, "files": false, "notes": true},
                "editable": false
            },
            "skills": {"editable": true, "max_skills": 64, "max_skill_bytes": 32768, "items": []}
        });
        let old: AgentConfig = serde_json::from_value(value.clone()).expect("older hub");
        assert_eq!(old.working_folder, None);
        value["working_folder"] = json!("/home/example/project");
        let new: AgentConfig = serde_json::from_value(value).expect("workspace");
        assert_eq!(new.working_folder.as_deref(), Some("/home/example/project"));
        let call = AgentCall::WorkingFolder {
            agent_id: "vega".into(),
            path: "/home/example/project".into(),
        };
        let route = route(&call);
        assert_eq!(route.method, Method::PUT);
        assert_eq!(route.segments, ["v1", "agents", "vega", "working-folder"]);
        assert_eq!(route.body, Some(json!({"path": "/home/example/project"})));
    }

    #[test]
    fn transcription_preferences_use_hub_routes_and_keys_are_redacted() {
        let read: AgentCall = serde_json::from_value(json!({"call": "transcription_settings"}))
            .expect("valid transcription fixture");
        assert_eq!(route(&read).segments, ["v1", "settings", "transcription"]);
        let save: AgentCall = serde_json::from_value(json!({
            "call": "transcription_save", "model": "mai", "api_key": "invented-secret"
        }))
        .expect("valid transcription fixture");
        assert_eq!(
            route(&save).body.expect("valid transcription fixture")["api_key"],
            "invented-secret"
        );
        assert!(!format!("{save:?}").contains("invented-secret"));
    }
}
