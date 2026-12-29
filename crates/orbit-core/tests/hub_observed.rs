//! What the hub says of the open conversation decides which turn and which
//! question stay open on this Mac, one rule at a time. Invented turns.
#![allow(clippy::unwrap_used)]
use orbit_core::notice::{DataValue, Notice, NoticeCode, NoticeKey};
use orbit_core::{
    Approval, Connection, Event, HubObserved, HubTurn, HubTurnState, Message, Question, State,
    Turn, decide,
};

const OPEN: &str = "conversacion-abierta";
const TURN: &str = "turno-del-hub";

/// With a conversation open and nothing under way in it.
fn opened() -> State {
    let named = Event::Session {
        id: OPEN.into(),
        agent_id: None,
    };
    let online = decide(&State::default(), Event::Connect(Connection::Online), 0).unwrap();
    decide(&online.state, named, 0).unwrap().state
}

/// The same, with the turn `id` sent from here.
fn waiting(id: &str) -> State {
    let sent = Event::Submit {
        id: id.into(),
        text: "Pregunta sintética".into(),
        attachments: Vec::new(),
    };
    decide(&opened(), sent, 0).unwrap().state
}

fn question(request_id: &str, asked: &[&str]) -> Approval {
    Approval {
        request_id: request_id.into(),
        description: "¿Seguimos?".into(),
        clarification: !asked.is_empty(),
        choices: Vec::new(),
        questions: asked
            .iter()
            .map(|qid| Question {
                qid: (*qid).into(),
                question: "¿Cuál?".into(),
                choices: Vec::new(),
                multi_select: false,
            })
            .collect(),
        deletes: None,
    }
}

fn said(text: &str) -> Turn {
    Turn {
        user: Message {
            id: TURN.into(),
            role: "user".into(),
            text: text.into(),
            complete: true,
            at_ms: 0,
            voice: None,
            attachments: Vec::new(),
        },
        answer: None,
    }
}

fn hub_turn(state: HubTurnState) -> HubTurn {
    HubTurn {
        session_id: OPEN.into(),
        turn_id: Some(TURN.into()),
        state,
        interrupted: false,
        said: None,
        question: None,
        questions: 0,
    }
}

fn turned(turn: HubTurn) -> HubObserved {
    HubObserved::Turn(Box::new(turn))
}

fn seen(state: &State, observed: HubObserved) -> State {
    let event = Event::HubObserved(observed);
    decide(state, event, 1).unwrap().state
}

fn active(state: &State) -> Option<&str> {
    state.durable.assistant.active_request.as_deref()
}

fn open_question(state: &State) -> Option<&Approval> {
    state.durable.assistant.pending_approval.as_ref()
}

/// The notices said from `before` to `after`.
fn told(before: &State, after: &State) -> Vec<Notice> {
    let old = before.durable.notice_log.records().len();
    after.durable.notice_log.records()[old..].to_vec()
}

fn codes(before: &State, after: &State) -> Vec<NoticeCode> {
    let told = told(before, after);
    told.iter().map(|notice| notice.code).collect()
}

#[test]
fn only_a_turn_that_may_still_answer_is_open() {
    for (state, open) in [
        (HubTurnState::Idle, false),
        (HubTurnState::Submitting, true),
        (HubTurnState::Streaming, true),
        (HubTurnState::Interrupting, false),
        (HubTurnState::Completed, false),
        (HubTurnState::Failed, false),
        (HubTurnState::OutcomeUnknown, false),
    ] {
        let after = seen(&opened(), turned(hub_turn(state)));
        assert_eq!(active(&after), open.then_some(TURN), "{state:?}");
        let after = seen(&waiting(TURN), turned(hub_turn(state)));
        assert_eq!(active(&after), open.then_some(TURN), "{state:?}");
        // The person interrupted it here: it does not come back.
        let mut interrupted = hub_turn(state);
        interrupted.interrupted = true;
        interrupted.question = Some(question("pregunta", &[]));
        let after = seen(&opened(), turned(interrupted));
        assert_eq!((active(&after), open_question(&after)), (None, None));
    }
}

#[test]
fn another_conversation_or_another_turn_changes_nothing() {
    let before = waiting("turno-nuevo");
    for state in [HubTurnState::Streaming, HubTurnState::Completed] {
        let older = hub_turn(state);
        assert_eq!(seen(&before, turned(older.clone())), before);
        let mut nameless = older;
        nameless.turn_id = None;
        assert_eq!(seen(&before, turned(nameless)), before);
    }
    let mut elsewhere = hub_turn(HubTurnState::Streaming);
    elsewhere.session_id = "otra-conversacion".into();
    let before = opened();
    assert_eq!(seen(&before, turned(elsewhere)), before);
}

#[test]
fn an_open_turn_brings_its_question_and_what_was_said() {
    let before = opened();
    let mut turn = hub_turn(HubTurnState::Streaming);
    turn.said = Some(said("Pregunta del hub"));
    turn.question = Some(question("pregunta", &[]));
    turn.questions = 3;
    let after = seen(&before, turned(turn));
    assert_eq!(active(&after), Some(TURN));
    assert_eq!(open_question(&after).unwrap().request_id, "pregunta");
    assert_eq!(after.durable.assistant.turn, Some(said("Pregunta del hub")));
    let told = told(&before, &after);
    assert_eq!(told.len(), 1);
    assert_eq!(told[0].code, NoticeCode::ApprovalsRecovered);
    assert_eq!(told[0].data[&NoticeKey::Count], DataValue::Int(3));

    // The next one, without a question, closes it, says nothing, and
    // leaves what was said.
    let last = seen(&after, turned(hub_turn(HubTurnState::Streaming)));
    assert_eq!(open_question(&last), None);
    assert_eq!(last.durable.assistant.turn, after.durable.assistant.turn);
    assert_eq!(codes(&after, &last), []);
}

#[test]
fn the_end_of_a_turn_takes_its_question_and_leaves_what_was_said() {
    let mut turn = hub_turn(HubTurnState::Streaming);
    turn.question = Some(question("pregunta", &[]));
    let open = seen(&waiting(TURN), turned(turn));
    let here = open.durable.assistant.turn.clone();
    assert!(here.is_some());
    for (state, said) in [
        (HubTurnState::Completed, vec![]),
        (HubTurnState::Failed, vec![]),
        (
            HubTurnState::OutcomeUnknown,
            vec![NoticeCode::AssistantOutcomeUnknown],
        ),
    ] {
        let after = seen(&open, turned(hub_turn(state)));
        assert_eq!((active(&after), open_question(&after)), (None, None));
        assert_eq!(after.durable.assistant.turn, here);
        assert_eq!(codes(&open, &after), said, "{state:?}");
    }
    // With nobody waiting for the answer, nothing is uncertain.
    let idle = opened();
    let unknown = hub_turn(HubTurnState::OutcomeUnknown);
    assert_eq!(seen(&idle, turned(unknown)), idle);
}

#[test]
fn an_answer_closes_only_what_the_hub_took() {
    let with = |question| {
        let mut turn = hub_turn(HubTurnState::Streaming);
        turn.question = Some(question);
        seen(&opened(), turned(turn))
    };
    let answered = |remaining: &[&str], taken| HubObserved::Answered {
        request_id: "pregunta".into(),
        remaining: remaining.iter().map(|qid| (*qid).into()).collect(),
        taken,
    };
    let whole = || question("pregunta", &[]);
    let two = || question("pregunta", &["sala", "hora"]);
    let applied = NoticeCode::ApprovalApplied;
    let expired = NoticeCode::ApprovalExpired;
    for (asked, receipt, left, said) in [
        (whole(), answered(&[], true), None, applied),
        (whole(), answered(&[], false), None, expired),
        (
            two(),
            answered(&["hora"], true),
            Some(question("pregunta", &["hora"])),
            applied,
        ),
        (two(), answered(&[], true), None, applied),
        // Too late for one is too late for all of them.
        (two(), answered(&["hora"], false), None, expired),
        // The hub has another question open by now.
        (
            question("otra", &[]),
            answered(&[], true),
            Some(question("otra", &[])),
            applied,
        ),
    ] {
        let before = with(asked);
        let after = seen(&before, receipt.clone());
        assert_eq!(open_question(&after), left.as_ref(), "{receipt:?}");
        assert_eq!(codes(&before, &after), [said], "{receipt:?}");
        assert_eq!(active(&after), Some(TURN), "{receipt:?}");
    }
}
