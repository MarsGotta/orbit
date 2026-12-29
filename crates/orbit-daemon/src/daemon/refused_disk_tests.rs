//! What a disk that refuses, or never answers, does to each event of a voice
//! note, of a capture and of the helper. An order it refuses leaves nothing:
//! neither in memory nor, once it writes again, on disk. What the helper says
//! has already happened: it is taken at once, whatever the disk does. Audio,
//! notes and recordings are invented.
use super::meeting_continuity_tests::{frame, phase, start};
use super::saving_tests::{all_is_written, in_conversation, on_disk, refuse_snapshots};
use super::*;
use crate::daemon::audio::tests::fixture;
use crate::daemon::audio::{FullStop, tests::pending_work};
use crate::daemon::calendar::tests::{next_command, seed};
use crate::daemon::store_actor_tests::hold_the_actor;
use orbit_core::CapturePhase;
use orbit_core::notice::NoticeCode;

/// Longer than any turn of these takes, shorter than a person waits.
const PROMPT: Duration = Duration::from_secs(5);

/// The snapshot is written once more and refused from then on.
fn refuse_after_the_next(runtime: &Runtime) -> Result<rusqlite::Connection> {
    let database = rusqlite::Connection::open(runtime.paths.store.join("orbit.sqlite3"))?;
    database.execute_batch(
        "CREATE TABLE synthetic_writes(n INTEGER NOT NULL);
         INSERT INTO synthetic_writes VALUES (0);
         CREATE TRIGGER synthetic_count AFTER UPDATE ON settings
         WHEN NEW.key='snapshot' BEGIN UPDATE synthetic_writes SET n=n+1; END;
         CREATE TRIGGER refuse_snapshots BEFORE UPDATE ON settings
         WHEN NEW.key='snapshot' AND (SELECT n FROM synthetic_writes) > 0 BEGIN
           SELECT RAISE(ABORT, 'synthetic full disk');
         END;",
    )?;
    Ok(database)
}

/// A note of `samples` at 8 kHz, dictated and about to be stored.
fn dictated(runtime: &mut Runtime, samples: usize) -> Result<()> {
    runtime.capture.buffer.begin_voice()?;
    runtime.audio.lifecycle.voice.submit = true;
    runtime
        .capture
        .buffer
        .ingest(&frame("voz", 0, samples), 1_234)?;
    Ok(())
}

fn refused(result: Result<()>) -> Result<()> {
    let error = result.err().context("the disk refused nothing")?;
    assert!(error.to_string().contains("synthetic full disk"), "{error}");
    Ok(())
}

/// The disk writes again: what it holds is what memory does, and nothing of
/// a decision that was refused.
async fn disk_and_memory_agree(runtime: &Runtime, disk: &rusqlite::Connection) -> Result<()> {
    disk.execute_batch("DROP TRIGGER refuse_snapshots")?;
    all_is_written(runtime).await?;
    assert_eq!(on_disk(runtime)?.durable, runtime.state.durable);
    Ok(())
}

/// A link that is connecting: adopted in memory, not saved by itself.
fn connecting(runtime: &mut Runtime) -> Result<()> {
    // A port nothing listens on.
    runtime.settings.hub_url = Some("http://127.0.0.1:9".into());
    runtime.settings.device_id = Some("11111111-1111-4111-8111-111111111111".into());
    runtime.link.token = Some("synthetic-not-a-credential".into());
    crate::daemon::authority_fixture::set(&mut runtime.state, "connection", json!("offline"));
    runtime.connect();
    assert_eq!(runtime.state.connection(), Connection::Connecting);
    let task = runtime.link.task.as_ref().context("nothing connects")?;
    task.abort();
    Ok(())
}

#[tokio::test]
async fn a_note_too_short_is_said_even_when_the_disk_refuses() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    dictated(&mut runtime, 720)?;
    let disk = refuse_snapshots(&runtime)?;
    runtime.dispatch_voice_transcription().await?;
    assert_eq!(
        runtime.state.notice_code(),
        Some(NoticeCode::VoiceNoteTooShort)
    );
    assert!(runtime.state.views.short_voice_note.is_some());
    disk_and_memory_agree(&runtime, &disk).await
}

/// The note's audio is on disk before the note itself; a disk that refuses
/// the note leaves the conversation as it was, there and in memory.
#[tokio::test]
async fn a_voice_note_the_disk_refuses_is_nowhere_and_its_audio_is_kept() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    dictated(&mut runtime, 8_000)?;
    let disk = refuse_snapshots(&runtime)?;
    refused(runtime.dispatch_voice_transcription().await)?;
    assert!(runtime.state.durable.assistant.turn.is_none());
    assert_eq!(runtime.fixture_store.diagnostics()?.chunk_count, 1);
    disk_and_memory_agree(&runtime, &disk).await
}

/// Until its audio is on disk, what was dictated stays in memory: refused,
/// it is all there for the next try.
#[tokio::test]
async fn a_voice_note_whose_audio_the_disk_refuses_keeps_its_pcm() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    dictated(&mut runtime, 8_000)?;
    let database = rusqlite::Connection::open(runtime.paths.store.join("orbit.sqlite3"))?;
    database.execute_batch(
        "CREATE TRIGGER refuse_audio BEFORE INSERT ON chunks BEGIN
           SELECT RAISE(ABORT, 'synthetic full disk');
         END;",
    )?;
    refused(runtime.dispatch_voice_transcription().await)?;
    let voice = runtime.capture.buffer.voice.as_ref();
    let kept = voice.context("what was dictated is gone")?;
    assert_eq!(kept.pcm.len(), 2 * 8_000);
    assert!(runtime.state.durable.assistant.turn.is_none());
    Ok(())
}

/// Why a stored note was not sent, refused by the disk: the note stays, and
/// the disk never says of it what memory does not.
#[tokio::test]
async fn a_note_whose_failure_the_disk_refuses_is_the_same_on_disk_and_in_memory() -> Result<()> {
    for occupied in [false, true] {
        let directory = tempfile::tempdir()?;
        let (mut runtime, _helper) = fixture(directory.path())?;
        let _hub = in_conversation(&mut runtime).await?;
        if occupied {
            runtime.link.token = Some("synthetic".into());
            let generation = runtime.state.generation();
            pending_work(&mut runtime.assistant.voice_task, generation, ())?;
        }
        dictated(&mut runtime, 8_000)?;
        let disk = refuse_after_the_next(&runtime)?;
        refused(runtime.dispatch_voice_transcription().await)?;
        let turn = runtime.state.durable.assistant.turn.as_ref();
        let voice = turn.and_then(|turn| turn.user.voice.as_ref());
        assert_eq!(voice.context("the note is gone")?.failure, None);
        disk_and_memory_agree(&runtime, &disk).await?;
    }
    Ok(())
}

#[tokio::test]
async fn a_capture_start_the_disk_refuses_is_still_starting_there_and_here() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    runtime
        .apply(Event::StartMeeting {
            id: "reunion-sintetica".into(),
            title: "Reunión sintética".into(),
            audio: orbit_core::protocol::MeetingAudio::MicrophoneOnly,
        })
        .await?;
    let command = helper.recv().await.context("start command absent")?;
    let disk = refuse_snapshots(&runtime)?;
    let answer = json!({"event":"response", "id":command["id"], "ok":true,
        "result":{"stream_id":command["stream_id"]}});
    refused(runtime.native_event(answer).await)?;
    assert_eq!(phase(&runtime), Some(CapturePhase::Starting));
    disk_and_memory_agree(&runtime, &disk).await
}

/// The end of a recording: its audio is sealed before anything is decided,
/// so a disk that refuses the end loses none of it, and no closure is left
/// for a recording that memory still has open.
#[tokio::test]
async fn a_capture_end_the_disk_refuses_keeps_the_audio_and_leaves_no_closure() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let stream = start(&mut runtime, &mut helper).await?;
    runtime.native_event(frame(&stream, 0, 100)).await?;
    runtime.apply(Event::FinishMeeting).await?;
    let stop = helper.recv().await.context("audio_stop absent")?;
    let disk = refuse_snapshots(&runtime)?;
    let drained = json!({"event":"response","id":stop["id"],"ok":true,
        "result":{"stream_id":stream,"drain_complete":true}});
    // The seal still in flight defers the end to its receipt.
    let mut ended = runtime.native_event(drained).await;
    while ended.is_ok() {
        runtime.store_actor.run(|_| Ok(())).await?;
        ended = runtime.on_work_sealed().await;
        anyhow::ensure!(
            phase(&runtime) == Some(CapturePhase::Finalizing),
            "the disk refused nothing"
        );
    }
    refused(ended)?;
    assert_eq!(phase(&runtime), Some(CapturePhase::Finalizing));
    assert_eq!(runtime.fixture_store.diagnostics()?.chunk_count, 1);
    let closure = runtime
        .fixture_store
        .get_job("finalize-reunion-sintetica")?;
    assert!(closure.is_none(), "a closure of an open recording");
    disk_and_memory_agree(&runtime, &disk).await
}

/// The link's «connecting» has no save of its own, so the next decision that
/// waits for the disk would pay for it. What the helper says never does.
#[tokio::test]
async fn a_helper_that_comes_up_is_ready_whatever_the_disk_does() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    crate::daemon::authority_fixture::set(
        &mut runtime.state,
        "capabilities.native_helper",
        json!(false),
    );
    let _disk = refuse_snapshots(&runtime)?;
    connecting(&mut runtime)?;
    runtime
        .handle_native_event(json!({"event":"ready","version":1}))
        .await;
    assert!(runtime.state.capabilities().native_helper());
    let asked = helper.try_recv().context("the helper was asked nothing")?;
    assert_eq!(asked["command"], "status");
    Ok(())
}

#[tokio::test]
async fn permissions_are_observed_whatever_the_disk_does() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    runtime.native_send("status", json!({})).await?;
    let asked = helper.recv().await.context("status absent")?;
    let _disk = refuse_snapshots(&runtime)?;
    connecting(&mut runtime)?;
    runtime
        .handle_native_event(json!({"event":"response","id":asked["id"],"ok":true,
            "result":{"permissions":{"microphone":"denied","screen":true,
                "accessibility":false,"calendars":"not_determined"}}}))
        .await;
    assert_eq!(
        runtime.state.capabilities().microphone_state(),
        orbit_core::PermissionState::Denied
    );
    Ok(())
}

#[tokio::test]
async fn the_calendars_permission_is_observed_whatever_the_disk_does() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    seed(&mut runtime, &mut helper).await?;
    runtime.calendar_command(orbit_core::calendar_control::CalendarCommand::RequestPermission)?;
    let asked = next_command(&mut helper).await?;
    assert_eq!(asked["command"], "permissions");
    let _disk = refuse_snapshots(&runtime)?;
    connecting(&mut runtime)?;
    runtime
        .handle_native_event(json!({"event":"response","id":asked["id"],"ok":true,
            "result":{"calendars":"denied"}}))
        .await;
    assert_eq!(
        runtime.state.capabilities().calendar(),
        Some(orbit_core::calendar::CalendarAuthorization::Denied)
    );
    Ok(())
}

/// The helper dies while a meeting records and the hub is reconnecting: the
/// recording is cut and its tail sealed even though no snapshot is written.
#[tokio::test]
async fn a_helper_lost_cuts_the_recording_and_seals_its_tail_whatever_the_disk_does() -> Result<()>
{
    let mut gaps = Vec::new();
    for refuses in [false, true] {
        let directory = tempfile::tempdir()?;
        let (mut runtime, mut helper) = fixture(directory.path())?;
        let stream = start(&mut runtime, &mut helper).await?;
        runtime.native_event(frame(&stream, 0, 100)).await?;
        let _disk = refuses.then(|| refuse_snapshots(&runtime)).transpose()?;
        connecting(&mut runtime)?;
        runtime
            .handle_native_event(json!({"event":"helper_disconnected"}))
            .await;
        all_is_written(&runtime).await?;
        assert!(!runtime.state.capabilities().native_helper());
        assert_eq!(phase(&runtime), Some(CapturePhase::Interrupted));
        assert!(runtime.audio.mic_stream.is_none(), "the stream stayed open");
        let recording = runtime.state.durable.capture.recording.as_ref();
        gaps.push(recording.context("recording absent")?.gaps);
        assert_eq!(runtime.fixture_store.diagnostics()?.chunk_count, 1);
    }
    assert_eq!(gaps[0], gaps[1], "the disk changed what the cut declares");
    Ok(())
}

/// A stop the helper cannot receive is known at once: with the writer held,
/// the order to stop still answers and the helper counts as gone.
#[tokio::test]
async fn a_stop_the_helper_never_got_does_not_wait_for_the_disk() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let _stream = start(&mut runtime, &mut helper).await?;
    drop(helper);
    connecting(&mut runtime)?;
    let release = hold_the_actor(&runtime)?;
    let stopped =
        tokio::time::timeout(PROMPT, runtime.request_full_audio_stop(FullStop::Cut)).await;
    drop(release);
    assert!(stopped.context("the stop waited for the disk")?.is_err());
    assert!(!runtime.state.capabilities().native_helper());
    Ok(())
}

/// The same for a stop still owed, sent again to a channel closed since.
#[tokio::test]
async fn an_owed_stop_the_helper_never_got_does_not_wait_for_the_disk() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let _stream = start(&mut runtime, &mut helper).await?;
    let (full, occupied) = mpsc::channel(1);
    full.try_send(json!({"fixture":"occupied"}))?;
    runtime.helper.sender = full;
    let asked = runtime.request_full_audio_stop(FullStop::Cut).await;
    assert!(asked.is_err() && runtime.audio.full_stop_send_owed());
    drop(occupied);
    connecting(&mut runtime)?;
    let release = hold_the_actor(&runtime)?;
    let stopped = tokio::time::timeout(PROMPT, runtime.retry_full_stop_send()).await;
    drop(release);
    assert!(stopped.context("the stop waited for the disk")?.is_err());
    assert!(!runtime.state.capabilities().native_helper());
    Ok(())
}
