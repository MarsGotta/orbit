//! What the hub says of the open conversation, and what stays open here:
//! which turn is under way and which question waits for an answer. Both are
//! the hub's; the Mac adopts them and decides only what it shows.
use super::AssistantState;
use crate::model::{Approval, Turn};
use crate::notice::{Notice, NoticeCode, NoticeKey};
use crate::transition::Step;
use serde::Deserialize;

/// Where the hub has a conversation's turn (`status` in `state.snapshot`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum HubTurnState {
    Idle,
    Submitting,
    Streaming,
    Interrupting,
    Completed,
    Failed,
    OutcomeUnknown,
}

/// A conversation's turn as the hub has it. The question and what was said
/// matter only while it is open.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HubTurn {
    pub session_id: String,
    pub turn_id: Option<String>,
    pub state: HubTurnState,
    /// The person interrupted this turn on this Mac.
    pub interrupted: bool,
    /// What was said in it, when the hub sends it.
    pub said: Option<Turn>,
    /// Its first question, and how many it has.
    pub question: Option<Approval>,
    pub questions: usize,
}

impl HubTurnState {
    /// Whether the hub may still bring an answer to this conversation.
    pub fn may_answer(self) -> bool {
        match self {
            Self::Submitting | Self::Streaming => true,
            // The person has already interrupted it: a late answer is the
            // one they chose not to have.
            Self::Interrupting => false,
            Self::Idle | Self::Completed | Self::Failed => false,
            // The hub ends the turn here and forbids sending it again: no
            // answer is known to be this conversation's.
            Self::OutcomeUnknown => false,
        }
    }
}

impl HubTurn {
    /// Whether its answer is still awaited here.
    pub fn is_open(&self) -> bool {
        self.state.may_answer() && !self.interrupted
    }
}

/// What the hub says of the conversation without being its answer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum HubObserved {
    Turn(Box<HubTurn>),
    /// Its receipt for the answer to the question `request_id`: taken, or
    /// too late (the question had expired). `remaining` names the questions
    /// of that request still without one.
    Answered {
        request_id: String,
        remaining: Vec<String>,
        taken: bool,
    },
}

impl AssistantState {
    /// Whether the turn under way here is another than `turn_id`: what the
    /// hub said was sent before it heard of the one here.
    pub fn awaits_another_turn(&self, turn_id: Option<&str>) -> bool {
        self.active_request
            .as_deref()
            .is_some_and(|active| turn_id != Some(active))
    }
}

pub(in crate::transition) fn hub_observed(
    assistant: &mut AssistantState,
    observed: HubObserved,
    cx: &mut Step,
) {
    match observed {
        HubObserved::Turn(turn) => hub_turn(assistant, *turn, cx),
        HubObserved::Answered {
            request_id,
            remaining,
            taken,
        } => answered(assistant, &request_id, &remaining, taken, cx),
    }
}

fn hub_turn(assistant: &mut AssistantState, turn: HubTurn, cx: &mut Step) {
    if assistant.session_id.as_deref() != Some(&turn.session_id)
        || assistant.awaits_another_turn(turn.turn_id.as_deref())
    {
        return;
    }
    if !turn.is_open() {
        if turn.state == HubTurnState::OutcomeUnknown && assistant.turn_in_flight() {
            // Otherwise the last thing said would stay «Deimos está
            // pensando…» for a turn the hub will never finish.
            cx.say(NoticeCode::AssistantOutcomeUnknown);
        }
        assistant.active_request = None;
        assistant.pending_approval = None;
        return;
    }
    assistant.active_request = turn.turn_id;
    if turn.said.is_some() {
        assistant.turn = turn.said;
    }
    assistant.pending_approval = turn.question;
    if assistant.question_pending() {
        cx.say(Notice::new(NoticeCode::ApprovalsRecovered).with(NoticeKey::Count, turn.questions));
    }
}

fn answered(
    assistant: &mut AssistantState,
    request_id: &str,
    remaining: &[String],
    taken: bool,
    cx: &mut Step,
) {
    let pending = &mut assistant.pending_approval;
    if let Some(approval) = pending.as_mut().filter(|a| a.request_id == request_id) {
        // One of several questions answered: the others stay open, as the
        // hub's next snapshot will also say.
        approval
            .questions
            .retain(|question| remaining.contains(&question.qid));
        if !taken || approval.questions.is_empty() {
            *pending = None;
        }
    }
    cx.say(if taken {
        NoticeCode::ApprovalApplied
    } else {
        NoticeCode::ApprovalExpired
    });
}
