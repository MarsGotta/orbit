//! The loop's transfers: a recording's closure, a voice note's audio
//! (`voice_uploads`) and the cleanup of audio the hub confirmed. A meeting's
//! chunks go up from the capture task (`capture_lane`), which a held loop
//! cannot hold; all share the retry gate, and chunks and closures the rule
//! that settles a transfer (`upload_outcome`).
use super::upload_outcome::{HUB_FULL_RETRY, Settlement, prune_uploaded_audio, settle};
use super::*;

#[path = "voice_uploads.rs"]
mod voice;
use orbit_core::notice::{Notice, NoticeCode};
pub(super) use voice::{LogTo, VoiceUploaded};

/// The transfers' handle: the one durable transfer worker and what decides
/// when the next closure may go.
pub(super) struct TransfersHandle {
    /// The one durable transfer worker (upload or finalize). A second job
    /// waits for its turn; this is not a queue limit.
    pub(super) worker: ticketed::Ticketed<()>,
    pub(super) retry_gate: upload_outcome::SharedGate,
    pub(super) finalize_cursor: Option<String>,
    pub(super) finalize_ready: BTreeMap<String, bool>,
    pub(super) voice: VoiceUploads,
}

/// What this run knows of the voice notes' uploads (`voice_uploads`).
#[derive(Default)]
pub(super) struct VoiceUploads {
    /// The start pass has read every job: each note this Mac keeps has its
    /// upload job. Once per run.
    pub(super) passed: bool,
    /// The last job the pass read, where its next page begins.
    pub(super) pass_cursor: Option<String>,
    /// What the pass has counted so far.
    pub(super) pass_counts: VoicePassCounts,
    /// The hub has no voice-note route (up to 0.18.3): nothing more goes
    /// until the next start.
    pub(super) route_missing: bool,
    /// The note whose upload is in flight, and whether its message reached
    /// the hub meanwhile.
    pub(super) in_flight: Option<(String, bool)>,
}

/// The notes the start pass found, by their upload: queued by it, already
/// on the hub, refused because the hub did not have their message, refused
/// for good, and waiting for a retry.
#[derive(Default, Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct VoicePassCounts {
    pub(super) queued: u64,
    pub(super) uploaded: u64,
    pub(super) unknown: u64,
    pub(super) failed: u64,
    pub(super) waiting: u64,
}

impl VoicePassCounts {
    pub(super) fn add(&mut self, other: Self) {
        self.queued += other.queued;
        self.uploaded += other.uploaded;
        self.unknown += other.unknown;
        self.failed += other.failed;
        self.waiting += other.waiting;
    }

    /// A note that already had its upload, counted by its state.
    pub(super) fn count(&mut self, upload: &Job) {
        match upload.state {
            JobState::Succeeded => self.uploaded += 1,
            JobState::Blocked if upload.payload["blocked"] == orbit_store::VOICE_NOTE_UNKNOWN => {
                self.unknown += 1;
            }
            JobState::Blocked | JobState::Cancelled => self.failed += 1,
            JobState::Queued | JobState::Running | JobState::RetryWait | JobState::Unknown => {
                self.waiting += 1;
            }
        }
    }
}

impl Default for TransfersHandle {
    fn default() -> Self {
        Self {
            worker: ticketed::Ticketed::logical(),
            retry_gate: upload_outcome::SharedGate::default(),
            finalize_cursor: None,
            finalize_ready: BTreeMap::new(),
            voice: VoiceUploads::default(),
        }
    }
}

impl Runtime {
    pub(super) async fn schedule_upload(&mut self) -> Result<()> {
        if !self.state.privacy_stopped()
            && self.state.connection() != Connection::Online
            && self.transfers.worker.active().is_none()
        {
            self.schedule_chunk_cleanup()?;
        }
        // While seals are pending the recording may still get chunks: its
        // closure waits for them. The chunks themselves go up from the
        // capture task meanwhile, without the loop.
        if self.capture.seals_pending() {
            return Ok(());
        }
        self.queue_finalize().await?;
        if self.state.privacy_stopped()
            || self.state.connection() != Connection::Online
            || self.transfers.worker.active().is_some()
            || !self.transfers.retry_gate.ready(std::time::Instant::now())
        {
            return Ok(());
        }
        if self.schedule_finalize().await? {
            return Ok(());
        }
        // A voice note's audio waits for a meeting's closure, and never goes
        // while one records.
        if !self.recording_active()
            && let Some(hub) = self.note_hub()
        {
            let log = LogTo::new(self.diagnostics.as_ref(), &self.turn.op);
            self.transfers
                .voice_pass_page(&self.store_actor, log)
                .await?;
            let worker = voice::VoiceWorker {
                hub,
                voice_audio: self.voice_audio_reader.clone(),
                events: self.work_events.clone(),
                generation: self.state.generation(),
            };
            if self.transfers.start_voice_upload(&self.reader, worker)? {
                return Ok(());
            }
        }
        self.schedule_chunk_cleanup()
    }

    fn schedule_chunk_cleanup(&mut self) -> Result<()> {
        let Some(id) = self.reader.next_uploaded_chunk()? else {
            return Ok(());
        };
        let root = self.paths.root.clone();
        let cleanup = self.store_actor.begin_run(move |store| {
            prune_uploaded_audio(store, &id, &root);
            Ok(())
        })?;
        let events = self.work_events.clone();
        self.transfers
            .worker
            .start_logical(
                self.state.generation(),
                self.turn.op.clone(),
                (),
                move |ticket| {
                    tokio::spawn(async move {
                        let result = cleanup.wait().await;
                        crate::daemon::deliver_work(
                            &events,
                            WorkResult::Store(crate::daemon::StoreWork::ChunkPruned {
                                ticket,
                                result,
                            }),
                        )
                        .await;
                    })
                },
            )
            .context("Could not reserve deletion of confirmed audio")?;
        Ok(())
    }

    /// The transfer results the loop's worker carries back.
    pub(super) async fn store_work(&mut self, work: crate::daemon::StoreWork) -> Result<()> {
        use crate::daemon::StoreWork;
        match work {
            StoreWork::ChunkPruned { ticket, result } => {
                let settlement = self
                    .transfers
                    .worker
                    .settle(&ticket, self.state.generation());
                if self.settled_value("chunk_cleanup", settlement).is_some()
                    && let Err(error) = result
                {
                    self.log(
                        "uploaded_chunk_delete_failed",
                        &[("error", &error.to_string())],
                    );
                }
            }
            StoreWork::Uploaded {
                ticket,
                job_id,
                result,
            } => {
                let settlement = self
                    .transfers
                    .worker
                    .settle(&ticket, self.state.generation());
                if self.settled_value("upload", settlement).is_some()
                    && !self.state.privacy_stopped()
                {
                    self.on_work_uploaded(job_id, result).await?;
                }
            }
            StoreWork::UploadSettled {
                ticket,
                succeeded,
                error,
                notice,
                result,
            } => {
                let settlement = self
                    .transfers
                    .worker
                    .settle(&ticket, self.state.generation());
                if self
                    .settled_value("upload_settlement", settlement)
                    .is_some()
                    && !self.state.privacy_stopped()
                {
                    self.on_work_upload_settled(succeeded, error, notice, result)
                        .await?;
                }
            }
            StoreWork::VoiceUploaded(upload) => {
                let log = LogTo::new(self.diagnostics.as_ref(), &self.turn.op);
                let state = (self.state.generation(), self.state.privacy_stopped());
                if self
                    .transfers
                    .voice_uploaded(upload, state, &self.store_actor, log)
                    .await
                {
                    self.schedule_upload().await?;
                }
            }
            StoreWork::Sealed { .. } => self.on_work_sealed().await?,
            StoreWork::StoreProblem { message } => self.on_work_store_problem(message).await?,
        }
        Ok(())
    }

    async fn on_work_uploaded(&mut self, job_id: String, result: Result<()>) -> Result<()> {
        // This transfer has delivered its outcome; the settle above already
        // released the single worker before any fallible local receipt
        // write: a finished handle must not block the queue after a
        // recoverable disk error. Running/Unknown durable jobs remain
        // eligible for idempotent PUT/finalize reconciliation; no prompt is
        // replayed here.
        let now = std::time::Instant::now();
        self.transfers.retry_gate.finish(result.is_ok(), now);
        let stored_job = self
            .reader
            .get_job(&job_id)?
            .context("Receipt has no local job")?;
        let settlement = settle(&stored_job, &result);
        if settlement.out_of_space {
            self.transfers.retry_gate.hold(HUB_FULL_RETRY, now);
        }
        if let Some(recording) = &settlement.chunk_recording {
            self.transfers.finalize_ready.remove(recording);
        }
        if stored_job.kind == "chunk_upload"
            && (self.recording_active() || self.capture.seals_pending())
        {
            return self.settle_chunk_off_loop(job_id, settlement, result);
        }
        if settlement.succeeded && stored_job.kind == "recording_finalize" {
            let recording = stored_job.payload["recording_id"]
                .as_str()
                .context("Closure has no identity")?;
            // The hub has it whole and asks for its note itself;
            // the list reads it from there.
            self.notes.recording_uploaded(recording);
        }
        let root = self.paths.root.clone();
        let (next_state, prune) = (settlement.next_state, settlement.prune.clone());
        self.store_actor
            .run(move |store| {
                upload_outcome::record_settlement(
                    store,
                    &job_id,
                    next_state,
                    prune.as_deref(),
                    &root,
                )
            })
            .await?;
        if let Err(error) = result {
            self.log("upload_failed", &[("error", &format!("{error:#}"))]);
            self.say_upload_failure(settlement.notice);
        }
        if settlement.succeeded {
            self.schedule_upload().await?;
        }
        Ok(())
    }

    /// A chunk's settlement while a recording runs: admitted to the writer
    /// at once and waited for off the loop, so a slow writer cannot hold it.
    fn settle_chunk_off_loop(
        &mut self,
        job_id: String,
        settlement: Settlement,
        result: Result<()>,
    ) -> Result<()> {
        let error = result.as_ref().err().map(|error| format!("{error:#}"));
        let root = self.paths.root.clone();
        let updated_job = job_id.clone();
        let (next_state, prune) = (settlement.next_state, settlement.prune.clone());
        let receipt = self.store_actor.begin_run(move |store| {
            upload_outcome::record_settlement(
                store,
                &updated_job,
                next_state,
                prune.as_deref(),
                &root,
            )
        })?;
        let events = self.work_events.clone();
        let (succeeded, notice) = (settlement.succeeded, settlement.notice);
        self.transfers
            .worker
            .start_logical(
                self.state.generation(),
                self.turn.op.clone(),
                (),
                move |ticket| {
                    tokio::spawn(async move {
                        let result = receipt
                            .wait()
                            .await
                            .map(|_| ())
                            .with_context(|| format!("Could not save upload outcome {job_id}"));
                        // This send waits off the daemon loop, on a worker, so a
                        // slow actor cannot hold IPC. It only fails when the loop
                        // that owns the runtime is gone, and the settlement above
                        // is already durable.
                        crate::daemon::deliver_work(
                            &events,
                            WorkResult::Store(crate::daemon::StoreWork::UploadSettled {
                                ticket,
                                succeeded,
                                error,
                                notice,
                                result,
                            }),
                        )
                        .await;
                    })
                },
            )
            .context("Could not reserve the upload outcome wait")?;
        Ok(())
    }

    async fn on_work_upload_settled(
        &mut self,
        succeeded: bool,
        error: Option<String>,
        notice: Option<Notice>,
        result: Result<()>,
    ) -> Result<()> {
        result?;
        if succeeded {
            self.schedule_upload().await?;
        } else if let Some(error) = error {
            self.log("upload_failed", &[("error", &error)]);
            self.say_upload_failure(notice);
        }
        Ok(())
    }

    /// A failed transfer is said once while it lasts: the same refusal on
    /// every retry would push everything else out of the notices. A
    /// transient one (network, timeout, the hub's 5xx) stays silent.
    pub(super) fn say_upload_failure(&mut self, notice: Option<Notice>) {
        match notice {
            Some(notice) => {
                self.say_once(notice);
            }
            None => self.say(NoticeCode::UploadRetrying),
        }
    }
}
