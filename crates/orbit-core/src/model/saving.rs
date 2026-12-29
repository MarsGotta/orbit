//! What a change of the saved state asks of the disk: compared part by part
//! with the state last handed to it. Every part is taken apart without `..`,
//! so a new field does not compile until someone decides what losing it to a
//! sudden end costs.
use super::{DurableState, Message, Turn};
use crate::notice::{Notice, NoticeCode, NoticeLog};
use crate::transition::{AssistantState, CaptureState, HubLinkState, PrivacyState, VoiceState};

/// When a changed state goes to the disk, least demanding first.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Saving {
    /// Nothing a restart would miss.
    Nothing,
    /// Without waiting: a sudden end may lose the last second of it.
    Soon,
    /// Before anything the change causes: losing it is losing data or
    /// authority.
    Before,
}

impl DurableState {
    /// What going from `saved` to this state asks of the disk.
    pub fn saving_since(&self, saved: &Self) -> Saving {
        let Self {
            // A constant of the format.
            schema: _,
            privacy,
            link,
            assistant,
            capture,
            voice,
            // The helper's observations: a restart asks it again.
            capabilities: _,
            // Every notice said is also recorded in the log, compared below.
            notice: _,
            notice_log,
            // Counted again from the store each second.
            pending_jobs: _,
        } = self;
        [
            privacy.saving_since(&saved.privacy),
            link.saving_since(&saved.link),
            assistant.saving_since(&saved.assistant),
            capture.saving_since(&saved.capture),
            voice.saving_since(&saved.voice),
            soon(newest(notice_log) != newest(&saved.notice_log)),
        ]
        .into_iter()
        .fold(Saving::Nothing, Saving::max)
    }
}

impl PrivacyState {
    fn saving_since(&self, saved: &Self) -> Saving {
        let Self {
            generation,
            stopped,
            stop_by,
        } = self;
        before(
            *generation != saved.generation
                || *stopped != saved.stopped
                || *stop_by != saved.stop_by,
        )
    }
}

impl HubLinkState {
    fn saving_since(&self, saved: &Self) -> Saving {
        let Self { connection } = self;
        before(*connection != saved.connection)
    }
}

impl AssistantState {
    fn saving_since(&self, saved: &Self) -> Saving {
        let Self {
            session_id,
            agent_id,
            active_request,
            turn,
            pending_voice,
            pending_approval,
            queue,
            // Not written: a restart loses the turn it belongs to.
            queue_sent: _,
        } = self;
        before(
            *session_id != saved.session_id
                || *agent_id != saved.agent_id
                || voice_message(turn.as_ref()) != voice_message(saved.turn.as_ref())
                || *pending_voice != saved.pending_voice
                || *pending_approval != saved.pending_approval
                || *queue != saved.queue,
        )
        // Lost, a restart does not say that it cut a turn; the turn itself
        // is the hub's.
        .max(soon(*active_request != saved.active_request))
    }
}

impl CaptureState {
    fn saving_since(&self, saved: &Self) -> Saving {
        let Self {
            recording,
            discarding,
        } = self;
        before(*recording != saved.recording || *discarding != saved.discarding)
    }
}

impl VoiceState {
    fn saving_since(&self, saved: &Self) -> Saving {
        let Self {
            // A restart never finds a voice note still being recorded.
            voice_active: _,
            call,
        } = self;
        before(*call != saved.call)
    }
}

/// The turn's message while it is a voice note, whose audio this Mac keeps.
/// Written text and the answer as it arrives are the hub's.
fn voice_message(turn: Option<&Turn>) -> Option<&Message> {
    let Turn { user, answer: _ } = turn?;
    Some(user).filter(|message| message.voice.is_some())
}

/// The newest notice worth a write. The lines about an answer on its way are
/// part of that answer, not of what a restart has to tell.
fn newest(log: &NoticeLog) -> Option<&Notice> {
    log.records().iter().rev().find(|notice| {
        !matches!(
            notice.code,
            NoticeCode::AssistantResponding | NoticeCode::AssistantProgress
        )
    })
}

fn before(changed: bool) -> Saving {
    if changed {
        Saving::Before
    } else {
        Saving::Nothing
    }
}

fn soon(changed: bool) -> Saving {
    if changed {
        Saving::Soon
    } else {
        Saving::Nothing
    }
}

#[cfg(test)]
mod tests;
