//! The queue's topic, on states built by hand.
#![allow(clippy::expect_used, clippy::unwrap_used)]
use super::*;
use orbit_core::attachments::{Attachment, AttachmentKind};
use orbit_core::notice::{Notice, NoticeCode, NoticeKey};
use orbit_core::{QueuedMessage, State};

fn queued(id: &str, session: Option<&str>, text: String) -> QueuedMessage {
    QueuedMessage {
        id: id.into(),
        text,
        attachments: Vec::new(),
        at_ms: 1,
        session_id: session.map(str::to_owned),
        agent_id: None,
        refused: None,
    }
}

fn open(session: &str) -> State {
    let mut state = State::default();
    crate::daemon::authority_fixture::set(&mut state, "session_id", serde_json::json!(session));
    state
}

fn project(state: &State) -> serde_json::Value {
    let source = TopicSource {
        state,
        runtime: None,
        now_ms: 0,
    };
    serde_json::to_value(Projector.project(&source)).unwrap()
}

#[test]
fn the_topic_shows_the_open_conversation_and_counts_every_one() {
    let mut state = open("conversacion-a");
    state.durable.assistant.queue = vec![
        queued("a-1", Some("conversacion-a"), "Para A".into()),
        queued("b-1", Some("conversacion-b"), "Para B".into()),
        queued("a-2", Some("conversacion-a"), "Otra para A".into()),
    ];
    let data = project(&state);
    let value = &data["knowledge"]["value"];
    let ids: Vec<_> = value["queued"]
        .as_array()
        .unwrap()
        .iter()
        .map(|message| message["id"].as_str().unwrap().to_owned())
        .collect();
    assert_eq!(ids, ["a-1", "a-2"]);
    assert_eq!(value["total"], 3);
    let elsewhere: Vec<_> = value["elsewhere"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|message| message["id"].as_str().unwrap().to_owned())
        .collect();
    assert_eq!(elsewhere, ["b-1"], "another conversation's is listed apart");
}

/// Four messages at their ceilings: 32 KiB of characters that escape to
/// two bytes, ten files named in 255 four-byte characters, a conversation
/// id of 121 bytes and a refusal with its code and numbers.
#[test]
fn the_queue_at_its_ceilings_fits_its_topic() {
    let session = "s".repeat(orbit_core::limits::MAX_SESSION_ID_BYTES);
    let mut state = open(&session);
    let attachment = |index: usize| Attachment {
        id: format!("{index:02}{}", "a".repeat(34)),
        name: "𝔸".repeat(255),
        kind: AttachmentKind::Image,
        mime: "application/vnd.openxmlformats-officedocument.wordprocessingml.document".into(),
        bytes: u64::MAX,
        pages: Some(u64::MAX),
    };
    let refused = Notice::new(NoticeCode::AssistantFailed)
        .with_token(NoticeKey::Code, &"x".repeat(64))
        .with_token(NoticeKey::Count, &u64::MAX.to_string())
        .with_token(NoticeKey::Max, &u64::MAX.to_string());
    state.durable.assistant.queue = (0..orbit_core::MAX_QUEUED_MESSAGES)
        .map(|index| QueuedMessage {
            attachments: (0..10).map(attachment).collect(),
            agent_id: Some("g".repeat(64)),
            refused: Some(refused.clone()),
            at_ms: u64::MAX,
            ..queued(
                &format!("{index:02}{}", "q".repeat(34)),
                Some(&session),
                "\"".repeat(orbit_core::MAX_TEXT_BYTES),
            )
        })
        .collect();
    let source = TopicSource {
        state: &state,
        runtime: None,
        now_ms: 0,
    };
    let data = Projector.project(&source);
    let bytes = serde_json::to_vec(&data).unwrap().len();
    eprintln!("the queue at its ceilings is {bytes} topic bytes");
    let data = serde_json::to_value(data).unwrap();
    assert_eq!(
        data["knowledge"]["state"], "present",
        "refused whole: {}",
        data["knowledge"]["refusal"]
    );
    assert_eq!(
        data["knowledge"]["value"]["queued"]
            .as_array()
            .map(Vec::len),
        Some(orbit_core::MAX_QUEUED_MESSAGES)
    );
}
