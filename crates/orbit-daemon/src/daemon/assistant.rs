//! The assistant's handle: the conversation in progress, its voice turns,
//! what is read aloud and what the hub said about attachments.
use super::*;
use orbit_core::{
    topics::assistant::{UiActionOutcome, UiActionRefusal, UiActionStatus},
    wire::hub::{ErrorData, UiActionCommand},
};

/// The conversation's runtime state, kept in memory only.
pub(super) struct AssistantHandle {
    /// The remote requests being served, one per kind (`BridgeKind`).
    pub(super) bridge_requests: BridgeSlots<BridgeAsk>,
    pub(super) interaction_response: Option<interactions::PendingResponse>,
    pub(super) interrupted_turns: interactions::InterruptedTurns,
    /// One voice turn worker; a second turn cannot start while one runs.
    pub(super) voice_task: ticketed::Ticketed<()>,
    pub(super) voice_operation: Option<String>,
    /// A detached note's chat request, until the answer ends. The next
    /// waiting note must not collide with that answer in the same session.
    pub(super) background_voice_request: Option<String>,
    /// Voice turns left without a trace since the daemon started (nothing
    /// heard, or carried by the next turn): the count the log carries.
    pub(super) dropped_voice_turns: u64,
    /// One playback at a time; a replay replaces the current one.
    pub(super) speech_task: ticketed::Ticketed<()>,
    /// What the last reading in each voice said, by the agent whose voice
    /// it is (`AgentRoster::reading_voice`): `true` it played, `false` the
    /// hub's voice did not arrive. A voice not read yet is not here, which
    /// is unknown, not «no». One entry per voice that has read, so at most
    /// one per agent a hub has listed while the daemon runs.
    pub(super) speech_voices: BTreeMap<String, bool>,
    pub(super) speak_next: bool,
    pub(super) speech_paused: bool,
    pub(super) speech_notice_call_id: Option<String>,
    /// Last language armed for a local presence question, even without a voice.
    pub(super) presence_locale: Option<orbit_core::wire::native::SpeechLocale>,
    /// The answer the user asked to hear («Escuchar»), while it plays.
    pub(super) read_aloud: Option<speech::ReadAloud>,
    /// What the agent did in the turn in progress, or the last one
    /// (`chat.item`). Live only: a restart starts without it.
    pub(super) work: Option<orbit_core::agent_work::AgentWork>,
    /// Whether each of the hub's Macs is connected, from the last `devices`
    /// on this link; `None` (every Mac unknown) before it and once the link
    /// is lost. At most `DEVICES_EVENT_LIMIT` entries.
    pub(super) hub_devices: Option<BTreeMap<String, orbit_core::hub_devices::DeviceLink>>,
    /// The connected hub's attachment ceilings, from its last `ready`;
    /// `None` before one arrives and for a 0.9.0 hub, which has none.
    pub(super) hub_attachments: Option<orbit_core::attachments::AttachmentLimits>,
    /// The conversation the next new one takes over (`Command::Handover`),
    /// sent with its first `chat.send` and then forgotten.
    pub(super) handover_from: Option<String>,
    /// «Adjuntar ventana» while its capture runs (`window_attachment`).
    pub(super) window_attachment: Option<window_attachment::PendingWindow>,
    /// The revision of the last chat snapshot the hub sent.
    pub(super) snapshot_revision: Option<u64>,
    /// Local signal to reread history, also advanced by a newly stored surface.
    pub(super) history_revision: Option<u64>,
    pub(super) supports_observe: bool,
    pub(super) ui_actions: std::collections::VecDeque<UiActionFlight>,
    /// At most 128 detached request UUIDs, matching snapshot admission. This
    /// suppresses late submission errors without keeping conversation content.
    pub(super) detached_requests: std::collections::VecDeque<String>,
    pub(super) waiting_sessions: BTreeMap<String, String>,
    pub(super) waiting_revision: Option<u64>,
    pub(super) retry: Option<orbit_core::topics::assistant::Activity>,
    /// The hub's `warning` statuses about the open conversation, as the
    /// hub wrote them, oldest first. Live only, like `work`: the hub does
    /// not repeat them, so a restart or another conversation starts empty.
    pub(super) warnings: Vec<String>,
}

pub(super) struct UiActionFlight {
    pub(super) session_id: String,
    pub(super) surface_id: String,
    pub(super) status: UiActionStatus,
}

impl UiActionFlight {
    fn is_pending(&self) -> bool {
        self.status.outcome == UiActionOutcome::Pending
    }

    fn refuse(&mut self, code: &str, data: Option<&orbit_core::wire::hub::RefusalData>) {
        let numbers = data
            .into_iter()
            .flat_map(|data| {
                [
                    ("revision", data.revision),
                    ("current_revision", data.current_revision),
                    ("missing", data.missing),
                    ("extra", data.extra),
                    ("invalid", data.invalid),
                    ("matches", data.matches),
                    ("count", data.count),
                    ("max", data.max),
                    ("bytes", data.bytes),
                    ("max_bytes", data.max_bytes),
                ]
            })
            .filter_map(|(name, value)| value.map(|value| (name.to_owned(), value)))
            .collect();
        self.status.outcome = UiActionOutcome::Refused {
            refusal: UiActionRefusal {
                code: orbit_core::notice::Token::new(code).map_or_else(
                    || "internal_error".into(),
                    |token| token.as_str().to_owned(),
                ),
                numbers,
            },
        };
    }
}

// Bound retained receipts across windows to one full outbound queue.
// The hub separately limits waiting turns in each conversation.
const MAX_ACTION_RECEIPTS: usize = 16;

/// A turn brings one or two warnings (a withdrawn question, a trimmed
/// history); the chat shows them beside the turn and is not a log, so the
/// newest three stay.
const MAX_WARNINGS: usize = 3;
/// The hub's warnings run 60 to 200 characters; a longer text is no longer
/// a note read beside a turn. Three at this length add about 6 KB to the
/// assistant topic.
const MAX_WARNING_CHARS: usize = 500;

impl AssistantHandle {
    pub(super) fn observe_snapshot_revision(&mut self, revision: u64) {
        if self.snapshot_revision != Some(revision) {
            self.snapshot_revision = Some(revision);
            self.history_changed();
        }
    }

    /// A voice note or a call turn being captured (`capturing`, the
    /// capture's buffer) or transcribed on this Mac: a message waits for
    /// it, and leaves the queue only after it.
    pub(super) fn voice_in_progress(&self, capturing: bool) -> bool {
        capturing || self.voice_task.active().is_some()
    }

    /// The order that moves the queue, when its next message may leave now:
    /// nothing it waits for is under way, the turn that ended has been read
    /// aloud and followed by then (each caller asks after its event), and
    /// the conversation's page is read again for it.
    pub(super) fn queue_moves(&mut self, state: &State, capturing: bool) -> Option<Event> {
        if self.voice_in_progress(capturing) || !state.durable.queued_ready() {
            return None;
        }
        self.history_changed();
        Some(Event::Queue(orbit_core::QueueEvent::SendNext))
    }

    pub(super) fn history_changed(&mut self) {
        self.history_revision = Some(
            self.history_revision
                .map_or(1, |revision| revision.saturating_add(1)),
        );
    }

    pub(super) fn prepare_ui_action(
        &self,
        order: UiActionCommand,
    ) -> Result<(Value, UiActionFlight)> {
        let params = order.params;
        let id = uuid::Uuid::parse_str(&order.submission_id)
            .context("Invalid action UUID")?
            .to_string();
        if self.ui_actions.iter().any(|entry| {
            (entry.surface_id == params.action.surface_id || entry.status.submission_id == id)
                && entry.is_pending()
        }) {
            bail!("That interface is already sending an action");
        }
        if self.ui_actions.len() >= MAX_ACTION_RECEIPTS
            && self.ui_actions.iter().all(UiActionFlight::is_pending)
        {
            bail!("There are {MAX_ACTION_RECEIPTS} unconfirmed interface actions");
        }
        let frame = crate::hub::command(&id, "chat.ui.action", serde_json::to_value(&params)?)?;
        Ok((
            frame,
            UiActionFlight {
                session_id: params.session_id,
                surface_id: params.action.surface_id,
                status: UiActionStatus {
                    submission_id: id,
                    outcome: UiActionOutcome::Pending,
                },
            },
        ))
    }

    pub(super) fn remember_ui_action(&mut self, entry: UiActionFlight) {
        self.ui_actions.retain(|known| {
            known.surface_id != entry.surface_id
                && known.status.submission_id != entry.status.submission_id
        });
        if self.ui_actions.len() >= MAX_ACTION_RECEIPTS
            && let Some(previous) = self.ui_actions.iter().position(|known| !known.is_pending())
        {
            self.ui_actions.remove(previous);
        }
        self.ui_actions.push_back(entry);
    }

    pub(super) fn refuse_ui_action(&mut self, id: Option<&str>, data: &ErrorData) -> bool {
        let Some(entry) = self
            .ui_actions
            .iter_mut()
            .find(|entry| Some(entry.status.submission_id.as_str()) == id && entry.is_pending())
        else {
            return false;
        };
        entry.refuse(
            data.code.as_deref().unwrap_or("internal_error"),
            data.refusal.as_deref(),
        );
        true
    }

    pub(super) fn accept_ui_action(&mut self, id: Option<&str>, session_id: &str) {
        if let Some(entry) = self.ui_actions.iter_mut().find(|entry| {
            Some(entry.status.submission_id.as_str()) == id && entry.session_id == session_id
        }) {
            entry.status.outcome = UiActionOutcome::Accepted;
        }
    }

    pub(super) fn lose_ui_action_receipts(&mut self) {
        for action in &mut self.ui_actions {
            if action.is_pending() {
                action.refuse("receipt_lost", None);
            }
        }
    }

    /// The remote request of `kind` being served, if any.
    pub(super) fn bridge_ask(&self, kind: BridgeKind) -> Option<&BridgeAsk> {
        self.bridge_requests.get(kind)
    }

    /// The remote request of `kind` ended: its slot is free for the next.
    pub(super) fn end_bridge_ask(&mut self, kind: BridgeKind) -> Option<BridgeAsk> {
        self.bridge_requests.take(kind)
    }

    /// Whether a voice turn's transcription is running.
    pub(super) fn voice_turn_running(&self) -> bool {
        self.voice_task.active().is_some()
    }

    /// The op of the turn that started the voice transcription, if one runs.
    pub(super) fn voice_turn_op(&self) -> Option<orbit_core::notice::Op> {
        self.voice_task.ticket().map(|ticket| ticket.op().clone())
    }

    /// Stops the voice transcription, and returns the operation it was
    /// serving, if one was waiting.
    pub(super) fn cancel_voice_turn(&mut self) -> Option<String> {
        self.voice_task.cancel();
        self.voice_operation.take()
    }

    /// The next reply is not read aloud, whatever the settings say.
    pub(super) fn keep_next_reply_silent(&mut self) {
        self.speak_next = false;
    }

    /// The hub's Macs and their links (`devices`), kept for the steps that
    /// name them; those past this Mac's ceiling stay unknown.
    pub(super) fn keep_hub_devices(&mut self, data: &orbit_core::wire::hub::DevicesData) {
        self.hub_devices = Some(orbit_core::hub_devices::device_links(&data.devices));
    }

    /// A `devices` this Mac could not read leaves every Mac unknown: what an
    /// earlier one said may no longer be so. `reason` is the decoder's, which
    /// starts with the event's name (`devices.data…`).
    pub(super) fn forget_hub_devices_on_invalid(&mut self, reason: &str) {
        if reason.starts_with("devices.") {
            self.hub_devices = None;
        }
    }

    /// Keeps one of the hub's warnings, cut to its ceiling; a text already
    /// shown is not shown twice.
    pub(super) fn keep_warning(&mut self, text: &str) {
        let text: String = text.chars().take(MAX_WARNING_CHARS).collect();
        if self.warnings.contains(&text) {
            return;
        }
        if self.warnings.len() == MAX_WARNINGS {
            self.warnings.remove(0);
        }
        self.warnings.push(text);
    }

    pub(super) fn new() -> Self {
        Self {
            bridge_requests: BridgeSlots::default(),
            interaction_response: None,
            interrupted_turns: Default::default(),
            voice_task: ticketed::Ticketed::logical(),
            voice_operation: None,
            background_voice_request: None,
            dropped_voice_turns: 0,
            speech_task: ticketed::Ticketed::logical(),
            speech_voices: BTreeMap::new(),
            speak_next: false,
            speech_paused: false,
            read_aloud: None,
            hub_attachments: None,
            handover_from: None,
            window_attachment: None,
            snapshot_revision: None,
            history_revision: None,
            ui_actions: Default::default(),
            supports_observe: false,
            detached_requests: Default::default(),
            waiting_sessions: BTreeMap::new(),
            waiting_revision: None,
            retry: None,
            warnings: Vec::new(),
            speech_notice_call_id: None,
            presence_locale: None,
            work: None,
            hub_devices: None,
        }
    }
}

impl Runtime {
    /// The agent a turn is for, and whose voice reads its answer: the open
    /// conversation's, or the default one. Only a hub that listed its agents
    /// is told: a 0.9.0 hub refuses the field in `chat.send` and has one
    /// agent anyway.
    pub(super) fn turn_agent_id(&self) -> Option<String> {
        let roster = self.settings.hub_agents.as_ref()?;
        Some(
            self.state
                .agent_id()
                .unwrap_or(roster.default_agent_id())
                .to_owned(),
        )
    }

    /// The agent whose voice reads the open conversation's answers aloud:
    /// its own, or the default agent's when it has none (as the hub falls back).
    pub(super) fn reading_voice(&self) -> String {
        let roster = self.settings.roster();
        let agent_id = self.state.agent_id().unwrap_or(roster.default_agent_id());
        roster.reading_voice(agent_id).to_owned()
    }

    /// The user's turn goes to the hub as `chat.send`.
    pub(super) async fn send_turn_text(
        &mut self,
        id: String,
        text: String,
        voice: Option<orbit_core::wire::hub::ChatVoice>,
        meeting: Option<orbit_core::wire::hub::ChatMeeting>,
        attachments: Vec<String>,
    ) -> Result<()> {
        // The work shown is this turn's from now on: the last
        // turn's never stands for it.
        self.assistant.work.take_if(|work| work.turn_id != id);
        self.assistant.retry = None;
        // The last turn's warnings were about that turn.
        self.assistant.warnings.clear();
        // The turn's id is the Mac's id for the user's message,
        // kept in the hub's row so the app finds their turn by it.
        let params = serde_json::to_value(orbit_core::wire::hub::ChatSendParams {
            text,
            session_id: self.state.session_id().clone(),
            call_active: Some(self.state.durable.voice.call.is_some()),
            client_id: Some(id.clone()),
            voice,
            meeting,
            agent_id: self.turn_agent_id(),
            attachments,
            // The conversation this new one takes over; only its first turn.
            handover_from: if self.state.session_id().is_none() {
                self.assistant.handover_from.take()
            } else {
                None
            },
        })?;
        self.send(hub::command(&id, "chat.send", params)?).await
    }
}
