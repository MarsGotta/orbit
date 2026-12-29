//! Pure decisions, one domain each. Every domain has its module here, with
//! the part of [`DurableState`] it owns and the decisions on it:
//!
//! - `capture`: the recording and its capture;
//! - `assistant`: the conversation, its turn and the voice notes it keeps;
//! - `voice_call`: the microphone for a voice note or a call;
//! - `privacy`: the privacy stop and the generation of authority;
//! - `hub_link`: the link to the hub;
//! - `helper`: the native helper and the permissions it observed.
//!
//! [`decide`] only routes an event to its domain. A domain changes only its
//! own part; what it needs of another it reads, through a small accessor, in
//! the state as it was before the event. An event every domain hears (a
//! privacy stop, a revocation, a cut, Orbit closing, the clock) is routed by
//! `stops` to each domain in turn, each changing its own part.
use crate::authority::AuthorityChange;
use crate::failure::DegradedKind;
use crate::model::*;
use crate::notice::{Notice, NoticeKey};
use crate::protocol::MeetingAudio;
use crate::refusal::Refusal;

mod assistant;
mod capture;
mod helper;
mod hub_link;
mod privacy;
mod stops;
mod voice_call;

pub(crate) use assistant::next_queued;
pub use assistant::{AssistantState, HubObserved, HubTurn, HubTurnState};
pub use capture::{CaptureGap, CaptureState, SealedChunk, SealedRecord};
pub use helper::HelperCapability;
pub use hub_link::HubLinkState;
pub use privacy::PrivacyState;
pub use voice_call::VoiceState;

#[derive(Debug, Clone)]
pub enum Event {
    Connect(Connection),
    /// The local link is starting; no authority has changed yet.
    Connecting,
    Submit {
        id: String,
        text: String,
        /// The files the hub already holds for this turn.
        attachments: Vec<crate::attachments::Attachment>,
    },
    SubmitVoice {
        id: String,
        text: String,
        duration_ms: u64,
    },
    /// What the person writes, and the queue it waits in while the agent
    /// works.
    Queue(QueueEvent),
    /// A background voice note reached its own hub conversation. This
    /// receipt never changes the open view.
    VoiceSession {
        message_id: String,
        session_id: String,
    },
    /// Resume an unsent note of a view that was left, without opening it.
    VoiceResume {
        id: String,
    },
    VoiceStored {
        id: String,
        duration_ms: u64,
    },
    VoiceFailed {
        id: String,
        failure: VoiceTranscriptionFailure,
    },
    /// The user asked again for the transcription of the open turn's voice
    /// note `id`, which failed («Reintentar transcripción»).
    VoiceRetry {
        id: String,
    },
    /// The user discards a voice note that failed («Descartar»): the open
    /// turn's, or one waiting on this Mac. One still being transcribed is
    /// refused; the daemon deletes its audio once this is decided.
    VoiceDiscard {
        id: String,
    },
    /// Nothing was heard in the voice note `id`: the hub answered its audio
    /// with no words, or what the user said next carried it. It leaves the
    /// conversation without a trace: it was noise, or part of the next turn.
    VoiceUnheard {
        id: String,
    },
    /// A finished voice note was too short to send; the daemon measured it.
    VoiceTooShort(crate::voice::ShortVoiceNote),
    /// The hub named the conversation (`chat.session`). `agent_id` is the
    /// agent its turn went to (absent: a hub that lists no agents); a new
    /// conversation keeps it, so a later change of the hub's default does
    /// not move it to another agent.
    Session {
        id: String,
        agent_id: Option<String>,
    },
    /// The transport may report ready after connect() already set Connecting.
    /// That still withdraws the previous context request.
    HubTransportReady,
    HubDisconnected,
    /// A new conversation with `agent_id`; `None` is the hub's default agent.
    NewSession {
        agent_id: Option<String>,
    },
    /// An earlier conversation, with the agent the hub listed it with.
    OpenSession {
        id: String,
        agent_id: Option<String>,
    },
    DeviceChanged,
    Delta {
        request_id: String,
        text: String,
    },
    Completed {
        request_id: String,
        text: Option<String>,
    },
    /// A question the agent asks in the turn `turn_id`, the `chat.send` id
    /// its frame arrived under. `approval.request_id` names the request (the
    /// backend's own id, or one the hub made unique) and is never the turn's.
    Approval {
        turn_id: String,
        approval: Approval,
    },
    Interrupt,
    /// A recording starts without a duration bound.
    StartMeeting {
        id: String,
        title: String,
        audio: MeetingAudio,
    },
    CaptureStarted,
    CaptureFinalized,
    EmptyCaptureClosed,
    /// A recording a cut left interrupted, with audio, that will not resume
    /// (the cause was the Mac's sleep, the person's stop, a refused restart,
    /// or the capture did not come back): it is closed at `ended_at_ms`, the
    /// end of what was recorded, so the hub writes its note. `cause` is the
    /// cut's code, said with the closure.
    CutRecordingClosed {
        ended_at_ms: i64,
        cause: String,
    },
    PauseMeeting,
    ResumeMeeting,
    FinishMeeting,
    /// «Terminar sin guardar» on the recording `recording_id`, recording or
    /// paused: its capture stops and nothing of it is kept or closed.
    DiscardMeeting {
        recording_id: String,
    },
    /// The writer's receipts of the fragments it has just sealed: usually
    /// one, and all those it owed when a disk that refused them comes back.
    ChunksSealed(Vec<SealedChunk>),
    /// A hole in what was captured. Counted, not said: whoever lost the
    /// audio says why.
    CaptureGap(CaptureGap),
    /// What the store holds of a recording when Orbit starts: it may be newer
    /// than the state a sudden end left.
    CaptureRecord(SealedRecord),
    /// The helper muted the recording's microphone, or opened it again.
    MicrophoneMuted(bool),
    VoiceStart,
    VoiceEnd,
    /// Esc in the composer: the note in progress ends and is not sent.
    VoiceCancel,
    CallStart {
        id: String,
        duration_ms: i64,
        origin: crate::voice::CallOrigin,
    },
    CallStop,
    CallKeep,
    RecordingKeep,
    CheckSilence {
        call: Option<crate::silence::CallQuiet>,
        recording: Option<Box<crate::audio_signal::RecordingSignalView>>,
        microphone_muted: bool,
    },
    CallReady,
    CallPhase(crate::voice::CallPhase),
    CallTurnStarted,
    /// The user asked for their privacy stop: the app's button or tray,
    /// `orbit stop`, ⌃⌥Esc or the helper's own menu. The only event that
    /// latches as theirs.
    PrivacyStop,
    /// The helper held a privacy stop on disk when it reported its state.
    /// Adopted so the daemon and the helper say the same; who pressed it is
    /// unknown, and the stop is kept.
    HelperLatched,
    LocalRearm,
    /// What the hub says of the open conversation: its turn, or its receipt
    /// for an answer.
    HubObserved(HubObserved),
    /// The store's jobs still to deliver.
    JobsCounted(u64),
    HelperReady,
    HelperLost,
    PermissionObserved {
        microphone: PermissionState,
        screen: PermissionState,
        accessibility: PermissionState,
        calendar: crate::calendar::CalendarAuthorization,
    },
    CalendarAuthorization(crate::calendar::CalendarAuthorization),
    /// What else the helper says this Mac can do. Observations, never a
    /// grant.
    CapabilityObserved(HelperCapability),
    HelperStopUndelivered,
    Tick,
    /// A failed chat turn, carrying the hub code rather than its message,
    /// and the numbers and closed tokens of its refusal (a size and its
    /// ceiling, a provider's status, an agent's stop reason) as notice
    /// tokens; a value that is not a token is kept only as unrecognized.
    Failure {
        code: String,
        numbers: Vec<(NoticeKey, String)>,
    },
    Degraded(DegradedKind),
    /// The helper refused an `audio_start` for a non-stop reason (a missing
    /// permission, an application scope, etc.). The recording is moved to
    /// `Interrupted` and a Spanish notice names the cause; no latch, no
    /// effects. Used by the daemon after `classify_native_response` returns
    /// `Refused` for an audio start.
    CaptureRefused {
        reason: String,
    },
    /// A failure put the live capture's integrity at risk, or the Mac
    /// stopped it on its own: the recording, call or voice note is cut with
    /// its cause (a code: a helper code or a stop cause's name) and what was
    /// kept. Orbit keeps working and nothing latches; the daemon resumes or
    /// closes a cut recording once its audio has settled (`cut_recovery`).
    CaptureCut {
        cause: String,
    },
    /// Orbit is closing (shutdown, IPC listener lost): the capture is cut,
    /// the turn and network work are retired, and nothing latches, so the
    /// next start comes back working.
    Close {
        cause: String,
    },
}

impl Event {
    /// The hub kept the message of the turn `id` (`chat.session` under it).
    pub fn message_kept(id: &str) -> Self {
        Self::Queue(QueueEvent::Kept(id.to_owned()))
    }
}

/// The chat's queue (`assistant/queue.rs`).
#[derive(Debug, Clone)]
pub enum QueueEvent {
    /// The person sends what they wrote in the composer: it goes now, or
    /// waits in the queue behind what is under way in the open
    /// conversation. `voice_in_progress` is the daemon's: a voice note or a
    /// call turn being captured or transcribed on this Mac.
    Write {
        id: String,
        text: String,
        attachments: Vec<crate::attachments::Attachment>,
        voice_in_progress: bool,
    },
    /// The next message of the queue may go: it is sent when nothing is
    /// under way and the hub can take it, else nothing happens.
    SendNext,
    /// «Enviar ya» on the open conversation's queued message `id`: the turn
    /// under way is interrupted and it goes at once.
    SendNow { id: String },
    /// «Quitar» on the open conversation's queued message `id`.
    Remove { id: String },
    /// The hub kept the message of this turn (`chat.session` under the
    /// turn's id).
    Kept(String),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Effect {
    AskCallPresence,
    /// One turn to Deimos (`chat.send`). `voice` when it is a voice note;
    /// `meeting` when it is a question about a meeting, which the daemon
    /// fills in (the hub adds the transcript).
    SendText {
        id: String,
        text: String,
        voice: Option<crate::wire::hub::ChatVoice>,
        meeting: Option<crate::wire::hub::ChatMeeting>,
        /// The hub's ids of the turn's files.
        attachments: Vec<String>,
    },
    Interrupt,
    StartCapture {
        recording_id: String,
        audio: MeetingAudio,
    },
    StopCapture,
    /// Stop every capture source in the helper without touching its durable
    /// latch, and wait for the drain. `StopCapture` under a privacy
    /// stop asks the helper for the user's latching stop instead.
    CutCapture,
    StartVoice,
    FinishVoice,
    /// Finish the voice note in progress without sending it.
    CancelVoice,
    StopPlayback,
    CancelNetwork,
    StartCall,
    StopCall,
}

#[derive(Debug, Clone)]
pub struct Decision {
    pub state: State,
    pub effects: Vec<Effect>,
    pub authority_change: Option<AuthorityChange>,
}

/// One decision in progress: the state as it was before the event, which
/// every domain may read and none may change, the time, and what the
/// decision says besides the state.
struct Step<'a> {
    before: &'a DurableState,
    now_ms: i64,
    effects: Vec<Effect>,
    /// Said in this order once the decision is made.
    notices: Vec<Notice>,
    authority_change: Option<AuthorityChange>,
}

impl Step<'_> {
    fn effect(&mut self, effect: Effect) {
        self.effects.push(effect);
    }
    fn effects<const N: usize>(&mut self, effects: [Effect; N]) {
        self.effects.extend(effects);
    }
    fn say(&mut self, notice: impl Into<Notice>) {
        self.notices.push(notice.into());
    }
    fn authority(&mut self, change: AuthorityChange) {
        self.authority_change = Some(change);
    }
}

pub fn decide(state: &State, event: Event, now_ms: i64) -> Result<Decision, Refusal> {
    let mut next = state.clone();
    let mut step = Step {
        before: &state.durable,
        now_ms,
        effects: Vec::new(),
        notices: Vec::new(),
        authority_change: None,
    };
    route(&mut next.durable, &mut next.views, event, &mut step)?;
    capture::settle(&mut next.durable.capture);
    stops::retire_questions(&next.durable, &mut next.views, &mut step);
    for notice in step.notices {
        next.set_notice(notice);
    }
    Ok(Decision {
        state: next,
        effects: step.effects,
        authority_change: step.authority_change,
    })
}

/// Each event to the domain that owns it: `a` is the assistant's part, `c`
/// the capture's and `v` the microphone's (`voice_call`).
fn route(n: &mut DurableState, views: &mut Views, e: Event, cx: &mut Step) -> Result<(), Refusal> {
    let (a, c, v) = (&mut n.assistant, &mut n.capture, &mut n.voice);
    match e {
        Event::Connecting => hub_link::connecting(&mut n.link, cx)?,
        Event::Connect(connection) => stops::connect(n, connection, cx),
        Event::HubTransportReady => cx.authority(AuthorityChange::HubTransportReady),
        Event::HubDisconnected => stops::hub_disconnected(n, cx),
        event @ (Event::HelperReady
        | Event::HelperLost
        | Event::PermissionObserved { .. }
        | Event::CalendarAuthorization(_)
        | Event::HelperStopUndelivered) => helper::event(&mut n.capabilities, event),
        Event::CapabilityObserved(seen) => helper::capability(&mut n.capabilities, seen),
        Event::HubObserved(seen) => assistant::hub_observed(a, seen, cx),
        Event::JobsCounted(jobs) => n.pending_jobs = jobs,
        Event::Session { id, agent_id } => assistant::session(a, id, agent_id, cx),
        Event::NewSession { agent_id } => assistant::new_session(a, agent_id, cx),
        Event::OpenSession { id, agent_id } => assistant::open_session(a, id, agent_id, cx),
        Event::DeviceChanged => assistant::device_changed(a, cx),
        Event::Submit {
            id,
            text,
            attachments,
        } => stops::submit(a, &mut views.short_voice_note, id, text, attachments, cx)?,
        Event::Queue(event) => stops::queue(a, &mut views.short_voice_note, event, cx)?,
        Event::Delta { request_id, text } => assistant::delta(a, request_id, &text, cx),
        Event::Completed { request_id, text } => assistant::completed(a, request_id, text, cx),
        Event::Approval { turn_id, approval } => assistant::approval(a, &turn_id, approval, cx),
        Event::Interrupt => assistant::interrupt(a, cx),
        Event::Failure { code, numbers } => assistant::failure(a, &code, numbers, cx),
        event @ (Event::SubmitVoice { .. }
        | Event::VoiceResume { .. }
        | Event::VoiceSession { .. }
        | Event::VoiceStored { .. }
        | Event::VoiceRetry { .. }
        | Event::VoiceDiscard { .. }
        | Event::VoiceUnheard { .. }
        | Event::VoiceFailed { .. }) => assistant::voice_event(a, event, cx)?,
        Event::StartMeeting { id, title, audio } => capture::start(c, id, title, audio, cx)?,
        Event::CaptureStarted => capture::started(c, cx)?,
        Event::PauseMeeting => capture::pause(c, cx)?,
        Event::ResumeMeeting => capture::resume(c, cx)?,
        Event::FinishMeeting => capture::finish(c, cx)?,
        Event::DiscardMeeting { recording_id } => capture::discard(c, &recording_id, cx)?,
        Event::CaptureFinalized => capture::finalized(c, cx)?,
        Event::EmptyCaptureClosed => capture::empty_closed(c, cx)?,
        Event::CutRecordingClosed { ended_at_ms, cause } => {
            capture::cut_closed(c, ended_at_ms, &cause, cx)?
        }
        Event::ChunksSealed(chunks) => capture::chunks_sealed(c, &chunks),
        Event::CaptureGap(gap) => capture::gap(c, &gap),
        Event::CaptureRecord(record) => capture::sealed_record(c, record),
        Event::MicrophoneMuted(muted) => capture::microphone_muted(c, muted, cx),
        Event::Degraded(kind) => capture::degraded(c, kind, cx),
        Event::VoiceTooShort(s) => voice_call::too_short(&mut views.short_voice_note, s, cx),
        Event::VoiceStart => voice_call::voice_start(v, &mut views.short_voice_note, cx)?,
        Event::VoiceEnd => voice_call::voice_end(v, cx),
        Event::VoiceCancel => voice_call::voice_cancel(v, cx),
        Event::CallStart {
            id,
            duration_ms,
            origin,
        } => voice_call::call_start(v, id, duration_ms, origin, cx)?,
        Event::CallStop => stops::call_stop(n, cx),
        event @ (Event::CallKeep | Event::RecordingKeep | Event::CheckSilence { .. }) => {
            stops::silence_event(n, views, event, cx)?
        }
        Event::CallReady => voice_call::call_ready(v, cx),
        Event::CallPhase(phase) => voice_call::call_phase(v, phase),
        Event::CallTurnStarted => voice_call::call_turn_started(v),
        Event::PrivacyStop => stops::privacy_stop(n, cx),
        Event::HelperLatched => stops::helper_latched(n, cx),
        Event::LocalRearm => privacy::rearm(&mut n.privacy, cx)?,
        Event::Tick => stops::tick(n, cx),
        Event::CaptureRefused { reason } => stops::capture_refused(n, &reason, cx),
        Event::CaptureCut { cause } => stops::cut(n, &cause, false, cx),
        Event::Close { cause } => stops::close(n, &cause, cx),
    }
    Ok(())
}

#[cfg(test)]
mod tests;
