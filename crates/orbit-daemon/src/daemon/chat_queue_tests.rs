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

/// The texts waiting in the snapshot on disk: what a process killed now
/// would find when it starts again.
fn waiting_on_disk(runtime: &Runtime) -> Result<Vec<String>> {
    let stored = runtime.fixture_store.load_snapshot::<State>()?;
    Ok(stored.map(|state| waiting(&state)).unwrap_or_default())
}

fn waiting(state: &State) -> Vec<String> {
    let queue = &state.durable.assistant.queue;
    queue.iter().map(|message| message.text.clone()).collect()
}

/// Everything an Orbit started from what is on disk now sends to the hub,
/// each turn answered as it comes, until nothing more leaves.
async fn sent_after_a_restart(killed: &Runtime) -> Result<Vec<String>> {
    let stored = killed
        .fixture_store
        .load_snapshot::<State>()?
        .context("nothing was saved")?;
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    *runtime.state = stored.recovered();
    let mut frames = online(&mut runtime).await?;
    let mut texts = Vec::new();
    loop {
        let sends = chat_sends(&written(&mut frames));
        let Some((turn, text)) = sends.first().cloned() else {
            return Ok(texts);
        };
        assert_eq!(sends.len(), 1, "one per turn: {sends:?}");
        texts.push(text);
        kept(&mut runtime, &turn).await?;
        completed(&mut runtime, &turn).await?;
    }
}

/// Every write of the snapshot fails until the trigger is dropped.
fn refuse_snapshots(runtime: &Runtime) -> Result<rusqlite::Connection> {
    let database = rusqlite::Connection::open(runtime.paths.store.join("orbit.sqlite3"))?;
    database.execute_batch(
        "CREATE TRIGGER refuse_snapshots BEFORE UPDATE ON settings
         WHEN NEW.key='snapshot' BEGIN
           SELECT RAISE(ABORT, 'synthetic full disk');
         END;",
    )?;
    Ok(database)
}

/// Any event of the hub's link: after each one the daemon asks whether the
/// next queued message may leave.
fn any_hub_event() -> HubEvent {
    HubEvent::Problem("synthetic".into())
}

/// What waits on disk once the writer has nothing left to write. It writes
/// a snapshot it owes before the second operation admitted after it, not
/// always before the first (`Lanes::next_step`).
async fn waiting_once_all_is_written(runtime: &Runtime) -> Result<Vec<String>> {
    runtime.store_actor.run(|_| Ok(())).await?;
    runtime.store_actor.run(|_| Ok(())).await?;
    waiting_on_disk(runtime)
}

#[tokio::test]
async fn a_message_written_during_a_turn_is_on_disk_when_its_order_ends() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    answering_with_two_queued(&mut runtime).await?;
    assert_eq!(
        waiting_on_disk(&runtime)?,
        ["Segunda pregunta", "Tercera pregunta"]
    );
    Ok(())
}

/// The turn has ended and the store's writer is held: the next message has
/// been decided and its frame must still wait for the disk to let it go.
#[tokio::test]
async fn a_queued_message_leaves_for_the_hub_only_once_the_disk_has_let_it_go() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (mut frames, first) = answering_with_two_queued(&mut runtime).await?;
    runtime
        .apply(Event::Completed {
            request_id: first,
            text: None,
        })
        .await?;
    let (release, held) = std::sync::mpsc::channel::<()>();
    let writer = runtime.store_actor.begin_run(move |_| {
        let _ = held.recv();
        Ok(())
    })?;

    let next = Event::Queue(orbit_core::QueueEvent::SendNext);
    let mut order = Box::pin(runtime.apply(next));
    assert!(
        futures_util::poll!(&mut order).is_pending(),
        "the order ended without the disk"
    );
    assert!(
        chat_sends(&written(&mut frames)).is_empty(),
        "sent while the disk still had it"
    );
    release.send(())?;
    order.await?;
    writer.wait().await?;
    let sends = chat_sends(&written(&mut frames));
    assert_eq!(sends.len(), 1, "{sends:?}");
    assert_eq!(sends[0].1, "Segunda pregunta");
    assert_eq!(waiting_on_disk(&runtime)?, ["Tercera pregunta"]);
    Ok(())
}

#[tokio::test]
async fn a_removed_message_is_no_longer_on_disk() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (_frames, first) = answering_with_two_queued(&mut runtime).await?;
    completed(&mut runtime, &first).await?;
    let third = runtime.state.durable.assistant.queue[0].id.clone();
    runtime
        .command(Command::ChatQueued {
            id: third,
            action: QueuedAction::Remove,
        })
        .await?;
    assert_eq!(waiting_on_disk(&runtime)?, Vec::<String>::new());
    assert_eq!(
        sent_after_a_restart(&runtime).await?,
        Vec::<String>::new(),
        "neither the one already sent nor the one removed comes back"
    );
    Ok(())
}

#[tokio::test]
async fn a_restart_sends_what_was_still_waiting_once_and_in_order() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (_frames, first) = answering_with_two_queued(&mut runtime).await?;
    assert_eq!(
        sent_after_a_restart(&runtime).await?,
        ["Segunda pregunta", "Tercera pregunta"],
        "killed while the first is answered"
    );
    completed(&mut runtime, &first).await?;
    assert_eq!(
        sent_after_a_restart(&runtime).await?,
        ["Tercera pregunta"],
        "killed while the second is answered"
    );
    Ok(())
}

/// The disk refuses while the person writes and removes: each order says so
/// and changes nothing, neither now nor on disk once it writes again.
#[tokio::test]
async fn a_refused_disk_refuses_the_order_and_never_keeps_it_later() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (_frames, _first) = answering_with_two_queued(&mut runtime).await?;
    let before = waiting(&runtime.state);
    let second = runtime.state.durable.assistant.queue[0].id.clone();
    for order in [
        Command::Chat {
            text: "Cuarta pregunta".into(),
            attachments: Vec::new(),
            primary: false,
        },
        Command::ChatQueued {
            id: second,
            action: QueuedAction::Remove,
        },
    ] {
        let disk = refuse_snapshots(&runtime)?;
        let refused = runtime.command(order).await.err().context("it was kept")?;
        assert!(refused.to_string().contains("synthetic full disk"));
        assert_eq!(waiting(&runtime.state), before);
        disk.execute_batch("DROP TRIGGER refuse_snapshots")?;
        let kept = waiting_once_all_is_written(&runtime).await?;
        assert_eq!(kept, before, "the refused order was kept");
    }
    Ok(())
}

/// The disk refuses to let the next message go: it stays, unsent, however
/// many events come; it leaves, once, with the first one the disk accepts.
#[tokio::test]
async fn a_refused_disk_holds_the_next_message_which_leaves_once_it_writes() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (mut frames, first) = answering_with_two_queued(&mut runtime).await?;
    runtime
        .apply(Event::Completed {
            request_id: first,
            text: None,
        })
        .await?;
    let both = ["Segunda pregunta", "Tercera pregunta"];
    let disk = refuse_snapshots(&runtime)?;
    for _ in 0..2 {
        assert!(runtime.hub_event(any_hub_event()).await.is_err());
        // The clock alone never tries it again.
        runtime.apply(Event::Tick).await?;
        assert!(written(&mut frames).is_empty(), "sent without the disk");
        assert_eq!(waiting(&runtime.state), both);
    }
    disk.execute_batch("DROP TRIGGER refuse_snapshots")?;
    assert_eq!(waiting_once_all_is_written(&runtime).await?, both);

    runtime.hub_event(any_hub_event()).await?;
    let sends = chat_sends(&written(&mut frames));
    assert_eq!(sends.len(), 1, "{sends:?}");
    assert_eq!(sends[0].1, both[0]);
    assert_eq!(waiting_on_disk(&runtime)?, [both[1]]);
    Ok(())
}

/// The hub refuses a queued message while the disk does not write: the turn
/// it opened ends all the same, and the message waits first with its cause,
/// in memory and on disk once it writes.
#[tokio::test]
async fn a_message_the_hub_refuses_comes_back_even_when_the_disk_refuses_too() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let (mut frames, first) = answering_with_two_queued(&mut runtime).await?;
    completed(&mut runtime, &first).await?;
    let second = chat_sends(&written(&mut frames))[0].0.clone();
    let disk = refuse_snapshots(&runtime)?;
    let refused = runtime
        .hub_event(HubEvent::Frame(json!({
            "event":"error","id":second,
            "data":{"session_id":SESSION,"code":"session_busy","message":"Wait or interrupt the current turn"}
        })))
        .await;
    assert!(refused.is_err(), "the refusal of the disk is told");
    let assistant = &runtime.state.durable.assistant;
    assert_eq!(assistant.active_request, None, "the turn is still alive");
    assert_eq!(assistant.queue[0].id, second, "back first");
    assert!(assistant.queue[0].refused.is_some());
    let both = ["Segunda pregunta", "Tercera pregunta"];
    assert_eq!(waiting(&runtime.state), both);
    disk.execute_batch("DROP TRIGGER refuse_snapshots")?;
    assert_eq!(waiting_once_all_is_written(&runtime).await?, both);
    Ok(())
}
