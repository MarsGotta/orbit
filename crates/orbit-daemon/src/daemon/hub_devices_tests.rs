//! What the assistant topic says of the hub's Macs: unknown until this
//! link's `devices` arrives, what it said after, and unknown again once the
//! link is lost; and the Mac each step of the turn used.
#![allow(clippy::expect_used)]
use super::*;
use crate::daemon::audio::tests::fixture;
use crate::hub::HubEvent;
use orbit_core::protocol::Command;
use orbit_core::topics::TopicId;

const THIS_MAC: &str = "test-device";
const MAC_A: &str = "10000000-0000-4000-8000-00000000000a";
const MAC_B: &str = "10000000-0000-4000-8000-00000000000b";
const OPEN: &str = "30000000-0000-4000-8000-000000000491";

fn assistant_value(runtime: &Runtime) -> Value {
    let data = serde_json::to_value(super::topic(runtime, TopicId::Assistant))
        .expect("the assistant topic encodes");
    assert_eq!(data["knowledge"]["state"], "present", "{data}");
    data["knowledge"]["value"].clone()
}

async fn ready(runtime: &mut Runtime) -> Result<()> {
    runtime.settings.device_id = Some(THIS_MAC.into());
    runtime.hub_event(HubEvent::Connected).await?;
    runtime
        .hub_event(HubEvent::Frame(
            json!({"event":"ready","data":{"device_id":THIS_MAC,"chat_observe":true}}),
        ))
        .await
}

async fn devices(runtime: &mut Runtime, data: Value) -> Result<()> {
    runtime
        .hub_event(HubEvent::Frame(
            json!({"v":1,"id":null,"event":"devices","data":data}),
        ))
        .await
}

fn two_macs() -> Value {
    json!({"devices": [
        {"id": THIS_MAC, "name": "Mac de prueba", "connected": true, "last_seen_ms": null},
        {"id": MAC_A, "name": "Mac de prueba A", "connected": true, "last_seen_ms": 1_798_000_000_000_u64},
        {"id": MAC_B, "name": "Mac de prueba B", "connected": false, "last_seen_ms": 1_797_000_000_000_u64},
    ]})
}

#[tokio::test]
async fn the_macs_are_unknown_until_this_links_devices_and_again_once_it_is_lost() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    ready(&mut runtime).await?;
    // An older hub sends no `devices`: every Mac is unknown, none
    // disconnected; this Mac is known by its id all the same.
    let before = assistant_value(&runtime);
    assert!(before.get("devices").is_none(), "{before}");
    assert_eq!(before["device_id"], THIS_MAC);

    devices(&mut runtime, two_macs()).await?;
    let known = assistant_value(&runtime)["devices"].clone();
    assert_eq!(
        known,
        json!({
            THIS_MAC: {"state": "connected"},
            MAC_A: {"state": "connected"},
            MAC_B: {"state": "disconnected", "last_seen_ms": 1_797_000_000_000_u64},
        })
    );

    // Without the hub nothing says which Mac is connected.
    runtime.hub_event(HubEvent::Disconnected).await?;
    let lost = assistant_value(&runtime);
    assert!(lost.get("devices").is_none(), "{lost}");

    // A new link knows nothing until its own `devices`.
    devices(&mut runtime, two_macs()).await?;
    ready(&mut runtime).await?;
    let reconnected = assistant_value(&runtime);
    assert!(reconnected.get("devices").is_none(), "{reconnected}");

    // One it cannot read leaves every Mac unknown, not as an earlier one said.
    devices(&mut runtime, two_macs()).await?;
    assert!(assistant_value(&runtime).get("devices").is_some());
    devices(
        &mut runtime,
        json!({"devices": [{"id": MAC_B, "connected": "no"}]}),
    )
    .await?;
    let unreadable = assistant_value(&runtime);
    assert!(unreadable.get("devices").is_none(), "{unreadable}");
    // The same when the link itself could not decode it.
    devices(&mut runtime, two_macs()).await?;
    runtime
        .hub_event(HubEvent::InvalidFrame {
            event: "hub frame".into(),
            reason: "devices.data.devices[0]: missing field `name`".into(),
        })
        .await?;
    let refused = assistant_value(&runtime);
    assert!(refused.get("devices").is_none(), "{refused}");
    Ok(())
}

#[tokio::test]
async fn the_devices_event_keeps_its_ceiling_and_reads_a_future_one() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    ready(&mut runtime).await?;
    let mut listed: Vec<Value> = (0..70)
        .map(|index| {
            json!({"id": format!("mac-{index:02}"), "name": format!("Mac de prueba {index}"),
                "connected": index % 2 == 0, "last_seen_ms": null,
                "kind": "mac", "battery": {"level": index}})
        })
        .collect();
    // A name past the hub's ceiling is not a reason to refuse the list,
    // and an id that names no Mac this Mac can match is left out.
    listed[0]["name"] = json!("𝔸".repeat(500));
    listed.insert(
        1,
        json!({"id": "no es un id", "name": "Mac de prueba X", "connected": false}),
    );
    devices(
        &mut runtime,
        json!({"devices": listed, "omitted": 6, "revision": 2}),
    )
    .await?;
    let known = assistant_value(&runtime)["devices"].clone();
    let known = known.as_object().expect("the Macs, by id");
    assert_eq!(known.len(), orbit_core::hub_devices::DEVICES_EVENT_LIMIT);
    assert_eq!(known["mac-00"], json!({"state": "connected"}));
    assert_eq!(known["mac-01"], json!({"state": "disconnected"}));
    assert!(known.contains_key("mac-63"));
    assert!(!known.contains_key("mac-64"), "past the ceiling is unknown");
    assert!(!known.contains_key("no es un id"));
    Ok(())
}

#[tokio::test]
async fn each_step_and_the_turn_name_the_mac_they_used() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (sender, _frames) = tokio::sync::mpsc::channel(256);
    runtime.link.outbound.install(sender);
    ready(&mut runtime).await?;
    runtime
        .command(Command::SessionOpen {
            id: OPEN.into(),
            agent_id: None,
        })
        .await?;
    runtime
        .command(Command::Chat {
            text: "Question".into(),
            attachments: Vec::new(),
            primary: false,
        })
        .await?;
    let turn = runtime
        .state
        .durable
        .assistant
        .active_request
        .clone()
        .context("no submitted turn")?;
    for (id, device) in [
        (
            "here",
            Some(json!({"id": THIS_MAC, "name": "Mac de prueba"})),
        ),
        (
            "there",
            Some(json!({"id": MAC_B, "name": "Mac de prueba B"})),
        ),
        ("thinking", None),
    ] {
        let mut data = json!({"session_id": OPEN, "item_id": id, "kind": "tool",
            "phase": "completed", "label": "Looking at the screen", "subject": "the screen"});
        if let Some(device) = device {
            data["device"] = device;
        }
        runtime
            .hub_event(HubEvent::Frame(
                json!({"event":"chat.item","id":turn,"data":data}),
            ))
            .await?;
    }
    let work = assistant_value(&runtime)["work"].clone();
    assert_eq!(work["items"][1]["device"]["name"], "Mac de prueba B");
    assert!(work["items"][2].get("device").is_none(), "{work}");
    assert_eq!(
        work["devices"],
        json!([
            {"id": THIS_MAC, "name": "Mac de prueba"},
            {"id": MAC_B, "name": "Mac de prueba B"},
        ])
    );
    Ok(())
}
