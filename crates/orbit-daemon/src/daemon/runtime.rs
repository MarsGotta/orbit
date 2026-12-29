//! The daemon's one state owner, a coordinator over one handle per domain,
//! and the results its workers send back.
use super::*;

/// How many in-flight helper command IDs the daemon and bridge retain. This
/// protects the daemon and bridge's memory from a helper that stops replying
/// or leaks correlation IDs. In the bridge it only decides whether a reply is
/// labelled with its command name (`_bridge_command`); every reply is still
/// forwarded. In the daemon it also decides whether a late reply that is not
/// a capture reply (those are named by the capture registry) still has its
/// effect or is logged as unpaired. The helper runs 1 command at a time and
/// queues up to 32, answering anything beyond that at once, so 64 slots cover
/// its whole queue plus a burst. `playback`, `playback_clip` and `audio_stop`
/// skip that queue (`NativeCommandRouter.swift`, ~:84-87), so they can be in
/// flight beyond it; `audio_stop` is still named by the capture registry.
pub(crate) const MAX_PENDING_NATIVE: usize = 64;

/// Wake-up notices the store actor and the upload workers may have waiting for
/// the daemon's select loop while it is busy with another event. What it
/// protects: the loop's own memory and its freedom to come back — a notice
/// only has to exist for the loop to be woken, so 16 slots are slack for the
/// work results of one busy turn (seal receipts, upload settlements, vertical
/// completions), not a throughput size. Synthesized clips travel here once
/// per speech ticket, independently capped at 4 MiB before base64 encoding.
/// It is not a PCM queue (PCM travels in the store actor's lanes) or a
/// durability bound — a `Sealed` wake-up that does not fit is dropped while
/// its receipt stays recorded in the actor, whose collector applies it within
/// the 1 s maintenance tick, or within `SEAL_RETRY_DELAY` after a failed seal;
/// a `StoreProblem` notice never takes that drop path (it waits for room on
/// the writer). The writer never blocks on this channel,
/// so nothing may treat it as backpressure either.
pub(super) const WORK_EVENTS_CAPACITY: usize = 16;

pub(super) enum WorkResult {
    Control(ControlWork),
    Capture(CaptureWork),
    Store(StoreWork),
    Problem {
        ticket: ticketed::WorkTicket,
        message: String,
    },
    /// A synthesized clip reaches the helper only after the loop accepts its
    /// ticket. A cancelled worker can never enqueue audio after playback_stop.
    SpeechClip {
        ticket: ticketed::WorkTicket,
        voice: String,
        command: Value,
    },
    SpeechAvailability {
        ticket: ticketed::WorkTicket,
        /// The agent whose voice was reading.
        voice: String,
        available: bool,
    },
    BridgeCaptureUpload {
        ticket: ticketed::WorkTicket,
        request_id: String,
        capture: bridge::PendingCapture,
        outcome: bridge::CaptureUploadOutcome,
    },
    /// An attachment order read a HEIF photo: only the loop sends the
    /// helper its `photo_jpeg`. The wait for its answer, or why it was not
    /// sent, goes back on `asked`.
    PhotoJpeg {
        source_path: std::path::PathBuf,
        destination_path: std::path::PathBuf,
        asked: tokio::sync::oneshot::Sender<
            std::result::Result<
                tokio::sync::oneshot::Receiver<helper_waits::HelperAnswer>,
                orbit_core::refusal::Refusal,
            >,
        >,
    },
}

impl WorkResult {
    /// The op of the turn that started this work; a result with no
    /// ticket gets a new one.
    pub(super) fn op(&self) -> orbit_core::notice::Op {
        let ticket = match self {
            Self::Control(ControlWork::Computer { ticket, .. })
            | Self::Capture(
                CaptureWork::VoiceProblem { ticket, .. } | CaptureWork::Transcribed { ticket, .. },
            )
            | Self::Store(
                StoreWork::Uploaded { ticket, .. }
                | StoreWork::UploadSettled { ticket, .. }
                | StoreWork::ChunkPruned { ticket, .. }
                | StoreWork::VoiceUploaded(super::transfers::VoiceUploaded { ticket, .. }),
            )
            | Self::Problem { ticket, .. }
            | Self::SpeechClip { ticket, .. }
            | Self::SpeechAvailability { ticket, .. }
            | Self::BridgeCaptureUpload { ticket, .. } => Some(ticket),
            Self::Store(StoreWork::Sealed { .. } | StoreWork::StoreProblem { .. })
            | Self::PhotoJpeg { .. } => None,
        };
        ticket.map_or_else(orbit_ipc::new_op, |ticket| ticket.op().clone())
    }
}

pub(super) async fn deliver_work(sender: &mpsc::Sender<WorkResult>, result: WorkResult) {
    let kind = result.kind();
    if sender.send(result).await.is_err() {
        eprintln!("work_result_receiver_closed kind={kind}");
    }
}

impl WorkResult {
    /// What kind of result this is, as a code for the logs.
    pub(super) fn kind(&self) -> &'static str {
        match self {
            WorkResult::Control(ControlWork::Computer { .. }) => "computer",
            WorkResult::Capture(CaptureWork::VoiceProblem { .. }) => "voice_problem",
            WorkResult::Capture(CaptureWork::Transcribed { .. }) => "transcription",
            WorkResult::Store(StoreWork::Uploaded { .. }) => "upload",
            WorkResult::Store(StoreWork::UploadSettled { .. }) => "upload_settlement",
            WorkResult::Store(StoreWork::ChunkPruned { .. }) => "chunk_cleanup",
            WorkResult::Store(StoreWork::VoiceUploaded(_)) => "voice_upload",
            WorkResult::Store(StoreWork::Sealed { .. }) => "seal",
            WorkResult::Store(StoreWork::StoreProblem { .. }) => "store_problem",
            WorkResult::Problem { .. } => "problem",
            WorkResult::SpeechClip { .. } => "speech_clip",
            WorkResult::SpeechAvailability { .. } => "speech_availability",
            WorkResult::BridgeCaptureUpload { .. } => "bridge_capture_upload",
            WorkResult::PhotoJpeg { .. } => "photo_jpeg",
        }
    }
}

pub(super) enum ControlWork {
    Computer {
        ticket: ticketed::WorkTicket,
        event: Box<Result<computer_control::ComputerCompletion>>,
    },
}

pub(super) enum CaptureWork {
    VoiceProblem {
        ticket: ticketed::WorkTicket,
        operation_id: String,
        failure: orbit_core::VoiceTranscriptionFailure,
    },
    Transcribed {
        ticket: ticketed::WorkTicket,
        source: audio::VoiceSource,
        text: String,
    },
}

pub(super) enum StoreWork {
    ChunkPruned {
        ticket: ticketed::WorkTicket,
        result: Result<()>,
    },
    Uploaded {
        ticket: ticketed::WorkTicket,
        job_id: String,
        result: Result<()>,
    },
    UploadSettled {
        ticket: ticketed::WorkTicket,
        succeeded: bool,
        error: Option<String>,
        /// What to tell the person about a failed upload (`work.rs`).
        notice: Option<orbit_core::notice::Notice>,
        result: Result<()>,
    },
    /// What became of one voice note's upload.
    VoiceUploaded(super::transfers::VoiceUploaded),
    /// A seal's receipt is there. The loop collects every receipt the lane
    /// holds, whoever took it from the writer, so the one named here is
    /// only what woke it.
    #[allow(
        dead_code,
        reason = "the wake-up names its receipt for whoever reads it"
    )]
    Sealed {
        recording: String,
        sequence: u64,
    },
    StoreProblem {
        message: String,
    },
}

/// The daemon's state owner. The coordinator's own fields are what every
/// domain reads or writes: the core's `State`, which each decision takes and
/// returns whole, the settings and paths, the store, the turn and its logs.
/// Its methods are the operations that cross domains. Each handle below owns
/// one domain's runtime state and the methods that touch only that state.
pub(super) struct Runtime {
    pub(super) closing: bool,
    /// The hub link was online when Orbit began closing: the way out
    /// (`exit_delivery`) only sends to a hub that answered then.
    pub(super) online_at_close: bool,
    /// A timed-out privacy retirement keeps its durable tail owed to the
    /// next maintenance turn after the writer recovers.
    pub(super) privacy_retirement_owed: bool,
    pub(super) paths: Paths,
    pub(super) settings: Settings,
    pub(super) development: bool,
    /// The store key and the device token, where the platform keeps them.
    pub(super) secrets: std::sync::Arc<dyn crate::platform::Secrets>,
    /// The account's full name, read once for the hub (`recording_notes`).
    pub(super) owner: std::sync::Arc<dyn crate::platform::OwnerName>,
    pub(super) state: kernel::Held,
    /// The loop's synchronous reads, each timed into `turn_watch`.
    pub(super) reader: timed_reader::TimedReader,
    /// Times every loop turn, its steps and its waits (`daemon_turn_slow`).
    pub(super) turn_watch: turn_watch::TurnWatch,
    /// Reads voice-note audio off the actor; see `reads::VoiceAudioReader`.
    pub(super) voice_audio_reader: reads::VoiceAudioReader,
    pub(super) store_actor: store_actor::StoreActor,
    /// Every actor's panics, counted; the loop ends on a spent budget.
    pub(super) supervision: crate::supervision::Supervision,
    /// `None` only in fixtures that assert nothing about the trail.
    pub(super) diagnostics: Option<crate::diagnostics::DiagnosticLog>,
    /// The local report log; `None` in fixtures, like `diagnostics`.
    pub(super) report_log: Option<orbit_ipc::report::ReportLog>,
    /// The Mac's one error-report client: what reaches the local report log
    /// may also leave for Sentry, if the user allowed it.
    pub(super) error_reports: crate::error_reports::ErrorReports,
    /// The op of the turn being handled and who it answers.
    pub(super) turn: turn::Turn,
    /// Where every worker off the loop sends its result.
    pub(super) work_events: mpsc::Sender<WorkResult>,
    /// What the last stored snapshot held (`kernel`).
    pub(super) persisted: kernel::Persisted,
    // One handle per domain.
    /// The helper's channel, its pending orders and its identity.
    pub(super) helper: helper::HelperHandle,
    /// The hub link, its connection task and the device's credential.
    pub(super) link: hub_link::LinkHandle,
    /// The durable transfers: a recording's closure and chunk cleanup.
    pub(super) transfers: transfers::TransfersHandle,
    /// The conversation with the assistant, its voice turns and readings.
    pub(super) assistant: assistant::AssistantHandle,
    /// The recording's capture: its buffer, its seals and its lane.
    pub(super) capture: capture_handle::CaptureHandle,
    /// The meeting's, the voice note's and the call's audio.
    pub(super) audio: audio::AudioHandle,
    /// The screens, windows and apps offered as sources.
    pub(super) sources: sources::SourcesHandle,
    /// The agenda the Mac reads and writes, one order at a time.
    pub(super) calendar: calendar::CalendarHandle,
    /// Control of the Mac through the engine.
    pub(super) computer: computer_control::ComputerHandle,
    /// The meetings' notes, their outbox and the library.
    pub(super) notes: recording_notes::NotesHandle,
    /// The call detection, its preference and the agenda around a call.
    pub(super) calls: call_detection::CallDetectionHandle,
    /// The question to Deimos during a meeting and the «Oye Deimos»
    /// detector's state.
    pub(super) question: meeting_question::QuestionHandle,
    /// The folders the user gave the assistant, and the helper's word on them.
    pub(super) files: assistant_files::FilesHandle,
    /// Reads served off the actor and the privacy epoch that cancels them.
    pub(super) reads: InFlightReads,
    #[cfg(test)]
    pub(super) fixture_store: Store,
}

pub(super) struct InFlightReads {
    pub(super) tasks: Vec<JoinHandle<()>>,
    pub(super) privacy_epoch_tx: watch::Sender<u64>,
    pub(super) privacy_epoch_rx: watch::Receiver<u64>,
    pub(super) was_privacy_stopped: bool,
}

impl Default for InFlightReads {
    fn default() -> Self {
        let (privacy_epoch_tx, privacy_epoch_rx) = watch::channel(0);
        Self {
            tasks: Vec::new(),
            privacy_epoch_tx,
            privacy_epoch_rx,
            was_privacy_stopped: false,
        }
    }
}

impl InFlightReads {
    pub(super) fn retire(&mut self, change: orbit_core::authority::AuthorityChange) {
        use orbit_core::authority::AuthorityChange;
        match change {
            AuthorityChange::UserStop | AuthorityChange::Revoked => {
                publish_privacy_epoch(true, &mut self.was_privacy_stopped, &self.privacy_epoch_tx);
            }
            AuthorityChange::Closing => {
                cancel_remote_reads(&mut self.tasks);
            }
            AuthorityChange::Device => {}
            AuthorityChange::Rearm | AuthorityChange::RearmWithoutStop => {
                publish_privacy_epoch(false, &mut self.was_privacy_stopped, &self.privacy_epoch_tx);
            }
            AuthorityChange::HubLink
            | AuthorityChange::HubTransportReady
            | AuthorityChange::HubLinkOffline
            | AuthorityChange::HubDisconnected
            | AuthorityChange::Conversation
            | AuthorityChange::Interrupt => {}
        }
    }
}
