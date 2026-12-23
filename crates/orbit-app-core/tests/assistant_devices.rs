//! The chat the app paints knows this Mac and what the hub's last `devices`
//! said of the others; without it, every Mac is unknown.
#![allow(clippy::expect_used)]

use orbit_app_core::{
    AppSnapshot, DaemonConnection,
    features::{FeatureInput, assistant},
    topics::TopicCache,
};
use orbit_core::topics::{Knowledge, TopicData, TopicFrame, assistant::Value};
use serde_json::json;

fn chat(extra: serde_json::Value) -> serde_json::Value {
    let mut value = json!({
        "session_id": "session-devices",
        "voice_active": false,
        "turn_in_flight": false,
        "voice": {"state": "present"},
    });
    for (key, field) in extra.as_object().expect("fields").clone() {
        value[key] = field;
    }
    let value: Value = serde_json::from_value(value).expect("an assistant topic value");
    let mut topics = TopicCache::default();
    topics.observe_at(
        TopicFrame {
            epoch: "devices".into(),
            revision: 1,
            data: TopicData::Assistant(Knowledge::Present {
                value,
                as_of_ms: None,
            }),
        },
        Some(1),
    );
    let snapshot = AppSnapshot::empty(1, DaemonConnection::Ready);
    serde_json::to_value(assistant::project(&FeatureInput::new(&snapshot, &topics)))
        .expect("the chat encodes")
}

#[test]
fn the_chat_knows_this_mac_and_the_links_the_hub_said() {
    let links = json!({
        "mac-a": {"state": "connected"},
        "mac-b": {"state": "disconnected", "last_seen_ms": 1_797_000_000_000_u64},
        "mac-c": {"state": "disconnected"},
    });
    let chat = chat(json!({"device_id": "this-mac", "devices": links}));
    assert_eq!(chat["device_id"], "this-mac");
    assert_eq!(chat["devices"], links);
}

#[test]
fn without_devices_every_mac_is_unknown() {
    let chat = chat(json!({"device_id": "this-mac"}));
    assert!(chat.get("devices").is_none(), "{chat}");
}
