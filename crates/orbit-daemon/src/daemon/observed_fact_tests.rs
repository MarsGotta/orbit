//! What Orbit observes and cannot refuse (a hole in the audio, a sealed
//! fragment, the mute, the call's phase, the link connecting) is counted as
//! it was, never waits for the disk, and reaches it soon. Recordings, calls
//! and audio are invented.
use super::meeting_continuity_tests::{frame, start};
use super::saving_tests::{all_is_written, in_conversation, on_disk, refuse_snapshots};
use super::*;
use crate::daemon::audio::tests::{fixture, settle_seal_receipts};
use crate::daemon::store_actor_tests::{hold_the_actor, pending_segment};
use orbit_core::CallPhase;
use orbit_core::voice::TurnAction;

/// Longer than any turn of these takes, shorter than a person waits.
const PROMPT: Duration = Duration::from_secs(5);

/// What the recording counts: its fragments and gaps, then each track's with
/// the start of its last fragment.
type Counts = (u64, u64, Vec<(String, u64, u64, i64)>);

fn counts(state: &State) -> Result<Counts> {
    let recording = state.durable.capture.recording.as_ref();
    let recording = recording.context("recording absent")?;
    let tracks = recording.tracks.iter().map(|track| {
        (
            track.name.clone(),
            track.sealed_chunks,
            track.gaps,
            track.last_chunk_at_ms,
        )
    });
    Ok((recording.sealed_chunks, recording.gaps, tracks.collect()))
}

fn declared_gap(stream: &str) -> Value {
    json!({"v":1,"event":"gap","source":"mic_local","stream_id":stream,
        "reason":"daemon_backpressure","frames":2_400})
}

/// A call whose audio this take does not need.
fn in_a_call(runtime: &mut Runtime, phase: CallPhase) {
    runtime.state.durable.voice.call = Some(orbit_core::CallState {
        id: "llamada-sintetica".into(),
        phase,
        started_at_ms: 0,
        expires_at_ms: i64::MAX,
        turns: 0,
        origin: orbit_core::CallOrigin::App,
        ceiling_notice_given: false,
    });
}

fn call_phase(state: &State) -> Option<CallPhase> {
    state.durable.voice.call.as_ref().map(|call| call.phase)
}

/// Every way a recording counts a hole or a fragment, one after another, by
/// track and in total; then a restart that finds an older state.
#[tokio::test]
async fn holes_and_fragments_are_counted_by_track_and_in_total() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let stream = start(&mut runtime, &mut helper).await?;
    let mic = |sealed: u64, gaps: u64, at: i64| vec![("mic_local".to_owned(), sealed, gaps, at)];

    for sequence in 0..2 {
        runtime
            .native_event(frame(&stream, sequence, 8_000))
            .await?;
    }
    settle_seal_receipts(&mut runtime).await?;
    let (sealed, gaps, tracks) = counts(&runtime.state)?;
    let last = tracks[0].3;
    assert_eq!((sealed, gaps, tracks), (2, 0, mic(2, 0, last)));
    assert!(last > 0, "the track does not say when its last audio began");

    // Declared by whoever dropped it: once in total and once in its track.
    runtime.native_event(declared_gap(&stream)).await?;
    assert_eq!(counts(&runtime.state)?, (2, 1, mic(2, 1, last)));
    // A damaged frame of a known source.
    runtime.drop_audio_event(Some("mic_local"), "synthetic damage");
    assert_eq!(counts(&runtime.state)?, (2, 2, mic(2, 2, last)));
    // Of a source this recording has no track for: only in total.
    runtime.drop_audio_event(Some("remote_app"), "synthetic damage");
    assert_eq!(counts(&runtime.state)?, (2, 3, mic(2, 2, last)));
    // Of a source nobody knows: the recording's, of no track.
    runtime.drop_audio_event(Some("otra"), "synthetic damage");
    runtime.drop_audio_event(None, "synthetic damage");
    assert_eq!(counts(&runtime.state)?, (2, 5, mic(2, 2, last)));
    // The fragments that did not fit in the reserve; another recording's
    // are not this one's.
    let lost = |recording: &str, sequence| {
        let mut segment = pending_segment(recording, sequence);
        segment.pcm = vec![7; 65 * 1024 * 1024];
        segment
    };
    assert!(
        runtime
            .seal(vec![lost("reunion-sintetica", 7), lost("otra-reunion", 8)])
            .is_err()
    );
    assert_eq!(counts(&runtime.state)?, (2, 6, mic(2, 3, last)));

    all_is_written(&runtime).await?;
    assert_eq!(counts(&on_disk(&runtime)?)?, counts(&runtime.state)?);

    // The state a sudden end left is older than what was sealed.
    let recording = runtime.state.durable.capture.recording.as_mut();
    let recording = recording.context("recording absent")?;
    recording.sealed_chunks = 1;
    recording.tracks.clear();
    runtime.restore_capture_record()?;
    assert_eq!(counts(&runtime.state)?, (2, 6, mic(2, 0, last)));
    // Nothing is ever counted down.
    let recording = runtime.state.durable.capture.recording.as_mut();
    recording.context("recording absent")?.sealed_chunks = 9;
    runtime.restore_capture_record()?;
    assert_eq!(counts(&runtime.state)?, (9, 6, mic(2, 0, last)));
    Ok(())
}

#[tokio::test]
async fn a_declared_gap_does_not_wait_for_the_disk() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let stream = start(&mut runtime, &mut helper).await?;
    let release = hold_the_actor(&runtime)?;
    let gap = tokio::time::timeout(PROMPT, runtime.native_event(declared_gap(&stream))).await;
    drop(release);
    gap.context("the gap waited for the disk")??;
    let (_, gaps, tracks) = counts(&runtime.state)?;
    assert_eq!((gaps, tracks[0].2), (1, 1));
    all_is_written(&runtime).await?;
    assert_eq!(counts(&on_disk(&runtime)?)?, counts(&runtime.state)?);
    Ok(())
}

#[tokio::test]
async fn the_calls_phase_does_not_wait_for_the_disk() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    in_a_call(&mut runtime, CallPhase::UserSpeaking);
    runtime.store_actor.snapshot(&runtime.state).await?;
    runtime.persisted = crate::daemon::kernel::Persisted::new(&runtime.state);
    let release = hold_the_actor(&runtime)?;
    let ended = runtime.finish_call_frame(TurnAction::Finish { submit: true });
    let ended = tokio::time::timeout(PROMPT, ended).await;
    drop(release);
    ended.context("the end of a turn waited for the disk")??;
    assert_eq!(call_phase(&runtime.state), Some(CallPhase::Waiting));
    all_is_written(&runtime).await?;
    assert_eq!(call_phase(&on_disk(&runtime)?), Some(CallPhase::Waiting));
    Ok(())
}

/// «Connecting» is saved by itself: the next decision does not pay for it.
#[tokio::test]
async fn a_link_that_connects_is_on_disk_soon() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    // A port nothing listens on.
    runtime.settings.hub_url = Some("http://127.0.0.1:9".into());
    runtime.settings.device_id = Some("11111111-1111-4111-8111-111111111111".into());
    runtime.link.token = Some("synthetic-not-a-credential".into());
    runtime.apply(Event::Connect(Connection::Offline)).await?;
    assert_eq!(on_disk(&runtime)?.connection(), Connection::Offline);
    runtime.connect();
    let task = runtime.link.task.as_ref().context("nothing connects")?;
    task.abort();
    all_is_written(&runtime).await?;
    assert_eq!(on_disk(&runtime)?.connection(), Connection::Connecting);
    Ok(())
}

/// The helper says one thing at a time, and what it leaves out stays.
#[tokio::test]
async fn the_voice_processing_is_what_the_helper_last_said() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let told = |state: &State| {
        let seen = state.capabilities();
        (
            seen.voice_processing_supported,
            seen.voice_processing_available,
            seen.playback_reference_available,
        )
    };
    runtime.observe_voice_capabilities(&json!({
        "supported_audio_processing": ["unprocessed", "voice_processing"],
        "voice_processing_available": true, "playback_reference_available": true,
    }))?;
    assert_eq!(told(&runtime.state), (true, true, true));
    runtime.observe_voice_capabilities(&json!({"voice_processing_available": false}))?;
    assert_eq!(told(&runtime.state), (true, false, true));
    runtime.observe_voice_capabilities(&json!({"playback_reference_available": false}))?;
    assert_eq!(told(&runtime.state), (true, false, false));
    Ok(())
}

/// The work that waits is counted by the upkeep.
#[tokio::test]
async fn the_upkeep_counts_the_work_that_waits() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let job = Job {
        id: "trabajo-sintetico".into(),
        kind: orbit_store::QueueKind::AudioProcessingReceipt.into(),
        state: JobState::Queued,
        created_at: 1,
        payload: json!({}),
    };
    let queued = runtime
        .store_actor
        .run(move |store| Ok(store.enqueue_job(&job)?));
    queued.await?;
    runtime.maintain_state().await?;
    assert_eq!(runtime.state.durable.pending_jobs, 1);
    Ok(())
}

/// Only `apply` carries an effect or a change of authority out. Sent here by
/// mistake, such an event is not adopted, is logged with who sent it, and is
/// an error for its caller.
#[tokio::test]
async fn an_event_with_consequences_is_not_adopted_as_a_fact() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let log = directory.path().join("daemon.log");
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::at(log.clone(), 65_536));
    start(&mut runtime, &mut helper).await?;
    for event in [
        // An authority change, an effect, and both.
        Event::HubTransportReady,
        Event::FinishMeeting,
        Event::PrivacyStop,
    ] {
        let before = runtime.state.clone();
        let name = format!("{event:?}");
        let refused = runtime.observe(event).err();
        let refused = refused.context("adopted as a fact")?.to_string();
        assert!(
            refused.contains("observed_fact_tests.rs"),
            "{name}: {refused}"
        );
        assert_eq!(runtime.state, before, "{name}");
    }
    assert!(helper.try_recv().is_err(), "an effect was carried out");
    let logged = std::fs::read_to_string(log)?;
    assert_eq!(logged.matches("observed_fact_not_adopted").count(), 3);
    all_is_written(&runtime).await?;
    assert_eq!(on_disk(&runtime)?.durable, runtime.state.durable);
    Ok(())
}

/// A decision or a stop adopts its state before it saves it, and hears of
/// the helper and the audio in between. What it owes the disk stays its own
/// to wait for, and to be told that it was refused.
#[tokio::test]
async fn a_fact_told_during_a_decision_leaves_its_save_to_it() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    start(&mut runtime, &mut helper).await?;
    let adopted = json!("40000000-0000-4000-8000-000000000042");
    crate::daemon::authority_fixture::set(&mut runtime.state, "session_id", adopted);
    runtime.observe(Event::CaptureGap(orbit_core::CaptureGap::Unattributed))?;
    all_is_written(&runtime).await?;
    assert_eq!(on_disk(&runtime)?.session_id(), None);
    let _disk = refuse_snapshots(&runtime)?;
    let refused = runtime.apply(Event::Tick).await;
    assert!(refused.is_err(), "nobody was told that the disk refused");
    Ok(())
}

/// The capture task goes on alone between two turns of the loop: it hears of
/// a fact that closes its way when the fact is adopted, not at the next turn.
#[tokio::test]
async fn the_capture_task_hears_of_a_fact_at_once() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, _helper) = fixture(directory.path())?;
    let _hub = in_conversation(&mut runtime).await?;
    runtime.settle_capture_lane().await;
    assert!(runtime.capture.lane.lock().upload.online);
    runtime.observe(Event::Connecting)?;
    assert!(!runtime.capture.lane.lock().upload.online);
    Ok(())
}
