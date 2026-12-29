//! A store written by Orbit 0.18.0 (rusqlite 0.40.2 with its bundled SQLite,
//! chacha20poly1305 0.10.1) still opens and reads back. A Mac upgrading Orbit
//! keeps this database and these sealed chunks, so a dependency that changes
//! how either is read must keep this test green.
//!
//! `tests/fixtures/store-0.18.0` was written once by `Store::open` at the
//! 0.18.0 tag with the values below and key `[0x5a; 32]`; the database is
//! named `database.fixture` because the repository ignores `*.sqlite*`.
use orbit_core::DurableState;
use orbit_store::{JobState, Store};
use serde_json::{Value, json};
use std::{error::Error, fs, os::unix::fs::PermissionsExt, path::Path};

type TestResult = Result<(), Box<dyn Error>>;
const KEY: [u8; 32] = [0x5a; 32];
const FIXTURE: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/store-0.18.0");

/// The store as the Mac keeps it: private to its user, as a checkout's
/// copy is not.
fn copy_of_fixture(directory: &Path) -> TestResult {
    let fixture = Path::new(FIXTURE);
    for (from, to, mode) in [
        ("database.fixture", "orbit.sqlite3", 0o600),
        (
            "chunks/fixture-chunk.orbit",
            "chunks/fixture-chunk.orbit",
            0o600,
        ),
    ] {
        fs::create_dir_all(directory.join("chunks"))?;
        fs::copy(fixture.join(from), directory.join(to))?;
        fs::set_permissions(directory.join(to), fs::Permissions::from_mode(mode))?;
    }
    fs::set_permissions(directory.join("chunks"), fs::Permissions::from_mode(0o700))?;
    fs::set_permissions(directory, fs::Permissions::from_mode(0o700))?;
    Ok(())
}

fn assert_reads_what_0_18_wrote(
    snapshot: Option<Value>,
    job: Option<orbit_store::Job>,
    chunk: Vec<u8>,
) -> TestResult {
    assert_eq!(
        snapshot,
        Some(json!({
            "revision": 7,
            "privacy_stopped": false,
            "title": "Revisión del plan de Lyra ✶"
        }))
    );
    let job = job.ok_or("the 0.18.0 job is missing")?;
    assert_eq!(job.kind, "synthetic");
    assert_eq!(job.state, JobState::Queued);
    assert_eq!(job.created_at, 1_766_000_000_000);
    assert_eq!(job.payload, json!({"text": "Nota inventada para Vega 🪐"}));
    assert_eq!(chunk, b"\x01\x02\x03\x04\x05\x06\x07\x08");
    Ok(())
}

#[test]
fn the_writer_opens_a_store_written_by_0_18_and_reads_it_back() -> TestResult {
    let directory = tempfile::tempdir()?;
    copy_of_fixture(directory.path())?;
    let mut store = Store::open(directory.path(), KEY)?;
    assert_reads_what_0_18_wrote(
        store.load_snapshot()?,
        store.get_job("fixture-job")?,
        store.read_chunk("fixture-chunk")?,
    )?;
    // What this version writes beside the old rows reads back after reopening.
    store.save_snapshot(&json!({"revision": 8}))?;
    drop(store);
    let store = Store::open(directory.path(), KEY)?;
    assert_eq!(
        store.load_snapshot::<Value>()?,
        Some(json!({"revision": 8}))
    );
    assert_eq!(
        store.read_chunk("fixture-chunk")?,
        b"\x01\x02\x03\x04\x05\x06\x07\x08"
    );
    Ok(())
}

#[test]
fn the_reader_opens_a_store_written_by_0_18_and_reads_it_back() -> TestResult {
    let directory = tempfile::tempdir()?;
    copy_of_fixture(directory.path())?;
    let reader = Store::open_reader(directory.path(), KEY)?;
    assert_reads_what_0_18_wrote(
        reader.load_snapshot()?,
        reader.get_job("fixture-job")?,
        reader.read_chunk("fixture-chunk")?,
    )
}

/// Fields 0.18.8 sent to its window that no later version has. Its saved state
/// held none of them, and one that does loads all the same: what is left over
/// is ignored, never a reason to refuse the state.
#[test]
fn a_state_saved_by_0_18_8_with_fields_since_removed_still_loads() -> TestResult {
    let mut saved = json!({
        "schema": 1, "generation": 9, "privacy_stopped": false,
        "connection": "online", "session_id": "ses-lyra", "active_request": "turn-1",
        "turn": {
            "user": {
                "id": "turn-1", "role": "user", "complete": true, "at_ms": 1_790_000_002_000_i64,
                "text": "¿Qué dijo Vega del plan de Lyra?"
            },
            "answer": {
                "id": "turn-1:assistant", "role": "assistant", "complete": false,
                "at_ms": 1_790_000_002_500_i64, "text": "Que se "
            }
        },
        "recording": {
            "id": "rec-lyra", "title": "Plan de Lyra", "started_at_ms": 1_790_000_001_000_i64,
            "ended_at_ms": null, "expires_at_ms": 1_790_014_401_000_i64,
            "application_pid": null, "audio": "system", "phase": "recording",
            "sealed_chunks": 3, "gaps": 0, "finalizing_since_ms": null
        },
        "voice_active": false, "call": null, "pending_approval": null,
        "capabilities": {
            "native_helper": true, "microphone": true, "screen_audio": true,
            "accessibility": false, "wake_word": false
        },
        "notice": null, "pending_jobs": 0
    });
    let expected: DurableState = serde_json::from_value(saved.clone())?;
    let receipt = json!([{"kind": "read", "label": "Leí una nota", "path": "notes/rec-lyra"}]);
    for (at, field, value) in [
        ("/turn/user", "receipts", json!([])),
        ("/turn/answer", "receipts", receipt),
        ("/recording", "ends_at_ms", json!(1_790_014_401_000_i64)),
        ("/recording", "limit_minutes", json!(240)),
        ("", "engine_tools", json!(["list_apps"])),
        ("", "engine_tools_error", json!("storage_failed")),
        (
            "",
            "agenda",
            json!([{"event_id": "evt-1", "people_label": "Vega y Ada"}]),
        ),
        (
            "",
            "transcription_settings",
            json!({"model": "mai", "key_configured": true}),
        ),
    ] {
        saved.pointer_mut(at).ok_or("the saved state lost a part")?[field] = value;
    }

    let directory = tempfile::tempdir()?;
    copy_of_fixture(directory.path())?;
    let mut store = Store::open(directory.path(), KEY)?;
    store.save_snapshot(&saved)?;
    drop(store);
    let store = Store::open(directory.path(), KEY)?;
    let loaded: DurableState = store
        .load_snapshot()?
        .ok_or("the state saved by 0.18.8 is missing")?;
    assert_eq!(loaded, expected);
    let recording = loaded.capture.recording.ok_or("the recording was lost")?;
    assert_eq!(recording.title, "Plan de Lyra");
    Ok(())
}
