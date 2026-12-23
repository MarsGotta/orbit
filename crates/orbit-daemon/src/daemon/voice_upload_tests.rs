//! A voice note's audio goes to the hub once the hub keeps its message, and
//! the notes this Mac already kept go once per start. Every hub here is the
//! synthetic one of `voice_fake_hub`; ids and audio are invented.
use super::voice_fake_hub::{self as fake, Answer};
use super::*;
use crate::daemon::audio::tests::{fixture, take_helper_command};
use orbit_core::protocol::Command;
use orbit_store::{ChunkMetadata, Job, JobState};
use tokio::sync::mpsc;

const SESSION: &str = "5f0c1a3e-9d2b-4c1e-8f3a-000000000001";
const DEADLINE: Duration = Duration::from_secs(20);

/// A runtime paired with the synthetic hub, whose work comes back to the test.
pub(super) struct Mac {
    pub(super) runtime: Runtime,
    pub(super) work: mpsc::Receiver<WorkResult>,
    pub(super) hub: fake::Shared,
    pub(super) helper: mpsc::Receiver<Value>,
}

pub(super) async fn mac_with_hub(
    directory: &std::path::Path,
    hub: Option<(String, fake::Shared)>,
) -> Result<Mac> {
    let (mut runtime, helper) = fixture(directory)?;
    let (url, hub) = match hub {
        Some(hub) => hub,
        None => fake::start().await?,
    };
    runtime.settings.hub_url = Some(url);
    runtime.settings.device_id = Some("mac-de-prueba-a".into());
    runtime.link.token = Some("synthetic-not-a-credential".into());
    let (sender, work) = mpsc::channel(64);
    runtime.work_events = sender;
    Ok(Mac {
        runtime,
        work,
        hub,
        helper,
    })
}

/// An invented WAV for the note `id`: bytes of its own, so the hub's copy
/// can be told from any other.
pub(super) fn wav_of(id: &str) -> Vec<u8> {
    let mut wav = b"RIFF\x24\x00\x00\x00WAVEfmt ".to_vec();
    wav.extend_from_slice(id.as_bytes());
    wav
}

/// A voice note this Mac keeps as `persist_voice_turn` leaves it: its
/// manifest, its one sealed chunk, and that chunk's own upload cancelled.
pub(super) fn keep_voice_note(runtime: &mut Runtime, id: &str, state: &str) -> Result<()> {
    let chunk = format!("{id}-mic_local-0");
    runtime.fixture_store.enqueue_job(&Job {
        id: format!("recording-{id}"),
        kind: "recording_manifest".into(),
        payload: json!({"recording_id": id, "recording_kind": "voice_turn",
            "session_id": SESSION, "call_id": null, "message_id": id,
            "source_chunk_id": chunk, "upload_allowed": false, "voice_state": state,
            "capture_complete": state != "cancelled", "local_audio_receipt_required": true,
            "ended_at_ms": 1}),
        state: JobState::Succeeded,
        created_at: 1,
    })?;
    runtime.fixture_store.seal_chunk(
        &ChunkMetadata {
            capture_epoch_id: None,
            id: chunk.clone(),
            recording_id: id.into(),
            track: "mic_local".into(),
            sequence: 0,
            sample_rate: 16_000,
            channels: 1,
            frames: 1_600,
            monotonic_ns: 0,
            first_sample: 0,
            started_at_ms: 1,
        },
        &wav_of(id),
    )?;
    runtime
        .fixture_store
        .update_job(&format!("upload-{chunk}"), JobState::Cancelled)?;
    Ok(())
}

pub(super) fn upload_of(runtime: &Runtime, id: &str) -> Result<Option<Job>> {
    Ok(runtime.reader.get_job(&format!("voice-upload-{id}"))?)
}

/// The hub's `chat.session` for the request `id`: it keeps that message.
async fn message_kept(runtime: &mut Runtime, id: &str) -> Result<()> {
    runtime
        .hub_event(crate::hub::HubEvent::Frame(json!({
            "event": "chat.session", "id": id, "data": {"session_id": SESSION},
        })))
        .await
}

/// The loop's transfers run until the note's upload reaches `state`.
async fn upload_reaches(mac: &mut Mac, id: &str, state: JobState) -> Result<Job> {
    mac.runtime.schedule_upload().await?;
    tokio::time::timeout(DEADLINE, async {
        loop {
            if let Some(job) = upload_of(&mac.runtime, id)?
                && job.state == state
            {
                return Ok(job);
            }
            let work = mac.work.recv().await.context("the work channel closed")?;
            mac.runtime.work_event(work).await?;
        }
    })
    .await
    .with_context(|| format!("the upload of {id} never reached {state:?}"))?
}

/// The start pass ends (a page per turn of the transfers), and whatever it
/// started with it.
async fn pass_ends(mac: &mut Mac) -> Result<()> {
    for _ in 0..16 {
        if mac.runtime.transfers.voice.passed {
            break;
        }
        mac.runtime.schedule_upload().await?;
    }
    if !mac.runtime.transfers.voice.passed {
        bail!("the start pass never ended");
    }
    tokio::time::timeout(DEADLINE, async {
        while mac.runtime.transfers.worker.active().is_some() {
            let work = mac.work.recv().await.context("the work channel closed")?;
            mac.runtime.work_event(work).await?;
        }
        anyhow::Ok(())
    })
    .await
    .context("what the start pass started never ended")?
}

#[tokio::test]
async fn a_sent_note_uploads_its_exact_wav_with_its_sha256() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    pass_ends(&mut mac).await?;
    keep_voice_note(&mut mac.runtime, "nota-enviada", "submitted")?;
    assert!(upload_of(&mac.runtime, "nota-enviada")?.is_none());
    message_kept(&mut mac.runtime, "nota-enviada").await?;
    let queued = upload_of(&mac.runtime, "nota-enviada")?.context("not queued")?;
    assert_eq!(queued.kind, "voice_upload");
    assert_eq!(queued.state, JobState::Queued);
    upload_reaches(&mut mac, "nota-enviada", JobState::Succeeded).await?;
    let puts = fake::requests(&mac.hub, "PUT");
    assert_eq!(puts.len(), 1);
    assert_eq!(puts[0].path, "/v1/voice-notes/nota-enviada");
    assert_eq!(puts[0].body, wav_of("nota-enviada"));
    assert_eq!(puts[0].headers["content-type"], "audio/wav");
    assert_eq!(
        puts[0].headers["x-orbit-sha256"],
        orbit_core::wire::sha256(&wav_of("nota-enviada"))
    );
    // The copy on this Mac stays: it plays without the network.
    assert!(mac.runtime.stored_voice_note("nota-enviada")?.is_some());
    Ok(())
}

#[tokio::test]
async fn each_answer_of_the_hub_leaves_the_upload_as_it_says() -> Result<()> {
    for (answer, state, cause) in [
        (
            Answer::Refused(404, "voice_note_unknown"),
            JobState::Blocked,
            Some("voice_note_unknown"),
        ),
        (
            Answer::Refused(409, "voice_note_conflict"),
            JobState::Blocked,
            Some("voice_note_conflict"),
        ),
        (
            Answer::Refused(403, "revoked"),
            JobState::Blocked,
            Some("revoked"),
        ),
        (
            Answer::Refused(401, "unauthorized"),
            JobState::Blocked,
            Some("unauthorized"),
        ),
        (
            Answer::Refused(400, "invalid_audio"),
            JobState::Blocked,
            Some("invalid_audio"),
        ),
        (
            Answer::Refused(503, "hub_unavailable"),
            JobState::RetryWait,
            None,
        ),
        (Answer::Cut, JobState::RetryWait, None),
        (Answer::WithoutRoute, JobState::RetryWait, None),
    ] {
        let directory = tempfile::tempdir()?;
        let mut mac = mac_with_hub(directory.path(), None).await?;
        pass_ends(&mut mac).await?;
        fake::lock(&mac.hub).answer = answer.clone();
        keep_voice_note(&mut mac.runtime, "nota-a", "submitted")?;
        message_kept(&mut mac.runtime, "nota-a").await?;
        let job = upload_reaches(&mut mac, "nota-a", state).await?;
        assert_eq!(job.payload["blocked"].as_str(), cause, "{cause:?}");
        assert_eq!(fake::requests(&mac.hub, "PUT").len(), 1);
        // A hub without the route is asked again only at the next start.
        assert_eq!(
            mac.runtime.transfers.voice.route_missing,
            matches!(answer, Answer::WithoutRoute)
        );
    }
    Ok(())
}

#[tokio::test]
async fn a_hub_without_the_route_is_not_asked_again_until_the_next_start() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (url, hub) = fake::start().await?;
    let mut mac = mac_with_hub(directory.path(), Some((url.clone(), hub.clone()))).await?;
    pass_ends(&mut mac).await?;
    fake::lock(&hub).answer = Answer::WithoutRoute;
    keep_voice_note(&mut mac.runtime, "nota-b", "submitted")?;
    message_kept(&mut mac.runtime, "nota-b").await?;
    upload_reaches(&mut mac, "nota-b", JobState::RetryWait).await?;
    // The gate's backoff over, nothing more goes in this run.
    mac.runtime.transfers.retry_gate = Default::default();
    mac.runtime.schedule_upload().await?;
    assert!(mac.runtime.transfers.worker.active().is_none());
    assert_eq!(fake::requests(&hub, "PUT").len(), 1);
    drop(mac);
    // The hub is updated; the Mac starts again and sends it.
    fake::lock(&hub).answer = Answer::Contract;
    let mut mac = mac_with_hub(directory.path(), Some((url, hub.clone()))).await?;
    pass_ends(&mut mac).await?;
    upload_reaches(&mut mac, "nota-b", JobState::Succeeded).await?;
    assert_eq!(fake::requests(&hub, "PUT").len(), 2);
    Ok(())
}

#[tokio::test]
async fn a_note_unknown_to_the_hub_goes_again_when_its_message_arrives() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    // Kept on this Mac and not sent yet: the start pass queues it, and the
    // hub does not know it.
    keep_voice_note(&mut mac.runtime, "nota-esperando", "submitted")?;
    fake::lock(&mac.hub).answer = Answer::Refused(404, "voice_note_unknown");
    pass_ends(&mut mac).await?;
    upload_reaches(&mut mac, "nota-esperando", JobState::Blocked).await?;
    assert_eq!(mac.runtime.transfers.voice.pass_counts.queued, 1);
    // Another note's message changes nothing for it.
    message_kept(&mut mac.runtime, "otro-mensaje").await?;
    assert_eq!(
        upload_of(&mac.runtime, "nota-esperando")?
            .context("gone")?
            .state,
        JobState::Blocked
    );
    // It is sent: the hub keeps its message, and its audio follows.
    fake::lock(&mac.hub).answer = Answer::Contract;
    message_kept(&mut mac.runtime, "nota-esperando").await?;
    let job = upload_of(&mac.runtime, "nota-esperando")?.context("gone")?;
    assert_eq!(job.state, JobState::Queued);
    assert!(job.payload.get("blocked").is_none());
    mac.runtime.transfers.retry_gate = Default::default();
    upload_reaches(&mut mac, "nota-esperando", JobState::Succeeded).await?;
    assert_eq!(fake::requests(&mac.hub, "PUT").len(), 2);
    Ok(())
}

#[tokio::test]
async fn cancelled_discarded_and_unheard_notes_never_go() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    keep_voice_note(&mut mac.runtime, "nota-cancelada", "cancelled")?;
    keep_voice_note(&mut mac.runtime, "nota-descartada", "submitted")?;
    keep_voice_note(&mut mac.runtime, "nota-sin-voz", "submitted")?;
    // A discarded note and one in which nothing was heard leave this Mac
    // before anything else happens.
    mac.runtime.forget_voice_audio("nota-descartada").await?;
    mac.runtime
        .drop_unheard_voice_note("nota-sin-voz", "no_words")
        .await?;
    pass_ends(&mut mac).await?;
    for id in ["nota-cancelada", "nota-descartada", "nota-sin-voz"] {
        message_kept(&mut mac.runtime, id).await?;
        assert!(upload_of(&mac.runtime, id)?.is_none(), "{id}");
    }
    mac.runtime.schedule_upload().await?;
    assert!(mac.runtime.transfers.worker.active().is_none());
    assert!(fake::requests(&mac.hub, "PUT").is_empty());
    Ok(())
}

#[tokio::test]
async fn discarding_a_note_cancels_its_pending_upload() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    pass_ends(&mut mac).await?;
    keep_voice_note(&mut mac.runtime, "nota-pendiente", "submitted")?;
    fake::lock(&mac.hub).answer = Answer::Refused(404, "voice_note_unknown");
    message_kept(&mut mac.runtime, "nota-pendiente").await?;
    assert!(upload_of(&mac.runtime, "nota-pendiente")?.is_some());
    mac.runtime.forget_voice_audio("nota-pendiente").await?;
    assert!(upload_of(&mac.runtime, "nota-pendiente")?.is_none());
    mac.runtime.schedule_upload().await?;
    assert!(mac.runtime.transfers.worker.active().is_none());
    assert!(fake::requests(&mac.hub, "PUT").is_empty());
    Ok(())
}

#[tokio::test]
async fn the_start_pass_queues_each_kept_note_once_over_two_starts() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let (url, hub) = fake::start().await?;
    let mut mac = mac_with_hub(directory.path(), Some((url.clone(), hub.clone()))).await?;
    for id in ["vieja-1", "vieja-2", "vieja-3"] {
        keep_voice_note(&mut mac.runtime, id, "submitted")?;
    }
    keep_voice_note(&mut mac.runtime, "vieja-cancelada", "cancelled")?;
    pass_ends(&mut mac).await?;
    assert_eq!(mac.runtime.transfers.voice.pass_counts.queued, 3);
    for id in ["vieja-1", "vieja-2", "vieja-3"] {
        upload_reaches(&mut mac, id, JobState::Succeeded).await?;
    }
    drop(mac);
    let mut mac = mac_with_hub(directory.path(), Some((url, hub.clone()))).await?;
    pass_ends(&mut mac).await?;
    let counts = mac.runtime.transfers.voice.pass_counts;
    assert_eq!((counts.queued, counts.uploaded), (0, 3));
    mac.runtime.schedule_upload().await?;
    assert!(mac.runtime.transfers.worker.active().is_none());
    let mut sent = fake::requests(&hub, "PUT")
        .into_iter()
        .map(|request| request.path)
        .collect::<Vec<_>>();
    sent.sort();
    assert_eq!(
        sent,
        [
            "/v1/voice-notes/vieja-1",
            "/v1/voice-notes/vieja-2",
            "/v1/voice-notes/vieja-3"
        ]
    );
    Ok(())
}

#[tokio::test]
async fn nothing_goes_while_the_privacy_stop_holds_and_it_goes_after() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    pass_ends(&mut mac).await?;
    keep_voice_note(&mut mac.runtime, "nota-parada", "submitted")?;
    message_kept(&mut mac.runtime, "nota-parada").await?;
    mac.runtime.command(Command::PrivacyStop).await?;
    assert!(mac.runtime.state.privacy_stopped());
    // The helper confirms its latch and that nothing is left to drain.
    loop {
        let command = mac.helper.recv().await.context("privacy stop absent")?;
        if command["command"] == "privacy_stop" {
            mac.runtime
                .native_event(json!({"event":"response","id":command["id"],"ok":true,
                    "result":{"privacy_stopped":true,"drain_complete":true}}))
                .await?;
            break;
        }
    }
    mac.runtime.schedule_upload().await?;
    assert!(mac.runtime.transfers.worker.active().is_none());
    assert!(fake::requests(&mac.hub, "PUT").is_empty());
    assert_eq!(
        upload_of(&mac.runtime, "nota-parada")?
            .context("gone")?
            .state,
        JobState::Queued
    );
    // The stop is lifted on this Mac (the helper's `local_rearm`) and the
    // hub is back: it goes.
    mac.runtime.link.task = Some(tokio::spawn(std::future::pending::<Result<()>>()));
    mac.runtime
        .native_event(json!({"event": "local_rearm"}))
        .await?;
    assert!(!mac.runtime.state.privacy_stopped());
    crate::daemon::authority_fixture::set(
        &mut mac.runtime.state,
        "connection",
        json!(orbit_core::Connection::Online),
    );
    upload_reaches(&mut mac, "nota-parada", JobState::Succeeded).await?;
    assert_eq!(fake::requests(&mac.hub, "PUT").len(), 1);
    if let Some(task) = mac.runtime.link.task.take() {
        task.abort();
    }
    Ok(())
}

#[tokio::test]
async fn no_note_goes_while_a_meeting_records() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    pass_ends(&mut mac).await?;
    keep_voice_note(&mut mac.runtime, "nota-reunion", "submitted")?;
    message_kept(&mut mac.runtime, "nota-reunion").await?;
    mac.runtime
        .apply(Event::StartMeeting {
            id: "reunion-inventada".into(),
            title: "Reunión inventada".into(),
            audio: orbit_core::protocol::MeetingAudio::MicrophoneOnly,
        })
        .await?;
    let start = take_helper_command(&mut mac.helper, "audio_start")?;
    mac.runtime
        .handle_native_event(json!({"event":"response","id":start["id"],"ok":true,
            "result":{"stream_id":start["stream_id"]}}))
        .await;
    assert!(mac.runtime.recording_active());
    mac.runtime.schedule_upload().await?;
    assert!(mac.runtime.transfers.worker.active().is_none());
    assert!(fake::requests(&mac.hub, "PUT").is_empty());
    Ok(())
}

#[tokio::test]
async fn a_message_that_arrives_during_its_upload_is_not_taken_for_unknown() -> Result<()> {
    let directory = tempfile::tempdir()?;
    let mut mac = mac_with_hub(directory.path(), None).await?;
    keep_voice_note(&mut mac.runtime, "nota-cruzada", "submitted")?;
    // The pass queues it before it is sent; its upload asks the hub, which
    // answers once the message has arrived in between.
    let release = std::sync::Arc::new(tokio::sync::Notify::new());
    {
        let mut hub = fake::lock(&mac.hub);
        hub.answer = Answer::Refused(404, "voice_note_unknown");
        hub.hold = Some(release.clone());
    }
    let arrived = fake::lock(&mac.hub).arrived.clone();
    for _ in 0..16 {
        if mac.runtime.transfers.worker.active().is_some() {
            break;
        }
        mac.runtime.schedule_upload().await?;
    }
    tokio::time::timeout(DEADLINE, arrived.notified())
        .await
        .context("the upload never asked the hub")?;
    assert!(mac.runtime.transfers.worker.active().is_some());
    message_kept(&mut mac.runtime, "nota-cruzada").await?;
    release.notify_one();
    let job = upload_reaches(&mut mac, "nota-cruzada", JobState::RetryWait).await?;
    assert!(job.payload.get("blocked").is_none());
    Ok(())
}
