//! What the person writes while the agent answers, end to end against a
//! synthetic hub (the frames the daemon writes on its link): queued, sent
//! after the turn one at a time, sent now with an interrupt before it, and
//! held after the hub refuses it. Conversations and texts are invented.
use super::*;
use crate::daemon::audio::tests::fixture;
use crate::hub::HubEvent;
use orbit_core::QueuedAction;
use orbit_core::protocol::Command;
use tokio::sync::mpsc::Receiver;

const SESSION: &str = "30000000-0000-4000-8000-000000000031";

async fn online(runtime: &mut Runtime) -> Result<Receiver<Value>> {
    let (sender, frames) = tokio::sync::mpsc::channel(16);
    runtime.link.outbound.install(sender);
    runtime.settings.device_id = Some("test-device".into());
    runtime
        .hub_event(HubEvent::Frame(
            json!({"event":"ready","data":{"device_id":"test-device"}}),
        ))
        .await?;
    Ok(frames)
}

async fn write(runtime: &mut Runtime, text: &str) -> Result<()> {
    runtime
        .command(Command::Chat {
            text: text.into(),
            attachments: Vec::new(),
            primary: false,
        })
        .await
}

/// Every frame the daemon has written since the last call.
fn written(frames: &mut Receiver<Value>) -> Vec<Value> {
    std::iter::from_fn(|| frames.try_recv().ok()).collect()
}

fn chat_sends(frames: &[Value]) -> Vec<(String, String)> {
    frames
        .iter()
        .filter(|frame| frame["method"] == "chat.send")
        .map(|frame| {
            (
                frame["id"].as_str().unwrap_or_default().to_owned(),
                frame["params"]["text"]
                    .as_str()
                    .unwrap_or_default()
                    .to_owned(),
            )
        })
        .collect()
}

async fn kept(runtime: &mut Runtime, turn: &str) -> Result<()> {
    runtime
        .hub_event(HubEvent::Frame(json!({
            "event":"chat.session","id":turn,"data":{"session_id":SESSION}
        })))
        .await
}

async fn completed(runtime: &mut Runtime, turn: &str) -> Result<()> {
    runtime
        .hub_event(HubEvent::Frame(json!({
            "event":"chat.completed","id":turn,
            "data":{"session_id":SESSION,"text":"Respuesta sintética"}
        })))
        .await
}

/// The first turn, sent and kept by the hub, with two messages written
/// while it runs.
async fn answering_with_two_queued(runtime: &mut Runtime) -> Result<(Receiver<Value>, String)> {
    let mut frames = online(runtime).await?;
    write(runtime, "Primera pregunta").await?;
    let first = chat_sends(&written(&mut frames));
    assert_eq!(first.len(), 1, "the first message goes at once");
    let turn = first[0].0.clone();
    kept(runtime, &turn).await?;
    write(runtime, "Segunda pregunta").await?;
    write(runtime, "Tercera pregunta").await?;
    assert!(
        written(&mut frames).is_empty(),
        "nothing leaves while the turn runs"
    );
    assert_eq!(runtime.state.durable.assistant.queue.len(), 2);
    Ok((frames, turn))
}

#[tokio::test]
async fn two_messages_written_during_a_turn_leave_after_it_one_at_a_time() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (mut frames, first) = answering_with_two_queued(&mut runtime).await?;

    completed(&mut runtime, &first).await?;
    let sends = chat_sends(&written(&mut frames));
    assert_eq!(sends.len(), 1, "one per turn: {sends:?}");
    assert_eq!(sends[0].1, "Segunda pregunta");
    let second = sends[0].0.clone();
    assert_eq!(
        runtime.state.durable.assistant.active_request.as_deref(),
        Some(second.as_str())
    );

    kept(&mut runtime, &second).await?;
    assert!(
        written(&mut frames).is_empty(),
        "the third waits for the second"
    );
    completed(&mut runtime, &second).await?;
    let sends = chat_sends(&written(&mut frames));
    assert_eq!(sends.len(), 1, "{sends:?}");
    assert_eq!(sends[0].1, "Tercera pregunta");
    assert!(runtime.state.durable.assistant.queue.is_empty());
    Ok(())
}

#[tokio::test]
async fn send_now_interrupts_the_turn_then_sends_that_message() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (mut frames, first) = answering_with_two_queued(&mut runtime).await?;
    let third = runtime.state.durable.assistant.queue[1].id.clone();

    runtime
        .command(Command::ChatQueued {
            id: third.clone(),
            action: QueuedAction::SendNow,
        })
        .await?;
    let frames = written(&mut frames);
    let methods: Vec<_> = frames
        .iter()
        .map(|frame| frame["method"].as_str().unwrap_or_default())
        .collect();
    assert_eq!(methods, ["chat.interrupt", "chat.send"]);
    assert_eq!(frames[0]["params"]["turn_id"], first.as_str());
    assert_eq!(frames[1]["id"], third.as_str(), "with its own id");
    assert_eq!(frames[1]["params"]["text"], "Tercera pregunta");
    let waiting: Vec<_> = runtime
        .state
        .durable
        .assistant
        .queue
        .iter()
        .map(|message| message.text.as_str())
        .collect();
    assert_eq!(waiting, ["Segunda pregunta"], "the other still waits");
    Ok(())
}

#[tokio::test]
async fn a_message_the_hub_refuses_waits_first_and_is_never_resent_by_itself() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (mut frames, first) = answering_with_two_queued(&mut runtime).await?;
    completed(&mut runtime, &first).await?;
    let second = chat_sends(&written(&mut frames))[0].0.clone();

    runtime
        .hub_event(HubEvent::Frame(json!({
            "event":"error","id":second,
            "data":{"session_id":SESSION,"code":"session_busy","message":"Wait or interrupt the current turn"}
        })))
        .await?;
    let queue = &runtime.state.durable.assistant.queue;
    assert_eq!(queue.len(), 2);
    assert_eq!(queue[0].id, second, "back first");
    let cause = serde_json::to_value(&queue[0].refused)?;
    assert_eq!(cause["data"]["code"], "session_busy");
    assert!(
        chat_sends(&written(&mut frames)).is_empty(),
        "the queue holds"
    );

    runtime
        .command(Command::ChatQueued {
            id: second.clone(),
            action: QueuedAction::SendNow,
        })
        .await?;
    let sends = chat_sends(&written(&mut frames));
    assert_eq!(sends, [(second, "Segunda pregunta".to_owned())]);
    Ok(())
}
