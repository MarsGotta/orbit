//! A voice note's upload to the hub (`voice_upload`): one job per note,
//! blocked with the hub's cause, and back in the queue only when the hub
//! had not known the note's message. Ids and audio are invented.
use orbit_store::{
    ChunkMetadata, Error, Job, JobState, QUEUE_KINDS, Store, VOICE_NOTE_UNKNOWN, voice_upload_id,
};
use serde_json::json;
use std::error::Error as StdError;

type TestResult = Result<(), Box<dyn StdError>>;
const KEY: [u8; 32] = [0x31; 32];

fn upload(message_id: &str) -> Job {
    Job {
        id: voice_upload_id(message_id),
        kind: "voice_upload".into(),
        payload: json!({"message_id": message_id, "chunk_id": format!("{message_id}-mic_local-0")}),
        state: JobState::Queued,
        created_at: 1,
    }
}

#[test]
fn a_voice_upload_is_queue_work_with_one_id_per_note() -> TestResult {
    assert!(QUEUE_KINDS.contains(&"voice_upload"));
    assert_eq!(voice_upload_id("nota-1"), "voice-upload-nota-1");
    let directory = tempfile::tempdir()?;
    let mut store = Store::open(directory.path(), KEY)?;
    store.enqueue_job(&upload("nota-1"))?;
    // The same note again is the same job, not a second one.
    store.enqueue_job(&upload("nota-1"))?;
    assert_eq!(store.pending_job_count()?, 1);
    assert_eq!(
        store.pending_jobs_of_kind("voice_upload", None, 10)?.len(),
        1
    );
    Ok(())
}

#[test]
fn only_a_note_unknown_to_the_hub_goes_back_to_the_queue() -> TestResult {
    let directory = tempfile::tempdir()?;
    let mut store = Store::open(directory.path(), KEY)?;
    for (note, cause) in [
        ("desconocida", VOICE_NOTE_UNKNOWN),
        ("en-conflicto", "voice_note_conflict"),
        ("revocada", "revoked"),
    ] {
        store.enqueue_job(&upload(note))?;
        store.block_voice_upload(&voice_upload_id(note), cause)?;
        let job = store.get_job(&voice_upload_id(note))?.ok_or("gone")?;
        assert_eq!(job.state, JobState::Blocked);
        assert_eq!(job.payload["blocked"], cause);
    }
    assert!(store.requeue_voice_upload(&voice_upload_id("desconocida"))?);
    let job = store
        .get_job(&voice_upload_id("desconocida"))?
        .ok_or("gone")?;
    assert_eq!(job.state, JobState::Queued);
    assert!(job.payload.get("blocked").is_none());
    for note in ["en-conflicto", "revocada"] {
        assert!(!store.requeue_voice_upload(&voice_upload_id(note))?);
        let job = store.get_job(&voice_upload_id(note))?.ok_or("gone")?;
        assert_eq!(job.state, JobState::Blocked, "{note}");
    }
    // A queued or finished upload is left as it is.
    store.enqueue_job(&upload("enviada"))?;
    store.update_job(&voice_upload_id("enviada"), JobState::Succeeded)?;
    assert!(!store.requeue_voice_upload(&voice_upload_id("enviada"))?);
    assert!(!store.requeue_voice_upload(&voice_upload_id("desconocida"))?);
    // Never another kind of job.
    store.enqueue_job(&Job {
        id: "otra-cosa".into(),
        kind: "chunk_upload".into(),
        payload: json!({}),
        state: JobState::Blocked,
        created_at: 1,
    })?;
    assert!(matches!(
        store.requeue_voice_upload("otra-cosa"),
        Err(Error::Invalid(_))
    ));
    Ok(())
}

#[test]
fn discarding_a_note_takes_its_upload_with_it() -> TestResult {
    let directory = tempfile::tempdir()?;
    let mut store = Store::open(directory.path(), KEY)?;
    store.enqueue_job(&Job {
        id: "recording-descartada".into(),
        kind: "recording_manifest".into(),
        payload: json!({"recording_id": "descartada", "recording_kind": "voice_turn",
            "upload_allowed": false, "message_id": "descartada"}),
        state: JobState::Succeeded,
        created_at: 1,
    })?;
    store.seal_chunk(
        &ChunkMetadata {
            id: "descartada-mic_local-0".into(),
            recording_id: "descartada".into(),
            track: "mic_local".into(),
            capture_epoch_id: None,
            sequence: 0,
            sample_rate: 16_000,
            channels: 1,
            frames: 16,
            monotonic_ns: 0,
            first_sample: 0,
            started_at_ms: 1,
        },
        b"synthetic wav",
    )?;
    store.enqueue_job(&upload("descartada"))?;
    store.block_voice_upload(&voice_upload_id("descartada"), VOICE_NOTE_UNKNOWN)?;
    assert_eq!(store.discard_voice_note("descartada")?, 1);
    assert!(store.get_job(&voice_upload_id("descartada"))?.is_none());
    Ok(())
}
