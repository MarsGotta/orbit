//! A call stops for lack of audio only when no audio is coming, and for the
//! user's silence only when they are silent and Deimos is not answering.
//! The facts are given, never waited for: a past `last_audio`, a real channel
//! holding the frames the loop has not read, and the frames' own timestamps.
use super::*;
use std::time::{Duration, Instant};

fn logging(runtime: &mut Runtime, directory: &std::path::Path) {
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory));
}

fn last_logged(directory: &std::path::Path, event: &str) -> Result<Value> {
    let log = std::fs::read_to_string(directory.join("logs/daemon.log"))?;
    let line = log
        .lines()
        .rev()
        .find(|line| line.contains(&format!("\"event\":\"{event}\"")))
        .context("event absent from daemon.log")?;
    let line: Value = serde_json::from_str(line)?;
    Ok(line["fields"].clone())
}

fn call_alive(runtime: &Runtime) -> bool {
    runtime.state.durable.voice.call.is_some()
        && runtime
            .audio
            .call
            .as_ref()
            .is_some_and(|call| call.closing_at_ms.is_none())
}

fn last_audio_at(runtime: &mut Runtime, at: Instant) -> Result<()> {
    runtime
        .audio
        .call
        .as_mut()
        .context("call runtime absent")?
        .last_audio = at;
    Ok(())
}

/// The helper kept sending (40 frames of 100 ms, four seconds),
/// the loop was held and read none of them. The tick that comes first must
/// not read the unread frames as silence.
#[tokio::test]
async fn a_held_loop_does_not_cut_a_call_whose_frames_are_waiting() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    let (queue, mut unread) = mpsc::channel(crate::native::NATIVE_EVENTS_CAPACITY);
    for sequence in 1..=40 {
        queue.try_send(call_frame(&stream, sequence, false))?;
    }
    // The last frame the loop processed is four seconds old.
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(4))?;
    runtime
        .audio
        .note_loop_tick(unread.len(), Duration::from_secs(4));
    runtime.check_call_health().await?;
    assert!(
        call_alive(&runtime),
        "the call was cut with 40 frames unread"
    );
    // The loop reads them, and the next tick finds nothing waiting.
    while let Ok(frame) = unread.try_recv() {
        runtime.native_event(frame).await?;
    }
    runtime
        .audio
        .note_loop_tick(unread.len(), Duration::from_millis(3));
    runtime.check_call_health().await?;
    assert!(call_alive(&runtime));
    assert_eq!(
        runtime
            .audio
            .call
            .as_ref()
            .context("call runtime absent")?
            .frames_heard,
        41
    );
    Ok(())
}

/// No frame processed for four seconds and none waiting: the
/// call stops, and the log carries the numbers that say why.
#[tokio::test]
async fn a_call_with_no_audio_stops_and_says_its_numbers() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(4))?;
    runtime
        .audio
        .note_loop_tick(0, Duration::from_millis(1_200));
    runtime.check_call_health().await?;
    assert!(!call_alive(&runtime), "a call with no audio kept going");
    assert_eq!(
        runtime.state.notice_code(),
        Some(NoticeCode::CallStoppedAutomatically)
    );
    assert!(crate::daemon::turn::said::mentions(
        &runtime.state,
        "no_audio"
    ));
    let line = last_logged(directory.path(), "call_stopped_idle")?;
    assert_eq!(line["cause"], "no_audio", "{line}");
    let age: u64 = line["last_frame_age_ms"]
        .as_str()
        .context("age absent")?
        .parse()?;
    assert!((4_000..60_000).contains(&age), "{line}");
    assert_eq!(line["queued_native_events"], "0", "{line}");
    assert_eq!(line["deimos_speaking"], "false", "{line}");
    assert_eq!(line["last_tick_ms"], "1200", "{line}");
    assert_eq!(line["limit_ms"], "3000", "{line}");
    Ok(())
}

/// A real call on 2026-10-18 (Orbit 0.6.0): the audio kept arriving, but a
/// minute after the user's last turn the detector stopped the call `idle` while
/// Deimos was speaking. The frames carry `playback_active` and their own
/// time; nothing here waits.
#[tokio::test]
async fn deimos_speaking_a_minute_after_the_users_last_turn_keeps_the_call() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call_for(&mut runtime, &mut helper, 600_000).await?;
    let started = runtime
        .state
        .durable
        .voice
        .call
        .as_ref()
        .context("call absent")?
        .started_at_ms;
    let mut speaking = call_frame(&stream, 0, false);
    speaking["playback_active"] = json!(true);
    let action = runtime
        .prepare_call_frame(&speaking, started + 61_000)
        .await?;
    assert_eq!(action, orbit_core::voice::TurnAction::None);
    assert!(call_alive(&runtime), "the call stopped while Deimos spoke");
    runtime.link.token = None;
    runtime
        .prepare_call_frame(&call_frame(&stream, 1, false), started + 91_000)
        .await?;
    runtime.check_silence_at(started + 91_000).await?;
    assert!(call_alive(&runtime));
    assert!(runtime.state.views.silence_questions.call.pending());
    runtime
        .prepare_call_frame(&call_frame(&stream, 2, false), started + 106_000)
        .await?;
    runtime.check_silence_at(started + 106_000).await?;
    assert!(!call_alive(&runtime));
    Ok(())
}

/// The helper's word that macOS stopped the call's engine on the same
/// devices and it is starting it again (`stop_in_chain` from 1).
fn engine_restarting(stream: &str, stop_in_chain: u32) -> Value {
    json!({"event":"audio_engine_restarting", "source":"mic_local", "stream_id":stream,
        "stop_in_chain":stop_in_chain})
}

/// The restarted stream's first word: the hole the restart left.
fn engine_restarted(stream: &str) -> Value {
    json!({"event":"gap", "source":"mic_local", "stream_id":stream,
        "reason":"audio_engine_restarted", "frames":0, "duration_ns":3_290_000_000_u64})
}

/// 2026-12-22, macOS 27.2: macOS stopped a call's engine as it started and
/// the helper took 3.29 s to start it again; the daemon read the missing
/// frames as a silent microphone and stopped the call `no_audio` at
/// 3635 ms, with 0 frames. A restart under way is not silence: the call
/// stays open and hears the frames after it.
#[tokio::test]
async fn a_call_whose_engine_restarts_for_3_3_s_stays_open_and_hears_after() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(engine_restarting(&stream, 1)).await?;
    last_audio_at(&mut runtime, Instant::now() - Duration::from_millis(3_635))?;
    runtime
        .audio
        .note_loop_tick(0, Duration::from_millis(1_000));
    runtime.check_call_health().await?;
    assert!(
        call_alive(&runtime),
        "a restart under way was read as a silent microphone"
    );
    runtime.native_event(engine_restarted(&stream)).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime.native_event(call_frame(&stream, 1, false)).await?;
    runtime.check_call_health().await?;
    assert!(call_alive(&runtime));
    assert_eq!(
        runtime
            .audio
            .call
            .as_ref()
            .context("call runtime absent")?
            .frames_heard,
        2
    );
    Ok(())
}

/// The restart's `gap` ends the hold: the normal three seconds count again
/// from the moment it arrives, not from the last frame before the restart.
#[tokio::test]
async fn the_restarts_gap_starts_the_three_second_clock_again() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime.native_event(engine_restarting(&stream, 1)).await?;
    last_audio_at(&mut runtime, Instant::now() - Duration::from_millis(3_600))?;
    runtime.native_event(engine_restarted(&stream)).await?;
    runtime.audio.note_loop_tick(0, Duration::from_millis(10));
    runtime.check_call_health().await?;
    assert!(
        call_alive(&runtime),
        "the gap did not start the clock again"
    );
    // No frame follows the gap for four seconds: that is a silent microphone.
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(4))?;
    runtime.check_call_health().await?;
    assert!(!call_alive(&runtime), "the hold outlived its restart");
    let line = last_logged(directory.path(), "call_stopped_idle")?;
    assert_eq!(line["cause"], "no_audio", "{line}");
    assert_eq!(line["limit_ms"], "3000", "{line}");
    Ok(())
}

/// A restart that never brings audio back does not hold the call forever:
/// at its own limit (10 s without a frame) the call stops with a cause of
/// its own, never `no_audio`, and the log carries its numbers.
#[tokio::test]
async fn a_restart_that_never_finishes_stops_the_call_at_its_own_limit() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime.native_event(engine_restarting(&stream, 2)).await?;
    runtime
        .audio
        .note_loop_tick(0, Duration::from_millis(1_000));
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(9))?;
    runtime.check_call_health().await?;
    assert!(
        call_alive(&runtime),
        "the call was cut inside the restart's limit"
    );
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(11))?;
    runtime.check_call_health().await?;
    assert!(
        !call_alive(&runtime),
        "a restart that never ended held the call"
    );
    assert_eq!(
        runtime.state.notice_code(),
        Some(NoticeCode::CallStoppedAutomatically)
    );
    assert!(crate::daemon::turn::said::mentions(
        &runtime.state,
        "audio_engine_restart_unfinished"
    ));
    let line = last_logged(directory.path(), "call_stopped_idle")?;
    assert_eq!(line["cause"], "audio_engine_restart_unfinished", "{line}");
    assert_eq!(line["limit_ms"], "10000", "{line}");
    assert_eq!(line["stop_in_chain"], "2", "{line}");
    let age: u64 = line["last_frame_age_ms"]
        .as_str()
        .context("age absent")?
        .parse()?;
    assert!((11_000..60_000).contains(&age), "{line}");
    Ok(())
}

/// A restart of a stream that is not the call's holds nothing: the call
/// with no frame for four seconds still stops `no_audio` at three.
#[tokio::test]
async fn another_streams_restart_does_not_hold_the_call() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime
        .native_event(engine_restarting("stream-of-another-capture", 1))
        .await?;
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(4))?;
    runtime.audio.note_loop_tick(0, Duration::from_millis(10));
    runtime.check_call_health().await?;
    assert!(!call_alive(&runtime));
    let line = last_logged(directory.path(), "call_stopped_idle")?;
    assert_eq!(line["cause"], "no_audio", "{line}");
    Ok(())
}

/// The helper's word, sent off its main thread as the engine posts it, that
/// the call's engine stopped; what follows is not decided yet.
fn engine_stopped(stream: &str) -> Value {
    json!({"event":"audio_engine_stopped", "source":"mic_local", "stream_id":stream})
}

fn capture_stopped(reason: &str) -> Value {
    json!({"event":"capture_stopped", "reason":reason, "privacy_stopped":false,
        "drain_complete":true})
}

/// The order never seen yet, and possible: macOS stops the call's engine
/// while the helper's main thread is held (3318 and 3126 ms measured on
/// 2026-12-22), so the restart is decided late. The early word holds the
/// call through a 3.3 s restart, and the audio after it is heard.
#[tokio::test]
async fn an_early_stop_then_a_3_3_s_restart_keeps_the_call() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime.native_event(engine_stopped(&stream)).await?;
    last_audio_at(&mut runtime, Instant::now() - Duration::from_millis(3_635))?;
    runtime
        .audio
        .note_loop_tick(0, Duration::from_millis(1_000));
    runtime.check_call_health().await?;
    assert!(
        call_alive(&runtime),
        "an engine said stopped was read as a silent microphone"
    );
    let line = last_logged(directory.path(), "audio_engine_stopped")?;
    assert_eq!(line["call_held"], "true", "{line}");
    runtime.native_event(engine_restarting(&stream, 1)).await?;
    runtime.native_event(engine_restarted(&stream)).await?;
    runtime.native_event(call_frame(&stream, 1, false)).await?;
    runtime.native_event(call_frame(&stream, 2, false)).await?;
    runtime.check_call_health().await?;
    assert!(call_alive(&runtime));
    assert_eq!(
        runtime
            .audio
            .call
            .as_ref()
            .context("call runtime absent")?
            .frames_heard,
        3
    );
    Ok(())
}

/// The early word and then nothing (the main thread never decides): the
/// call is held only to the restart's limit, 10 s from its last frame, and
/// stops as a restart that did not finish, saying the stop's number in its
/// chain was never known.
#[tokio::test]
async fn an_early_stop_with_nothing_after_stops_the_call_at_ten_seconds() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime.native_event(engine_stopped(&stream)).await?;
    runtime
        .audio
        .note_loop_tick(0, Duration::from_millis(1_000));
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(9))?;
    runtime.check_call_health().await?;
    assert!(
        call_alive(&runtime),
        "the call was cut inside the stop's hold"
    );
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(11))?;
    runtime.check_call_health().await?;
    assert!(!call_alive(&runtime), "an early stop held the call forever");
    assert!(crate::daemon::turn::said::mentions(
        &runtime.state,
        "audio_engine_restart_unfinished"
    ));
    let line = last_logged(directory.path(), "call_stopped_idle")?;
    assert_eq!(line["cause"], "audio_engine_restart_unfinished", "{line}");
    assert_eq!(line["limit_ms"], "10000", "{line}");
    assert_eq!(line["stop_in_chain"], "unknown", "{line}");
    Ok(())
}

/// Both words for one stop, in either order, are one hold: neither opens a
/// second one nor starts the 10 s again, which count from the last frame.
/// The restart's number in its chain is kept whichever word came last.
#[tokio::test]
async fn the_two_notices_of_one_stop_do_not_extend_the_hold() -> Result<()> {
    for early_first in [true, false] {
        let directory = tempfile::tempdir()?;
        let (mut runtime, mut helper) = fixture(directory.path())?;
        logging(&mut runtime, directory.path());
        let stream = start_call(&mut runtime, &mut helper).await?;
        runtime.native_event(call_frame(&stream, 0, false)).await?;
        last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(11))?;
        let notices = [engine_stopped(&stream), engine_restarting(&stream, 1)];
        let order = if early_first { [0, 1] } else { [1, 0] };
        for index in order {
            runtime.native_event(notices[index].clone()).await?;
        }
        runtime.audio.note_loop_tick(0, Duration::from_millis(10));
        runtime.check_call_health().await?;
        assert!(
            !call_alive(&runtime),
            "a second notice extended the hold (early first: {early_first})"
        );
        let line = last_logged(directory.path(), "call_stopped_idle")?;
        assert_eq!(line["cause"], "audio_engine_restart_unfinished", "{line}");
        assert_eq!(line["stop_in_chain"], "1", "{line}");
    }
    Ok(())
}

/// When the decision after the early word is to cut (a device change under
/// voice processing), `capture_stopped` comes as it does without it, and the
/// call ends: the hold does not keep it.
#[tokio::test]
async fn capture_stopped_after_an_early_stop_ends_the_call() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime.native_event(engine_stopped(&stream)).await?;
    runtime
        .native_event(capture_stopped("audio_device_changed_voice_processing"))
        .await?;
    assert!(!call_alive(&runtime), "the hold kept a call the Mac cut");
    Ok(())
}

/// An early stop of a stream that is not the call's holds nothing: the call
/// with no frame for four seconds still stops `no_audio` at three.
#[tokio::test]
async fn another_streams_early_stop_does_not_hold_the_call() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut helper) = fixture(directory.path())?;
    logging(&mut runtime, directory.path());
    let stream = start_call(&mut runtime, &mut helper).await?;
    runtime.native_event(call_frame(&stream, 0, false)).await?;
    runtime
        .native_event(engine_stopped("stream-of-another-capture"))
        .await?;
    last_audio_at(&mut runtime, Instant::now() - Duration::from_secs(4))?;
    runtime.audio.note_loop_tick(0, Duration::from_millis(10));
    runtime.check_call_health().await?;
    assert!(!call_alive(&runtime));
    let line = last_logged(directory.path(), "call_stopped_idle")?;
    assert_eq!(line["cause"], "no_audio", "{line}");
    assert_eq!(line["limit_ms"], "3000", "{line}");
    Ok(())
}
