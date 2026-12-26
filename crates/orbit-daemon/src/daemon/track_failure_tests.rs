//! One track of a meeting that fails, or changes device under a voice note,
//! never cuts the other: the helper declares it with a `gap` and the daemon
//! keeps the recording. Native traffic is synthetic; no helper or device.

use super::*;
use crate::daemon::audio::tests::fixture;
use crate::daemon::turn::said;
use anyhow::Context;
use base64::{Engine, engine::general_purpose::STANDARD};
use orbit_core::notice::NoticeCode;
use orbit_core::{CapturePhase, Event};
use tokio::sync::mpsc;

fn frame(source: &str, stream: &str, sequence: u64, monotonic_ns: u64) -> Value {
    json!({"event":"audio", "source":source, "stream_id":stream,
        "sample_rate":8000, "channels":1, "frames":800, "sequence":sequence,
        "monotonic_ns":monotonic_ns,
        "pcm_s16le_base64":STANDARD.encode(vec![1; 1_600])})
}

fn gap(source: &str, stream: &str, reason: &str) -> Value {
    json!({"event":"gap", "source":source, "stream_id":stream, "reason":reason,
        "frames":0, "duration_unknown":true})
}

/// A meeting with the microphone and the system's audio, both acknowledged.
/// Returns (microphone stream, remote stream).
async fn two_track_meeting(
    runtime: &mut Runtime,
    receiver: &mut mpsc::Receiver<Value>,
) -> Result<(String, String)> {
    runtime
        .apply(Event::StartMeeting {
            id: "two-tracks".into(),
            title: "Reunión de prueba".into(),
            audio: orbit_core::protocol::MeetingAudio::System,
        })
        .await?;
    let mut microphone = None;
    let mut remote = None;
    while microphone.is_none() || remote.is_none() {
        let command = receiver.recv().await.context("audio_start absent")?;
        if command["command"] != "audio_start" {
            continue;
        }
        runtime
            .native_event(json!({"event":"response","id":command["id"],"ok":true,
                "result":{"stream_id":command["stream_id"]}}))
            .await?;
        let stream = command["stream_id"]
            .as_str()
            .context("stream absent")?
            .to_owned();
        if command["source"] == "remote_app" {
            remote = Some(stream);
        } else {
            microphone = Some(stream);
        }
    }
    Ok((
        microphone.context("microphone absent")?,
        remote.context("remote absent")?,
    ))
}

fn phase(runtime: &Runtime) -> Option<CapturePhase> {
    runtime
        .state
        .durable
        .capture
        .recording
        .as_ref()
        .map(|recording| recording.phase.clone())
}

/// The system's audio stream stopped and the helper started it again under
/// the same stream: its sequence starts over after the declared restart,
/// and the meeting goes on with both tracks.
#[tokio::test]
async fn a_restarted_system_audio_stream_continues_the_meeting() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    let (microphone, remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    for sequence in 0..3 {
        runtime
            .native_event(frame("remote_app", &remote, sequence, 1_000 + sequence))
            .await?;
        runtime
            .native_event(frame("mic_local", &microphone, sequence, 1_000 + sequence))
            .await?;
    }
    runtime
        .native_event(gap("remote_app", &remote, "system_audio_restarted"))
        .await?;
    runtime
        .native_event(frame("remote_app", &remote, 0, 5_000))
        .await?;
    runtime
        .native_event(frame("mic_local", &microphone, 3, 5_000))
        .await?;
    assert_eq!(phase(&runtime), Some(CapturePhase::Recording));
    assert!(!said::has(&runtime.state, NoticeCode::CaptureCut));
    Ok(())
}

/// The system's audio stopped for good: the helper declares that track
/// stopped, the meeting goes on with the microphone, and the person hears
/// which track stopped.
#[tokio::test]
async fn a_stopped_system_audio_track_leaves_the_microphone_recording() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    let (microphone, remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    runtime
        .native_event(frame("remote_app", &remote, 0, 1_000))
        .await?;
    runtime
        .native_event(frame("mic_local", &microphone, 0, 1_000))
        .await?;
    runtime
        .native_event(gap("remote_app", &remote, "track_stopped"))
        .await?;
    for sequence in 1..4 {
        runtime
            .native_event(frame("mic_local", &microphone, sequence, 1_000 + sequence))
            .await?;
    }
    assert_eq!(phase(&runtime), Some(CapturePhase::Recording));
    assert!(!said::has(&runtime.state, NoticeCode::CaptureCut));
    assert!(said::has(&runtime.state, NoticeCode::TrackStopped));
    assert!(said::mentions(&runtime.state, "remote_app"));
    Ok(())
}

/// The microphone stopped for good (its conversion failed): the system's
/// audio keeps recording and the person hears it was the microphone.
#[tokio::test]
async fn a_stopped_microphone_track_leaves_the_system_audio_recording() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    let (microphone, remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    runtime
        .native_event(gap("mic_local", &microphone, "track_stopped"))
        .await?;
    for sequence in 0..3 {
        runtime
            .native_event(frame("remote_app", &remote, sequence, 1_000 + sequence))
            .await?;
    }
    assert_eq!(phase(&runtime), Some(CapturePhase::Recording));
    assert!(said::has(&runtime.state, NoticeCode::TrackStopped));
    assert!(said::mentions(&runtime.state, "mic_local"));
    Ok(())
}

/// AirPods connect while the person dictates a voice note over a meeting:
/// the helper moves the microphone to the new device, the note is cancelled
/// and said so, and the meeting goes on.
#[tokio::test]
async fn a_device_change_under_a_voice_note_cancels_the_note_and_keeps_the_meeting() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    let (microphone, _remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    runtime
        .native_event(frame("mic_local", &microphone, 0, 1_000))
        .await?;
    runtime.apply(Event::VoiceStart).await?;
    assert!(
        runtime.state.durable.voice.voice_active,
        "the voice note started"
    );
    runtime
        .native_event(frame("mic_local", &microphone, 1, 2_000))
        .await?;
    runtime
        .native_event(gap("mic_local", &microphone, "audio_device_changed"))
        .await?;
    runtime
        .native_event(frame("mic_local", &microphone, 0, 9_000))
        .await?;
    assert!(
        !runtime.state.durable.voice.voice_active,
        "the voice note under the device change is cancelled"
    );
    assert!(said::has(
        &runtime.state,
        NoticeCode::VoiceNoteCancelledByAudioRoute
    ));
    assert_eq!(phase(&runtime), Some(CapturePhase::Recording));
    assert!(!said::has(&runtime.state, NoticeCode::CaptureCut));
    Ok(())
}

#[tokio::test]
async fn holes_and_bad_frames_leave_queued_audio_recording() -> Result<()> {
    for variant in ["sequence", "clock", "format", "channels", "malformed"] {
        let directory = tempfile::tempdir()?;
        let (mut runtime, mut receiver) = fixture(directory.path())?;
        runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory.path()));
        let (_, remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
        runtime
            .handle_native_event(frame("remote_app", &remote, 0, 100))
            .await;
        let mut changed = frame("remote_app", &remote, 8, 200);
        match variant {
            "clock" => {
                runtime
                    .handle_native_event(gap("remote_app", &remote, "audio_ring_overflow"))
                    .await;
                changed["monotonic_ns"] = json!(1);
            }
            "format" => changed["sample_rate"] = json!(16000),
            "channels" => {
                changed["channels"] = json!(2);
                changed["pcm_s16le_base64"] = json!(STANDARD.encode(vec![1; 3_200]));
            }
            "malformed" => changed["pcm_s16le_base64"] = json!("!"),
            _ => {}
        }
        runtime.handle_native_event(changed).await;
        for seq in 9..15 {
            runtime
                .handle_native_event(frame("remote_app", &remote, seq, 300 + seq))
                .await;
        }
        assert_eq!(phase(&runtime), Some(CapturePhase::Recording), "{variant}");
        let recording = runtime
            .state
            .durable
            .capture
            .recording
            .as_ref()
            .context("recording")?;
        assert!(recording.gaps > 0, "{variant}");
        assert!(
            recording
                .tracks
                .iter()
                .any(|track| track.name == "remote_app" && track.gaps > 0),
            "{variant}"
        );
        assert!(
            !said::has(&runtime.state, NoticeCode::CaptureCut),
            "{variant}"
        );
        let log = std::fs::read_to_string(directory.path().join("logs/daemon.log"))?;
        assert!(!log.contains("stop_contained"), "{variant}: {log}");
    }
    Ok(())
}

#[tokio::test]
async fn the_capture_task_drops_a_bad_burst_once_and_serves_the_queued_frames() -> Result<()> {
    use crate::daemon::capture_lane::test_support;
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory.path()));
    let (_, remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    runtime.settle_capture_lane().await;
    let (mut task, bridge) = test_support::spawn_task(&runtime)?;
    for seq in 1..=8 {
        let mut event = frame("remote_app", &remote, seq, seq * 100);
        if (2..=4).contains(&seq) {
            event["pcm_s16le_base64"] = json!("!");
        }
        bridge.send(test_support::frame(seq, event)).await?;
    }
    runtime.capture_barrier(Some(8)).await;
    runtime.serve_forwarded(None).await;
    task.stop();
    assert_eq!(phase(&runtime), Some(CapturePhase::Recording));
    let recording = runtime
        .state
        .durable
        .capture
        .recording
        .as_ref()
        .context("recording")?;
    assert_eq!(recording.gaps, 3);
    assert!(!said::has(&runtime.state, NoticeCode::CaptureCut));
    let log = std::fs::read_to_string(directory.path().join("logs/daemon.log"))?;
    assert_eq!(log.matches("audio_frames_dropped").count(), 1, "{log}");
    assert!(log.contains("\"count\":\"3\""), "{log}");
    assert!(!log.contains("stop_contained"), "{log}");
    Ok(())
}

/// The first damaged frame seals the valid audio before it. The writer's
/// receipt for that tail lands while damaged frames keep coming: it is not
/// their recovery, and the burst is still one diagnostic with its whole count.
#[tokio::test]
async fn the_receipt_of_the_audio_before_a_bad_burst_does_not_split_its_count() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory.path()));
    let (_, remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    for seq in 1..=5 {
        let mut event = frame("remote_app", &remote, seq, seq * 100);
        if (2..=4).contains(&seq) {
            event["pcm_s16le_base64"] = json!("!");
        }
        runtime.handle_native_event(event).await;
        // The writer has finished every seal it was handed.
        runtime.store_actor.run(|_| Ok(())).await?;
    }
    let log = std::fs::read_to_string(directory.path().join("logs/daemon.log"))?;
    assert_eq!(log.matches("audio_frames_dropped").count(), 1, "{log}");
    assert!(log.contains("\"count\":\"3\""), "{log}");
    Ok(())
}

#[tokio::test]
async fn a_repeating_seal_refusal_is_one_counted_diagnostic_and_never_cuts() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory.path()));
    let (_, remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    let destination = runtime
        .paths
        .store
        .join("chunks/two-tracks-remote_app-0.orbit");
    std::fs::create_dir(&destination)?;
    for seq in 0..20 {
        runtime
            .handle_native_event(frame("remote_app", &remote, seq, seq * 100))
            .await;
    }
    assert_eq!(phase(&runtime), Some(CapturePhase::Recording));
    assert!(!said::has(&runtime.state, NoticeCode::CaptureCut));
    std::fs::remove_dir(&destination)?;
    runtime
        .command(orbit_core::protocol::Command::MeetingFinish)
        .await?;
    runtime.settle_capture_lane().await;
    let log = std::fs::read_to_string(directory.path().join("logs/daemon.log"))?;
    assert_eq!(log.matches("audio_frames_dropped").count(), 1, "{log}");
    assert!(!log.contains("stop_contained"), "{log}");
    Ok(())
}

/// The helper started the same microphone stream again after macOS stopped
/// its engine on the same devices (`audio_engine_restarted`): no device
/// changed, so nothing is cancelled and nothing is said about a route.
fn engine_restarted(stream: &str) -> Value {
    json!({"event":"gap", "source":"mic_local", "stream_id":stream,
        "reason":"audio_engine_restarted", "frames":0, "duration_ns":443_000_000_u64})
}

fn voice_pcm(runtime: &Runtime) -> Option<usize> {
    runtime
        .capture
        .buffer
        .voice
        .as_ref()
        .map(|voice| voice.pcm.len())
}

#[tokio::test]
async fn an_engine_restart_in_a_meeting_is_a_named_gap_and_keeps_the_voice_note() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory.path()));
    let (microphone, _remote) = two_track_meeting(&mut runtime, &mut receiver).await?;
    runtime
        .handle_native_event(frame("mic_local", &microphone, 0, 1_000))
        .await;
    runtime.apply(Event::VoiceStart).await?;
    runtime
        .handle_native_event(frame("mic_local", &microphone, 1, 2_000))
        .await;
    let before = voice_pcm(&runtime);
    runtime
        .handle_native_event(engine_restarted(&microphone))
        .await;
    // The restarted producer counts its sequence from 0 again.
    runtime
        .handle_native_event(frame("mic_local", &microphone, 0, 443_002_000))
        .await;
    assert!(
        runtime.state.durable.voice.voice_active,
        "the voice note over the meeting goes on across the hole"
    );
    assert_eq!(
        voice_pcm(&runtime),
        before.map(|bytes| bytes + 1_600),
        "the frame after the hole joins the note"
    );
    assert!(!said::has(
        &runtime.state,
        NoticeCode::VoiceNoteCancelledByAudioRoute
    ));
    assert!(!said::has(&runtime.state, NoticeCode::AudioRouteRecovered));
    assert!(said::mentions(&runtime.state, "audio_engine_restarted"));
    assert_eq!(phase(&runtime), Some(CapturePhase::Recording));
    let recording = runtime
        .state
        .durable
        .capture
        .recording
        .as_ref()
        .context("recording")?;
    assert_eq!(recording.gaps, 1, "the hole is declared once");
    assert!(!said::has(&runtime.state, NoticeCode::CaptureCut));
    let log = std::fs::read_to_string(directory.path().join("logs/daemon.log"))?;
    assert!(log.contains("audio_engine_restarted"), "{log}");
    assert!(!log.contains("audio_route_gap"), "{log}");
    assert!(!log.contains("audio_frames_dropped"), "{log}");
    Ok(())
}

#[tokio::test]
async fn an_engine_restart_in_a_voice_note_alone_keeps_the_note_and_drops_nothing() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory.path()));
    runtime
        .command(orbit_core::protocol::Command::VoiceStart)
        .await?;
    let stream = loop {
        let command = receiver.recv().await.context("audio_start absent")?;
        if command["command"] == "audio_start" {
            runtime
                .native_event(json!({"event":"response","id":command["id"],"ok":true,
                    "result":{"stream_id":command["stream_id"]}}))
                .await?;
            break command["stream_id"]
                .as_str()
                .context("stream absent")?
                .to_owned();
        }
    };
    runtime
        .handle_native_event(frame("mic_local", &stream, 0, 1_000))
        .await;
    runtime.handle_native_event(engine_restarted(&stream)).await;
    runtime
        .handle_native_event(frame("mic_local", &stream, 0, 443_001_000))
        .await;
    assert!(runtime.state.durable.voice.voice_active, "the note goes on");
    assert_eq!(
        voice_pcm(&runtime),
        Some(3_200),
        "both frames are in the note"
    );
    assert!(!said::has(
        &runtime.state,
        NoticeCode::VoiceNoteCancelledByAudioRoute
    ));
    let log = std::fs::read_to_string(directory.path().join("logs/daemon.log"))?;
    assert!(log.contains("audio_engine_restarted"), "{log}");
    assert!(!log.contains("audio_frames_dropped"), "{log}");
    Ok(())
}

#[tokio::test]
async fn an_engine_restart_in_a_call_keeps_the_call_and_drops_nothing() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (mut runtime, mut receiver) = fixture(directory.path())?;
    runtime.diagnostics = Some(crate::diagnostics::DiagnosticLog::in_root(directory.path()));
    let stream = crate::daemon::audio::tests::call::start_call(&mut runtime, &mut receiver).await?;
    let processed = |sequence: u64, monotonic_ns: u64| {
        let mut value = frame("mic_local", &stream, sequence, monotonic_ns);
        for (key, field) in [
            ("processing", json!("voice_processing")),
            ("processing_enabled", json!(true)),
            ("processing_bypassed", json!(false)),
            ("agc_enabled", json!(false)),
            ("playback_reference", json!("shared_engine")),
            ("pipeline_id", json!("synthetic-pipeline")),
            ("playback_active", json!(false)),
        ] {
            value[key] = field;
        }
        value
    };
    runtime.handle_native_event(processed(0, 1_000)).await;
    runtime.handle_native_event(engine_restarted(&stream)).await;
    // The same pipeline: the helper kept it across the restart.
    runtime.handle_native_event(processed(0, 443_001_000)).await;
    assert!(
        runtime.state.durable.voice.call.is_some(),
        "the call goes on"
    );
    assert!(!said::has(&runtime.state, NoticeCode::CaptureCut));
    let log = std::fs::read_to_string(directory.path().join("logs/daemon.log"))?;
    assert!(log.contains("audio_engine_restarted"), "{log}");
    assert!(
        !log.contains("audio_frames_dropped"),
        "neither the gap nor the frame after it is dropped: {log}"
    );
    Ok(())
}
