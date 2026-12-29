//! HTTP paths, request bodies and expected answers of the agent and AI
//! settings calls.
use crate::hub_agents::Answer;
use orbit_core::{
    agent_config::{AccessGroups, AgentCall},
    ai_config::{AgentModelChoice, AiProviderInput},
};
use reqwest::{Method, Url};
use serde_json::{Value, json};

/// Without `Debug`: the body may carry a provider's key or a sign-in code.
pub(super) struct HubRoute {
    pub(super) method: Method,
    segments: Vec<String>,
    pub(super) body: Option<Value>,
    /// What the Mac reads from an accepted call; `None` for an order that
    /// answers with nothing it reads: it is done, and the screen reads again.
    pub(super) answer: Option<Answer>,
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

/// One arm per call, and each arm is the whole route, answer included.
pub(super) fn route(call: &AgentCall) -> HubRoute {
    use AgentCall::*;

    match call {
        ConversationPreferences => preferences_route(Method::GET, None),
        SaveConversationPreferences { preferences } => {
            preferences_route(Method::PUT, Some(json!(preferences)))
        }
        ConversationInstructions { session_id } => {
            instructions_route(Method::GET, session_id, None)
        }
        SaveConversationInstructions {
            session_id,
            text,
            draft_agent_id,
        } => save_instructions(session_id, text, draft_agent_id),
        AiSettings => ai_route(Method::GET, &[], None),
        AiProviderSave {
            provider_id,
            provider,
        } => save_ai(&["providers", provider_id], provider_body(provider)),
        AiFunctionSave { function, choice } => save_ai(&["functions", function], json!(choice)),
        AiVoiceSave { voice_id, voice } => save_ai(&["voices", voice_id], json!(voice)),
        AiDefaultVoice { voice_id } => save_ai(&["default-voice"], json!({ "voice_id": voice_id })),
        Voice { agent_id, voice_id } => {
            change(agent_id, &["voice"], json!({ "voice_id": voice_id }))
        }
        Models { agent_id } => read(agent_id, &["model"], Answer::AgentModels),
        ModelSave { agent_id, choice } => save_model(agent_id, choice),
        Config { agent_id } => read(agent_id, &["config"], Answer::Config),
        WorkingFolder { agent_id, path } => {
            change(agent_id, &["working-folder"], json!({ "path": path }))
        }
        Personality { agent_id, text } => {
            change(agent_id, &["personality"], json!({ "text": text }))
        }
        Access { agent_id, groups } => change(agent_id, &["access"], json!({ "groups": groups })),
        Skill { agent_id, name } => read(agent_id, &["skills", name], Answer::Skill),
        SkillSave {
            agent_id,
            name,
            content,
        } => change(agent_id, &["skills", name], json!({ "content": content })),
        SkillEnabled {
            agent_id,
            name,
            enabled,
        } => change(
            agent_id,
            &["skills", name, "enabled"],
            json!({ "enabled": enabled }),
        ),
        SkillDelete { agent_id, name } => order(Method::DELETE, agent_id, &["skills", name]),
        Profile {
            agent_id,
            name,
            description,
            color,
            primary,
        } => change(
            agent_id,
            &["profile"],
            json!({ "name": name, "description": description, "color": color, "primary": primary }),
        ),
        Add {
            service,
            name,
            description,
            color,
            access,
        } => add(service, name, description, color, access),
        Remove { agent_id } => order(Method::DELETE, agent_id, &[]),
        SignIn { agent_id } => sign_in(Method::POST, agent_id),
        SignInStatus { agent_id } => sign_in(Method::GET, agent_id),
        SignInCode { agent_id, code } => sign_in_code(agent_id, code),
        SignInCancel { agent_id } => sign_in(Method::DELETE, agent_id),
        SignOut { agent_id } => order(Method::POST, agent_id, &["sign-out"]),
    }
}

// Conversations.

fn preferences_route(method: Method, body: Option<Value>) -> HubRoute {
    let path = ["v1", "settings", "conversation-preferences"];
    build(method, &path, body, Some(Answer::ConversationPreferences))
}

fn instructions_route(method: Method, session: &str, body: Option<Value>) -> HubRoute {
    let path = ["v1", "sessions", session, "instructions"];
    build(method, &path, body, Some(Answer::ConversationInstructions))
}

fn save_instructions(session: &str, text: &str, draft_agent_id: &Option<String>) -> HubRoute {
    let mut body = json!({ "text": text });
    if let Some(agent_id) = draft_agent_id {
        body["draft_agent_id"] = json!(agent_id);
    }
    instructions_route(Method::PUT, session, Some(body))
}

// AI settings: each change answers with the whole settings.

fn ai_route(method: Method, tail: &[&str], body: Option<Value>) -> HubRoute {
    build(
        method,
        &[&["v1", "settings", "ai"], tail].concat(),
        body,
        Some(Answer::AiSettings),
    )
}

fn save_ai(tail: &[&str], body: Value) -> HubRoute {
    ai_route(Method::PUT, tail, Some(body))
}

/// The key and the models left alone go as null.
fn provider_body(provider: &AiProviderInput) -> Value {
    json!({
        "name": provider.name, "kind": provider.kind, "base_url": provider.base_url,
        "api_key": provider.api_key, "models": provider.models
    })
}

// One assistant.

fn agent(
    method: Method,
    id: &str,
    tail: &[&str],
    body: Option<Value>,
    answer: Option<Answer>,
) -> HubRoute {
    build(
        method,
        &[&["v1", "agents", id], tail].concat(),
        body,
        answer,
    )
}

fn read(id: &str, tail: &[&str], answer: Answer) -> HubRoute {
    agent(Method::GET, id, tail, None, Some(answer))
}

/// Saves something of the assistant; the Mac reads nothing back.
fn change(id: &str, tail: &[&str], body: Value) -> HubRoute {
    agent(Method::PUT, id, tail, Some(body), None)
}

/// An order without a body; the Mac reads nothing back.
fn order(method: Method, id: &str, tail: &[&str]) -> HubRoute {
    agent(method, id, tail, None, None)
}

fn save_model(id: &str, choice: &Option<AgentModelChoice>) -> HubRoute {
    let body = json!({ "choice": choice });
    agent(
        Method::PUT,
        id,
        &["model"],
        Some(body),
        Some(Answer::AgentModels),
    )
}

fn add(
    service: &str,
    name: &str,
    description: &str,
    color: &str,
    access: &AccessGroups,
) -> HubRoute {
    let body = json!({
        "service": service, "name": name, "description": description,
        "color": color, "access": access
    });
    build(
        Method::POST,
        &["v1", "agents"],
        Some(body),
        Some(Answer::Added),
    )
}

// Its account at the vendor.

fn sign_in(method: Method, id: &str) -> HubRoute {
    agent(method, id, &["sign-in"], None, Some(Answer::SignIn))
}

fn sign_in_code(id: &str, code: &str) -> HubRoute {
    let body = json!({ "code": code });
    agent(
        Method::POST,
        id,
        &["sign-in", "code"],
        Some(body),
        Some(Answer::SignIn),
    )
}

fn build(method: Method, path: &[&str], body: Option<Value>, answer: Option<Answer>) -> HubRoute {
    HubRoute {
        method,
        segments: path.iter().map(|&segment| segment.to_owned()).collect(),
        body,
        answer,
    }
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
    fn each_conversation_and_ai_call_names_its_route_method_and_body() {
        let preferences = json!({"language": "es", "tone": "Directo", "about_you": "Riego"});
        let provider = json!({"name": "Cedro", "kind": "local", "base_url": "https://ai.example/v1",
                              "api_key": "invented-key", "models": [{"id": "cedar", "capabilities": ["text"]}]});
        let choice = json!({"provider_id": "cedar", "model": "cedar"});
        let instructions = ["v1", "sessions", "s-1", "instructions"].as_slice();
        for (call, method, segments, body) in [
            (
                json!({"call": "conversation_preferences"}),
                Method::GET,
                ["v1", "settings", "conversation-preferences"].as_slice(),
                None,
            ),
            (
                json!({"call": "save_conversation_preferences", "preferences": preferences}),
                Method::PUT,
                &["v1", "settings", "conversation-preferences"],
                Some(preferences.clone()),
            ),
            (
                json!({"call": "conversation_instructions", "session_id": "s-1"}),
                Method::GET,
                instructions,
                None,
            ),
            (
                json!({"call": "save_conversation_instructions", "session_id": "s-1", "text": "Breve"}),
                Method::PUT,
                instructions,
                Some(json!({"text": "Breve"})),
            ),
            (
                json!({"call": "save_conversation_instructions", "session_id": "s-1", "text": "Breve",
                       "draft_agent_id": "vega"}),
                Method::PUT,
                instructions,
                Some(json!({"text": "Breve", "draft_agent_id": "vega"})),
            ),
            (
                json!({"call": "ai_settings"}),
                Method::GET,
                &["v1", "settings", "ai"],
                None,
            ),
            (
                json!({"call": "ai_provider_save", "provider_id": "cedar", "provider": provider}),
                Method::PUT,
                &["v1", "settings", "ai", "providers", "cedar"],
                Some(provider.clone()),
            ),
            (
                // What the person left alone is said as null, never left out.
                json!({"call": "ai_provider_save", "provider_id": "cedar",
                       "provider": {"name": "Cedro", "kind": "local", "base_url": ""}}),
                Method::PUT,
                &["v1", "settings", "ai", "providers", "cedar"],
                Some(
                    json!({"name": "Cedro", "kind": "local", "base_url": "", "api_key": null,
                            "models": null}),
                ),
            ),
            (
                json!({"call": "ai_function_save", "function": "assistants", "choice": choice}),
                Method::PUT,
                &["v1", "settings", "ai", "functions", "assistants"],
                Some(choice.clone()),
            ),
        ] {
            let call: AgentCall = serde_json::from_value(call).expect("call fixture");
            assert!(!format!("{call:?}").contains("invented-key"));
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
}
