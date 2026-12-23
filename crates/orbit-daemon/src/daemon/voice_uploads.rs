//! A voice note's audio goes to the hub once the hub keeps its message, so
//! any Mac can play it and a Mac that is wiped loses none. The `chat.session`
//! the hub sends for the note's request is that moment
//! (`TransfersHandle::voice_kept`); the notes this Mac already kept are queued once
//! per start (the pass, a page per turn on the writer). One upload at a time,
//! on the transfers' worker and retry gate, after a meeting's closure and
//! never while one records (`Runtime::schedule_upload`). The copy on this Mac
//! stays: it plays without the network and «Reintentar transcripción» reads
//! it.
use super::*;
use crate::daemon::store_actor::StoreActor;
use crate::daemon::voice_notes::voice_note_chunk;
use orbit_store::{Store, VOICE_NOTE_UNKNOWN, voice_upload_id};

/// What one start-pass turn reads: the store's own page ceiling, so the
/// writer is held for one page and not for every job this Mac ever kept.
const VOICE_PASS_PAGE: usize = orbit_store::MAX_PAGE_SIZE;

/// What became of one voice upload, as its job and the gate read it.
#[derive(Debug, PartialEq, Eq)]
enum VoiceUploadOutcome {
    /// The hub keeps this audio (also when it already had it).
    Stored,
    /// The hub refused it with this code: until its message arrives
    /// (`voice_note_unknown`) or for good (`voice_note_conflict`,
    /// `unauthorized` and `revoked` for a revoked Mac, `hash_mismatch`,
    /// `invalid_audio`…).
    Blocked(String),
    /// The network, a timeout or the hub's 5xx: after the gate's backoff.
    Retry,
    /// The hub has no room: after `HUB_FULL_RETRY`.
    HubFull,
    /// The hub has no such route (404 without a code, up to 0.18.3): again
    /// at the next start, never by itself before.
    RouteMissing,
    /// The note's audio left this Mac before it went: nothing to send.
    AudioGone,
}

/// Where the voice uploads write their log lines: the daemon's log, under
/// the op of the turn that runs them. Numbers and codes only.
pub(in crate::daemon) struct LogTo<'a> {
    diagnostics: Option<&'a crate::diagnostics::DiagnosticLog>,
    op: &'a orbit_core::notice::Op,
}

/// One upload's result as its worker brings it back.
pub(in crate::daemon) struct VoiceUploaded {
    pub(in crate::daemon) ticket: ticketed::WorkTicket,
    job_id: String,
    outcome: VoiceUploadOutcome,
}

impl<'a> LogTo<'a> {
    pub(in crate::daemon) fn new(
        diagnostics: Option<&'a crate::diagnostics::DiagnosticLog>,
        op: &'a orbit_core::notice::Op,
    ) -> Self {
        Self { diagnostics, op }
    }

    fn record(&self, event: &str, fields: &[(&str, &str)]) {
        if let Some(diagnostics) = self.diagnostics {
            let mut with_op = vec![("op", self.op.as_str())];
            with_op.extend_from_slice(fields);
            diagnostics.record(event, &with_op);
        }
    }
}

/// What an upload needs to start: the hub it goes to, under the op of the
/// turn that starts it, and where its audio and its outcome go.
pub(in crate::daemon) struct VoiceWorker {
    pub(in crate::daemon) hub: crate::hub_notes::NoteHub,
    pub(in crate::daemon) voice_audio: crate::daemon::reads::VoiceAudioReader,
    pub(in crate::daemon) events: tokio::sync::mpsc::Sender<WorkResult>,
    pub(in crate::daemon) generation: u64,
}

impl TransfersHandle {
    /// The hub keeps the message of the request `message_id` (its
    /// `chat.session` came: `runtime/send.py` sends it after the message's
    /// transaction). When that message is a voice note this Mac keeps, its
    /// upload is queued, or queued again if the hub had not known it. A
    /// failure to queue is logged: the next start's pass queues the note.
    pub(in crate::daemon) async fn voice_kept(
        &mut self,
        message_id: &str,
        store: &StoreActor,
        log: LogTo<'_>,
    ) {
        if let Some((flight, reached)) = self.voice.in_flight.as_mut()
            && flight == message_id
        {
            *reached = true;
        }
        let id = message_id.to_owned();
        let created_at = now();
        let queued = store
            .run(move |store| queue_voice_upload(store, &id, created_at))
            .await;
        if let Err(error) = queued {
            log.record(
                "voice_upload_queue_failed",
                &[("error", &error.to_string())],
            );
        }
    }

    /// One page of the start pass, while it has not ended in this run: the
    /// pass goes on from it at the next turn, or ends and says what it
    /// found, in numbers only.
    pub(in crate::daemon) async fn voice_pass_page(
        &mut self,
        store: &StoreActor,
        log: LogTo<'_>,
    ) -> Result<()> {
        if self.voice.passed {
            return Ok(());
        }
        let after = self.voice.pass_cursor.clone();
        let created_at = now();
        let (next, counts) = store
            .run(move |store| queue_stored_voice_notes(store, after.as_deref(), created_at))
            .await?;
        self.voice.pass_counts.add(counts);
        self.voice.pass_cursor.clone_from(&next);
        if next.is_some() {
            return Ok(());
        }
        self.voice.passed = true;
        let counts = self.voice.pass_counts;
        log.record(
            "voice_upload_pass",
            &[
                ("queued", &counts.queued.to_string()),
                ("uploaded", &counts.uploaded.to_string()),
                ("unknown", &counts.unknown.to_string()),
                ("failed", &counts.failed.to_string()),
                ("waiting", &counts.waiting.to_string()),
            ],
        );
        Ok(())
    }

    /// The next voice note's upload on the transfers' worker, once the pass
    /// has ended and while the hub has the route. Says whether one started.
    /// The caller has checked the stop, the link, the worker and the gate.
    pub(in crate::daemon) fn start_voice_upload(
        &mut self,
        reader: &crate::daemon::timed_reader::TimedReader,
        worker: VoiceWorker,
    ) -> Result<bool> {
        if !self.voice.passed || self.voice.route_missing {
            return Ok(false);
        }
        let Some(job) = reader.pending_jobs_of_kind("voice_upload", None, 1)?.pop() else {
            return Ok(false);
        };
        let message_id = job.payload["message_id"]
            .as_str()
            .context("Voice upload has no message")?
            .to_owned();
        let chunk_id = job.payload["chunk_id"]
            .as_str()
            .context("Voice upload has no audio")?
            .to_owned();
        let VoiceWorker {
            hub,
            voice_audio,
            events,
            generation,
        } = worker;
        let job_id = job.id;
        self.voice.in_flight = Some((message_id.clone(), false));
        self.worker
            .start_logical(generation, hub.op.clone(), (), move |ticket| {
                tokio::spawn(async move {
                    let outcome = match read_voice_note(voice_audio, chunk_id).await {
                        Ok(wav) => {
                            let sent = crate::hub::put_voice_note(
                                &hub.base,
                                &hub.token,
                                &message_id,
                                wav,
                                ticket.op(),
                            )
                            .await;
                            voice_upload_outcome(&sent)
                        }
                        Err(outcome) => outcome,
                    };
                    crate::daemon::deliver_work(
                        &events,
                        WorkResult::Store(crate::daemon::StoreWork::VoiceUploaded(VoiceUploaded {
                            ticket,
                            job_id,
                            outcome,
                        })),
                    )
                    .await;
                })
            })
            .context("Could not reserve the voice note's upload")?;
        Ok(true)
    }

    /// One upload's outcome: its job and the shared gate. Says whether the
    /// next transfer may go at once. A result of an earlier generation, or
    /// one that comes after the privacy stop, changes nothing: the job is
    /// asked again once the stop is lifted. `state` is the daemon's
    /// generation and whether its privacy stop holds.
    pub(in crate::daemon) async fn voice_uploaded(
        &mut self,
        upload: VoiceUploaded,
        (generation, privacy_stopped): (u64, bool),
        store: &StoreActor,
        log: LogTo<'_>,
    ) -> bool {
        let VoiceUploaded {
            ticket,
            job_id,
            outcome,
        } = upload;
        match self.worker.settle(&ticket, generation) {
            ticketed::Settlement::Current(()) if !privacy_stopped => {}
            ticketed::Settlement::Current(()) | ticketed::Settlement::Foreign => return false,
            ticketed::Settlement::Expired {
                started_generation,
                current_generation,
            } => {
                log.record(
                    "work_result_expired",
                    &[
                        ("work", "voice_upload"),
                        ("cause", "generation_changed"),
                        ("started_generation", &started_generation.to_string()),
                        ("current_generation", &current_generation.to_string()),
                    ],
                );
                return false;
            }
        }
        let clock = std::time::Instant::now();
        let reached = self
            .voice
            .in_flight
            .take()
            .is_some_and(|(_, reached)| reached);
        let answered = !matches!(
            outcome,
            VoiceUploadOutcome::Retry | VoiceUploadOutcome::HubFull
        );
        self.retry_gate.finish(answered, clock);
        let (state, cause) = match &outcome {
            VoiceUploadOutcome::Stored => (JobState::Succeeded, None),
            // The message reached the hub while this upload was asking: it
            // was not there then, it is now.
            VoiceUploadOutcome::Blocked(code) if code == VOICE_NOTE_UNKNOWN && reached => {
                (JobState::RetryWait, None)
            }
            VoiceUploadOutcome::Blocked(code) => (JobState::Blocked, Some(code.clone())),
            VoiceUploadOutcome::Retry => (JobState::RetryWait, None),
            VoiceUploadOutcome::HubFull => {
                self.retry_gate
                    .hold(super::upload_outcome::HUB_FULL_RETRY, clock);
                (JobState::RetryWait, None)
            }
            VoiceUploadOutcome::RouteMissing => {
                self.voice.route_missing = true;
                (JobState::RetryWait, None)
            }
            VoiceUploadOutcome::AudioGone => (JobState::Cancelled, None),
        };
        let written = store
            .run(move |store| settle_voice_upload(store, &job_id, state, cause.as_deref()))
            .await;
        if let Err(error) = written {
            log.record(
                "voice_upload_settle_failed",
                &[("error", &error.to_string())],
            );
        }
        log.record("voice_upload", &[("outcome", outcome.name())]);
        outcome == VoiceUploadOutcome::Stored
    }
}

impl VoiceUploadOutcome {
    /// For the log: the kind of outcome and the hub's code, never content.
    fn name(&self) -> &str {
        match self {
            Self::Stored => "stored",
            Self::Blocked(code) => code,
            Self::Retry => "retry",
            Self::HubFull => "hub_full",
            Self::RouteMissing => "route_missing",
            Self::AudioGone => "audio_gone",
        }
    }
}

/// What the hub's answer to an upload means for its job.
fn voice_upload_outcome(sent: &Result<()>) -> VoiceUploadOutcome {
    let Err(error) = sent else {
        return VoiceUploadOutcome::Stored;
    };
    if error.is::<crate::retry::OutOfSpace>() {
        return VoiceUploadOutcome::HubFull;
    }
    let Some(crate::retry::Refused(status)) = error.downcast_ref::<crate::retry::Refused>() else {
        return VoiceUploadOutcome::Retry;
    };
    let code = error
        .downcast_ref::<crate::retry::HubCode>()
        .map(|code| code.0.clone());
    match (*status, code) {
        (404, None) => VoiceUploadOutcome::RouteMissing,
        (_, Some(code)) => VoiceUploadOutcome::Blocked(code),
        (status, None) => VoiceUploadOutcome::Blocked(format!("http_{status}")),
    }
}

/// The note's WAV, read off the loop and off the writer, or what its upload
/// becomes without it: nothing to send once this Mac no longer has it,
/// blocked when its file no longer authenticates (sending it again would
/// fail the same way and hold every later note), and tried again after a
/// passing storage error.
async fn read_voice_note(
    reader: crate::daemon::reads::VoiceAudioReader,
    chunk_id: String,
) -> Result<Vec<u8>, VoiceUploadOutcome> {
    let read = tokio::task::spawn_blocking(move || {
        reader
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .read_chunk(&chunk_id)
    })
    .await;
    use orbit_store::Error;
    let error = match read {
        Ok(Ok(wav)) => return Ok(wav),
        Ok(Err(error)) => error,
        // The reading thread ended without an answer.
        Err(_) => return Err(VoiceUploadOutcome::Retry),
    };
    Err(match error {
        Error::NotFound => VoiceUploadOutcome::AudioGone,
        Error::Io(_) | Error::Database(_) | Error::Random => VoiceUploadOutcome::Retry,
        Error::Serialization
        | Error::Authentication
        | Error::TooLarge { .. }
        | Error::CountOutOfRange { .. }
        | Error::NoteCommand(_)
        | Error::Invalid(_)
        | Error::Conflict
        | Error::JobTransition
        | Error::SchemaVersion { .. }
        | Error::SqliteVersion
        | Error::UnsafePath
        | Error::CorruptChunk => VoiceUploadOutcome::Blocked("voice_note_audio_unreadable".into()),
    })
}

fn settle_voice_upload(
    store: &mut Store,
    id: &str,
    state: JobState,
    cause: Option<&str>,
) -> Result<()> {
    match cause {
        Some(cause) => store.block_voice_upload(id, cause)?,
        None => store.update_job(id, state)?,
    }
    Ok(())
}

/// The chunk of a voice note this Mac keeps and may upload: a voice turn's
/// manifest that was not cancelled, and its one mono chunk. Discarded notes
/// and notes in which nothing was heard have neither any more.
fn kept_voice_note(store: &Store, manifest: &Job) -> Result<Option<(String, String)>> {
    let payload = &manifest.payload;
    if manifest.kind != "recording_manifest"
        || payload["recording_kind"] != "voice_turn"
        || payload["voice_state"] == "cancelled"
    {
        return Ok(None);
    }
    let (Some(message_id), Some(recording_id)) = (
        payload["message_id"].as_str(),
        payload["recording_id"].as_str(),
    ) else {
        return Ok(None);
    };
    Ok(voice_note_chunk(store.list_chunks(recording_id, None, 2)?)
        .map(|chunk| (message_id.to_owned(), chunk.metadata.id)))
}

fn new_voice_upload(message_id: &str, chunk_id: &str, created_at: i64) -> Job {
    Job {
        id: voice_upload_id(message_id),
        kind: orbit_store::QueueKind::VoiceUpload.into(),
        payload: json!({"message_id": message_id, "chunk_id": chunk_id}),
        state: JobState::Queued,
        created_at,
    }
}

/// The note `message_id`'s upload, queued once, or again if the hub had
/// not known its message.
fn queue_voice_upload(store: &mut Store, message_id: &str, created_at: i64) -> Result<()> {
    let Some(manifest) = store.get_job(&format!("recording-{message_id}"))? else {
        return Ok(());
    };
    let Some((message_id, chunk_id)) = kept_voice_note(store, &manifest)? else {
        return Ok(());
    };
    let id = voice_upload_id(&message_id);
    if store.get_job(&id)?.is_some() {
        store.requeue_voice_upload(&id)?;
    } else {
        store.enqueue_job(&new_voice_upload(&message_id, &chunk_id, created_at))?;
    }
    Ok(())
}

/// One page of the start pass: each note this Mac keeps with no upload
/// gets one, and the others are counted by their upload's state. Returns
/// where the pass goes on (`None` at the end) and what the page counted.
fn queue_stored_voice_notes(
    store: &mut Store,
    after: Option<&str>,
    created_at: i64,
) -> Result<(Option<String>, VoicePassCounts)> {
    let page = store.list_jobs_after(after, VOICE_PASS_PAGE)?;
    let next = page.last().map(|job| job.id.clone());
    let mut counts = VoicePassCounts::default();
    for manifest in &page {
        let Some((message_id, chunk_id)) = kept_voice_note(store, manifest)? else {
            continue;
        };
        match store.get_job(&voice_upload_id(&message_id))? {
            Some(upload) => counts.count(&upload),
            None => {
                store.enqueue_job(&new_voice_upload(&message_id, &chunk_id, created_at))?;
                counts.queued += 1;
            }
        }
    }
    Ok((next, counts))
}
