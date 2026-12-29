//! What the Mac reads from the hub's answer to each accepted call about
//! assistants. A synthetic hub on loopback takes each request; its route,
//! method and body are proved in `agent_routes`.
use anyhow::{Context, Result};
use orbit_core::agent_config::AgentCall;
use orbit_hub_client::{hub_agents::AgentHub, validate_hub_url};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};

/// The outcome of one call the hub accepts with `reply`.
async fn accepted(call: Value, reply: &str) -> Result<Value> {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let hub = AgentHub {
        base: validate_hub_url(&format!("http://{}/", listener.local_addr()?), true)?,
        token: "synthetic-not-a-credential".into(),
        op: uuid::Uuid::new_v4().into(),
    };
    let wire = format!(
        "HTTP/1.1 200 OK\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{reply}",
        reply.len()
    );
    let server = tokio::spawn(async move {
        let mut socket = BufReader::new(listener.accept().await?.0);
        let mut length = 0;
        loop {
            let mut line = String::new();
            let read = socket.read_line(&mut line).await?;
            anyhow::ensure!(read > 0, "the request ended before its headers");
            if line == "\r\n" {
                break;
            }
            if let Some(value) = line.to_ascii_lowercase().strip_prefix("content-length:") {
                length = value.trim().parse()?;
            }
        }
        socket.read_exact(&mut vec![0; length]).await?;
        socket.write_all(wire.as_bytes()).await?;
        anyhow::Ok(())
    });
    let call: AgentCall = serde_json::from_value(call)?;
    let outcome = hub.call(&call).await;
    server.await??;
    Ok(serde_json::to_value(outcome)?)
}

#[tokio::test]
async fn each_accepted_call_reads_its_own_answer() -> Result<()> {
    let groups = json!({"screen": true, "control": false, "calendar": true,
                        "meetings": true, "files": true, "notes": true});
    let config = json!({
        "agent_id": "vega", "kind": "openai",
        "personality": {"text": "Sé breve.", "editable": true, "max_bytes": 65536},
        "access": {"groups": groups, "editable": true},
        "skills": {"editable": true, "max_skills": 2, "max_skill_bytes": 32768, "items": []},
    });
    let cases = [
        (
            "conversation_preferences",
            json!({"preferences": {"language": "es", "tone": "", "about_you": ""},
                   "max_tone_bytes": 512, "max_about_you_bytes": 2048})
            .to_string(),
            vec![
                json!({"call": "conversation_preferences"}),
                json!({"call": "save_conversation_preferences",
                       "preferences": {"language": "es", "tone": "", "about_you": ""}}),
            ],
        ),
        (
            "conversation_instructions",
            json!({"text": "Sé breve.", "max_bytes": 4096}).to_string(),
            vec![
                json!({"call": "conversation_instructions", "session_id": "s-1"}),
                json!({"call": "save_conversation_instructions", "session_id": "s-1",
                       "text": "Sé breve."}),
            ],
        ),
        (
            "ai_settings",
            json!({"providers": [], "functions": []}).to_string(),
            vec![
                json!({"call": "ai_settings"}),
                json!({"call": "ai_provider_save", "provider_id": "cedar", "provider": {
                       "name": "Cedro", "kind": "local", "base_url": "http://127.0.0.1:8080/v1"}}),
                json!({"call": "ai_function_save", "function": "assistants",
                       "choice": {"provider_id": "cedar", "model": "cedar"}}),
                json!({"call": "ai_voice_save", "voice_id": "cedar",
                       "voice": {"provider_id": "cedar", "model": "tts", "voice": "cedar"}}),
                json!({"call": "ai_default_voice", "voice_id": null}),
            ],
        ),
        (
            "agent_models",
            json!({"default_model": null, "choice": null, "options": []}).to_string(),
            vec![
                json!({"call": "models", "agent_id": "vega"}),
                json!({"call": "model_save", "agent_id": "vega", "choice": null}),
            ],
        ),
        (
            "config",
            config.to_string(),
            vec![json!({"call": "config", "agent_id": "vega"})],
        ),
        (
            "skill",
            json!({"name": "resumen-diario", "description": "Resume el día.",
                   "enabled": true, "content": "---\n"})
            .to_string(),
            vec![json!({"call": "skill", "agent_id": "vega", "name": "resumen-diario"})],
        ),
        (
            "added",
            json!({"agent_id": "codex-1a2b3c4d", "agents": []}).to_string(),
            vec![
                json!({"call": "add", "service": "codex", "name": "Nova", "description": "",
                       "color": "c3", "access": groups}),
            ],
        ),
        (
            "sign_in",
            json!({"agent_id": "vega", "state": "waiting"}).to_string(),
            vec![
                json!({"call": "sign_in", "agent_id": "vega"}),
                json!({"call": "sign_in_status", "agent_id": "vega"}),
                json!({"call": "sign_in_code", "agent_id": "vega", "code": "codigo#estado"}),
                json!({"call": "sign_in_cancel", "agent_id": "vega"}),
            ],
        ),
        (
            // An order whose answer the Mac does not read, whatever it says.
            "done",
            "not JSON".into(),
            vec![
                json!({"call": "voice", "agent_id": "vega", "voice_id": null}),
                json!({"call": "working_folder", "agent_id": "vega", "path": "/home/example"}),
                json!({"call": "personality", "agent_id": "vega", "text": "Sé breve."}),
                json!({"call": "access", "agent_id": "vega", "groups": groups}),
                json!({"call": "skill_save", "agent_id": "vega", "name": "resumen-diario",
                       "content": "---\n"}),
                json!({"call": "skill_enabled", "agent_id": "vega", "name": "resumen-diario",
                       "enabled": false}),
                json!({"call": "skill_delete", "agent_id": "vega", "name": "resumen-diario"}),
                json!({"call": "profile", "agent_id": "vega", "name": "Nova", "description": "",
                       "color": "c2", "primary": true}),
                json!({"call": "remove", "agent_id": "vega"}),
                json!({"call": "sign_out", "agent_id": "vega"}),
            ],
        ),
    ];
    for (outcome, reply, calls) in cases {
        for call in calls {
            let name = call["call"].to_string();
            let read = accepted(call, &reply).await.context(name.clone())?;
            assert_eq!(read["outcome"], outcome, "{name}: {read}");
        }
    }
    Ok(())
}
