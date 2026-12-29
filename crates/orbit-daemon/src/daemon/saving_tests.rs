//! The kernel saves what a decision changed: after each event of a voice
//! note, the queue or the agent's question, what a restart would read is
//! what memory holds, and a disk that refuses neither keeps a turn alive nor
//! is left with an older state. Conversations, notes and texts are invented.
use super::*;
use crate::daemon::audio::tests::fixture;
use orbit_core::notice::NoticeCode;
use orbit_core::{Approval, QueueEvent, VoiceTranscriptionFailure};

const SESSION: &str = "30000000-0000-4000-8000-000000000041";

/// What losing it at a sudden end would lose data or authority. The turn
/// counts by its message, when it is a voice note.
fn kept(state: &State) -> Value {
    let assistant = &state.durable.assistant;
    let voice = assistant.turn.as_ref().map(|turn| &turn.user);
    json!({
        "stopped": [json!(state.privacy_stopped()), json!(state.privacy_stop_by())],
        "generation": state.generation(),
        "connection": state.connection(),
        "session_id": state.session_id(),
        "agent_id": state.agent_id(),
        "voice": voice.filter(|message| message.voice.is_some()),
        "pending_voice": assistant.pending_voice,
        "pending_approval": assistant.pending_approval,
        "queue": assistant.queue,
        "recording": state.durable.capture.recording,
        "discarding": state.durable.capture.discarding(),
        "call": state.durable.voice.call,
    })
}

pub(super) fn on_disk(runtime: &Runtime) -> Result<State> {
    let stored = runtime.fixture_store.load_snapshot::<State>()?;
    stored.context("nothing was saved")
}

/// Decides `event`, checks that it changed something of the kept part, and
/// reads the disk at once: nothing else has had a chance to save it.
async fn kept_at_once(runtime: &mut Runtime, what: &str, event: Event) -> Result<()> {
    let before = kept(&runtime.state);
    runtime.apply(event).await?;
    let now = kept(&runtime.state);
    assert_ne!(now, before, "{what}: it changed nothing to keep");
    assert_eq!(kept(&on_disk(runtime)?), now, "{what}: not on disk");
    Ok(())
}

/// What the person writes: sent, or queued behind the turn under way.
fn write(id: &str) -> Event {
    Event::Queue(QueueEvent::Write {
        id: id.into(),
        text: format!("Pregunta {id}"),
        attachments: Vec::new(),
        voice_in_progress: false,
    })
}

fn answered(id: &str) -> Event {
    Event::Completed {
        request_id: id.into(),
        text: Some("Respuesta sintética".into()),
    }
}

fn question() -> Approval {
    Approval {
        request_id: "permiso".into(),
        description: "Una orden sintética".into(),
        clarification: false,
        choices: Vec::new(),
        questions: Vec::new(),
        deletes: None,
    }
}

fn asked(turn: &str) -> Event {
    Event::Approval {
        turn_id: turn.into(),
        approval: question(),
    }
}

/// A conversation open, on disk, with the hub on line. What comes back takes
/// the frames written to it.
pub(super) async fn in_conversation(runtime: &mut Runtime) -> Result<mpsc::Receiver<Value>> {
    let (sender, frames) = mpsc::channel(16);
    runtime.link.outbound.install(sender);
    let session = Event::Session {
        id: SESSION.into(),
        agent_id: None,
    };
    kept_at_once(runtime, "conversation", session).await?;
    Ok(frames)
}

pub(super) fn refuse_snapshots(runtime: &Runtime) -> Result<rusqlite::Connection> {
    let database = rusqlite::Connection::open(runtime.paths.store.join("orbit.sqlite3"))?;
    database.execute_batch(
        "CREATE TRIGGER refuse_snapshots BEFORE UPDATE ON settings
         WHEN NEW.key='snapshot' BEGIN
           SELECT RAISE(ABORT, 'synthetic full disk');
         END;",
    )?;
    Ok(database)
}

/// Waits until the writer owes nothing. It writes a snapshot it owes before
/// the second operation admitted after it, not always before the first.
pub(super) async fn all_is_written(runtime: &Runtime) -> Result<()> {
    runtime.store_actor.run(|_| Ok(())).await?;
    runtime.store_actor.run(|_| Ok(())).await?;
    Ok(())
}

#[tokio::test]
async fn each_event_of_a_voice_note_is_on_disk_when_its_decision_ends() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    let stored = |id: &str| Event::VoiceStored {
        id: id.into(),
        duration_ms: 1_500,
    };
    let failed = |id: &str| Event::VoiceFailed {
        id: id.into(),
        failure: VoiceTranscriptionFailure::local("transcription_http_error"),
    };
    for (what, event) in [
        ("stored", stored("nota-una")),
        ("failed", failed("nota-una")),
        (
            "tried again",
            Event::VoiceRetry {
                id: "nota-una".into(),
            },
        ),
        ("failed again", failed("nota-una")),
        ("another stored, the first waits", stored("nota-dos")),
        (
            "the second heard and sent",
            Event::SubmitVoice {
                id: "nota-dos".into(),
                text: "Lo que dice la nota".into(),
                duration_ms: 1_500,
            },
        ),
        (
            "the first discarded",
            Event::VoiceDiscard {
                id: "nota-una".into(),
            },
        ),
    ] {
        kept_at_once(&mut runtime, what, event).await?;
    }
    runtime.apply(answered("nota-dos")).await?;
    kept_at_once(&mut runtime, "a third stored", stored("nota-tres")).await?;
    let unheard = Event::VoiceUnheard {
        id: "nota-tres".into(),
    };
    kept_at_once(&mut runtime, "nothing heard in it", unheard).await
}

#[tokio::test]
async fn each_event_of_the_queue_and_the_question_is_on_disk_when_its_decision_ends() -> Result<()>
{
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    runtime.apply(write("primera")).await?;
    let queue = |event| Event::Queue(event);
    for (what, event) in [
        ("asked", asked("primera")),
        ("queued", write("segunda")),
        ("queued", write("tercera")),
        ("queued", write("cuarta")),
        (
            "removed",
            queue(QueueEvent::Remove {
                id: "segunda".into(),
            }),
        ),
        (
            "sent now",
            queue(QueueEvent::SendNow {
                id: "cuarta".into(),
            }),
        ),
    ] {
        kept_at_once(&mut runtime, what, event).await?;
    }
    runtime.apply(answered("cuarta")).await?;
    kept_at_once(&mut runtime, "sent next", queue(QueueEvent::SendNext)).await
}

/// The end of a turn is the hub's word: a disk that refuses to write does not
/// keep the turn alive. The next queued message still waits for its own save,
/// and once the disk writes again it holds what memory does.
#[tokio::test]
async fn a_refused_disk_never_keeps_a_finished_turn_alive() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    for turn in ["primera", "segunda"] {
        runtime.apply(write(turn)).await?;
    }
    let disk = refuse_snapshots(&runtime)?;
    runtime.apply(answered("primera")).await?;
    let ended = &runtime.state.durable.assistant.active_request;
    assert_eq!(*ended, None, "the turn is still alive");
    let next = runtime.apply(Event::Queue(QueueEvent::SendNext)).await;
    assert!(next.is_err(), "sent without the disk");
    assert_eq!(runtime.state.durable.assistant.active_request, None);
    assert_eq!(runtime.state.durable.assistant.queue.len(), 1);
    disk.execute_batch("DROP TRIGGER refuse_snapshots")?;
    all_is_written(&runtime).await?;
    assert_eq!(on_disk(&runtime)?.durable, runtime.state.durable);
    Ok(())
}

/// A turn that ends with its question open has something to save, so the
/// refusal is told; the turn and its question have ended all the same.
#[tokio::test]
async fn a_refused_disk_never_brings_back_the_question_of_a_finished_turn() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    runtime.apply(write("primera")).await?;
    runtime.apply(asked("primera")).await?;
    let disk = refuse_snapshots(&runtime)?;
    assert!(runtime.apply(answered("primera")).await.is_err());
    let assistant = &runtime.state.durable.assistant;
    assert_eq!(assistant.active_request, None, "the turn is still alive");
    assert_eq!(assistant.pending_approval, None);
    disk.execute_batch("DROP TRIGGER refuse_snapshots")?;
    all_is_written(&runtime).await?;
    assert_eq!(on_disk(&runtime)?.durable, runtime.state.durable);
    Ok(())
}

/// A notice said outside any decision reaches the disk with the next one,
/// here the clock's.
#[tokio::test]
async fn a_notice_said_by_hand_is_on_disk_after_the_next_tick() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    runtime.say(NoticeCode::ApprovalOutcomeUnknown);
    assert_ne!(on_disk(&runtime)?.durable, runtime.state.durable);
    runtime.apply(Event::Tick).await?;
    all_is_written(&runtime).await?;
    assert_eq!(on_disk(&runtime)?.durable, runtime.state.durable);
    Ok(())
}

/// A hand-made change the disk refuses is not lost either: the writer keeps
/// it, and the decisions after it neither wait for it nor fail.
#[tokio::test]
async fn a_refused_save_is_owed_and_later_decisions_do_not_pay_for_it() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    let disk = refuse_snapshots(&runtime)?;
    runtime.state.durable.assistant.pending_approval = Some(question());
    let saved = runtime
        .persisted
        .save(&runtime.store_actor, &runtime.state)
        .await;
    assert!(saved.is_err());
    runtime.apply(Event::Tick).await?;
    disk.execute_batch("DROP TRIGGER refuse_snapshots")?;
    all_is_written(&runtime).await?;
    assert_eq!(on_disk(&runtime)?.durable, runtime.state.durable);
    Ok(())
}
