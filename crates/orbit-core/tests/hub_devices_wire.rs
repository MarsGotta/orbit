//! Which Mac a step of the agent used, as the hub sends it (hub-v1
//! `chat.item.device`, a work summary's `devices` and the `devices` event),
//! decoded within the Mac's ceilings; a hub that sends none decodes as before.
#![allow(clippy::expect_used)]
use orbit_core::agent_work::{AgentWork, WorkItem, WorkSummary};
use orbit_core::wire::hub::{HubEvent, HubEventKind, ItemData};
use serde_json::{Value, json};

const MAC_A: &str = "10000000-0000-4000-8000-00000000000a";
const MAC_B: &str = "10000000-0000-4000-8000-00000000000b";

fn item(device: Option<Value>) -> ItemData {
    let mut data = json!({
        "session_id": "s", "item_id": "t", "kind": "tool", "phase": "completed",
        "label": "Looking at the screen", "subject": "the screen",
    });
    if let Some(device) = device {
        data["device"] = device;
    }
    let frame = json!({"v": 1, "id": "turn", "event": "chat.item", "data": data});
    match HubEvent::decode(frame).expect("the step decodes").kind {
        HubEventKind::ChatItem(data) => data,
        other => panic!("expected chat.item, got {other:?}"),
    }
}

/// The step as the assistant topic carries it, as JSON.
fn step(device: Option<Value>) -> Value {
    let item = WorkItem::from_wire(&item(device)).expect("a known step");
    serde_json::to_value(item).expect("the step encodes")
}

#[test]
fn a_step_names_its_mac_and_a_step_from_an_older_hub_names_none() {
    let named = step(Some(json!({"id": MAC_B, "name": "Mac de prueba B"})));
    assert_eq!(
        named["device"],
        json!({"id": MAC_B, "name": "Mac de prueba B"})
    );
    let old = step(None);
    assert!(old.get("device").is_none(), "{old}");
}

#[test]
fn a_steps_mac_keeps_its_ceilings_and_an_unreadable_one_leaves_the_step_whole() {
    let long = format!("Mac\u{7}{}", "𝔸".repeat(200));
    let cut = step(Some(json!({"id": MAC_B, "name": long})));
    let name = cut["device"]["name"].as_str().expect("a name");
    assert_eq!(name.chars().count(), 80, "{name}");
    assert!(name.starts_with("Mac𝔸"), "control characters are left out");
    // An id that names no Mac this Mac can match, a name that is not text,
    // or a device that is not an object: the step stays, without its Mac.
    for device in [
        json!({"id": "x".repeat(65), "name": "Mac de prueba B"}),
        json!({"id": "10000000 0000", "name": "Mac de prueba B"}),
        json!({"id": "", "name": "Mac de prueba B"}),
        json!({"id": MAC_B, "name": 7}),
        json!("Mac de prueba B"),
    ] {
        let kept = step(Some(device.clone()));
        assert_eq!(kept["label"], "Looking at the screen", "{device}");
        assert!(kept.get("device").is_none(), "{device}: {kept}");
    }
}

#[test]
fn the_live_turn_names_each_mac_once_in_order() {
    let mut work = AgentWork::new("turn", 0);
    for (id, mac) in [("a", MAC_A), ("b", MAC_B), ("c", MAC_A), ("d", MAC_B)] {
        let mut data = item(Some(json!({"id": mac, "name": format!("Mac {mac}")})));
        data.item_id = id.into();
        work.record(WorkItem::from_wire(&data).expect("a known step"));
    }
    let work = serde_json::to_value(work).expect("the work encodes");
    assert_eq!(
        work["devices"],
        json!([
            {"id": MAC_A, "name": format!("Mac {MAC_A}")},
            {"id": MAC_B, "name": format!("Mac {MAC_B}")},
        ])
    );
    let alone = serde_json::to_value(AgentWork::new("turn", 0)).expect("the work encodes");
    assert!(alone.get("devices").is_none(), "{alone}");
}

#[test]
fn a_summary_names_its_macs_within_its_ceiling_and_an_older_one_names_none() {
    let mut devices: Vec<Value> = (0..10)
        .map(
            |index| json!({"id": format!("mac-{index}"), "name": format!("Mac de prueba {index}")}),
        )
        .collect();
    devices.insert(1, json!({"id": "not an id", "name": "Mac de prueba X"}));
    devices[0]["name"] = json!("ñ".repeat(100));
    let summary: WorkSummary = serde_json::from_value(json!({
        "started_at_ms": 0, "ended_at_ms": 1, "tools": 2, "subjects": ["the screen"],
        "devices": devices,
    }))
    .expect("the summary decodes");
    let summary = serde_json::to_value(summary).expect("the summary encodes");
    let kept = summary["devices"].as_array().expect("its Macs");
    assert_eq!(kept.len(), 8, "{summary}");
    assert_eq!(kept[0]["name"], "ñ".repeat(80));
    assert_eq!(kept[1]["id"], "mac-1", "an unreadable Mac is left out");
    let old: WorkSummary = serde_json::from_value(json!({
        "started_at_ms": 0, "ended_at_ms": 1, "tools": 0, "subjects": [],
    }))
    .expect("an older summary decodes");
    let old = serde_json::to_value(old).expect("the summary encodes");
    assert!(old.get("devices").is_none(), "{old}");
    // A summary whose Macs this Mac cannot read keeps the rest of it.
    let odd: WorkSummary = serde_json::from_value(json!({
        "started_at_ms": 0, "ended_at_ms": 1, "tools": 1, "subjects": ["the screen"],
        "devices": "Mac de prueba A",
    }))
    .expect("the summary decodes without its Macs");
    assert_eq!(odd.tools, 1);
}

#[test]
fn the_devices_event_decodes_with_omitted_a_long_name_and_future_fields() {
    let frame = json!({
        "v": 1, "id": null, "event": "devices",
        "data": {
            "devices": [
                {"id": MAC_A, "name": "Mac de prueba A", "connected": true, "last_seen_ms": null},
                {"id": MAC_B, "name": "𝔸".repeat(500), "connected": false,
                    "last_seen_ms": 1_798_000_000_000_u64, "kind": "mac", "battery": {"level": 3}},
            ],
            "omitted": 3,
            "revision": 9,
        }
    });
    let decoded = HubEvent::decode(frame).expect("the devices event decodes");
    assert!(
        !matches!(decoded.kind, HubEventKind::Unrecognized { .. }),
        "{decoded:?}"
    );
    let encoded = serde_json::to_value(decoded).expect("the event encodes");
    assert_eq!(encoded["event"], "devices");
    assert_eq!(encoded["data"]["omitted"], 3);
    assert_eq!(encoded["data"]["devices"][1]["connected"], false);
    assert_eq!(
        encoded["data"]["devices"][1]["last_seen_ms"],
        1_798_000_000_000_u64
    );
    // One that breaks the contract is refused by name, as any event.
    let broken = json!({"v": 1, "event": "devices", "data": {"devices": [{"id": MAC_A}]}});
    let reason = HubEvent::decode(broken).expect_err("a Mac without its link is refused");
    assert!(reason.starts_with("devices.data"), "{reason}");
}
