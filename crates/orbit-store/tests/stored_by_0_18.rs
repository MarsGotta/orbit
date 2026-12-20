//! A store written by Orbit 0.18.0 (rusqlite 0.40.2 with its bundled SQLite,
//! chacha20poly1305 0.10.1) still opens and reads back. A Mac upgrading Orbit
//! keeps this database and these sealed chunks, so a dependency that changes
//! how either is read must keep this test green.
//!
//! `tests/fixtures/store-0.18.0` was written once by `Store::open` at the
//! 0.18.0 tag with the values below and key `[0x5a; 32]`; the database is
//! named `database.fixture` because the repository ignores `*.sqlite*`.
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
