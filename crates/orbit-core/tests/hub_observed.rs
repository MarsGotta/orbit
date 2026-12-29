//! What the hub says of the open conversation decides which turn and which
//! question stay open on this Mac, one rule at a time. Invented turns.
#![allow(clippy::unwrap_used)]
use orbit_core::notice::{DataValue, Notice, NoticeCode, NoticeKey};
use orbit_core::{
    Approval, Connection, Event, HubObserved, HubTurn, HubTurnState, Message, Question, QueueEvent,
    State, Turn, VoiceTranscriptionFailure, decide,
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

const NOTE: &str = "nota-de-voz";

fn after(state: &State, events: impl IntoIterator<Item = Event>) -> State {
    events.into_iter().fold(state.clone(), |state, event| {
        decide(&state, event, 1).unwrap().state
    })
}

fn stored(id: &str) -> Event {
    Event::VoiceStored {
        id: id.into(),
        duration_ms: 9_000,
    }
}

fn failed(id: &str) -> Event {
    Event::VoiceFailed {
        id: id.into(),
        failure: VoiceTranscriptionFailure::local("voice_transcription_timeout"),
    }
}

/// The hub's turn, sent from another Mac, while it is answered.
fn from_elsewhere() -> HubObserved {
    let mut turn = hub_turn(HubTurnState::Streaming);
    turn.said = Some(said("Pregunta del hub"));
    turned(turn)
}

fn waiting_notes(state: &State) -> Vec<&str> {
    let notes = state.durable.assistant.pending_voice.iter();
    notes
        .filter(|note| note.belongs_to(&state.durable.assistant))
        .map(|note| note.message.id.as_str())
        .collect()
}

fn asked(state: &State) -> Option<&str> {
    let turn = state.durable.assistant.turn.as_ref();
    turn.map(|turn| turn.user.id.as_str())
}

#[test]
fn a_note_the_hub_did_not_take_outlives_the_turn_the_hub_brings() {
    let noted = after(&opened(), [stored(NOTE), failed(NOTE)]);
    let state = seen(&seen(&noted, from_elsewhere()), from_elsewhere());
    assert_eq!(asked(&state), Some(TURN));
    assert_eq!(waiting_notes(&state), [NOTE]);
    let kept = &state.durable.assistant.pending_voice[0].message;
    assert_eq!(
        Some(kept),
        noted.durable.assistant.turn.as_ref().map(|t| &t.user)
    );

    let ended = seen(&state, turned(hub_turn(HubTurnState::Completed)));
    let again = after(&ended, [Event::VoiceRetry { id: NOTE.into() }]);
    assert_eq!(asked(&again), Some(NOTE));
    assert_eq!(waiting_notes(&again), [""; 0]);
    let gone = after(&state, [Event::VoiceDiscard { id: NOTE.into() }]);
    assert_eq!(asked(&gone), Some(TURN));
    assert_eq!(waiting_notes(&gone), [""; 0]);
}

/// The hub's turn is the note itself: it took it, so nothing waits here.
#[test]
fn a_note_the_hub_took_does_not_wait_as_well() {
    let in_the_turn = after(&opened(), [stored(TURN), failed(TURN)]);
    let busy = after(&waiting("turno-anterior"), [stored(TURN)]);
    let ended = Event::Completed {
        request_id: "turno-anterior".into(),
        text: None,
    };
    let behind_a_turn = after(&busy, [ended]);
    assert_eq!(waiting_notes(&behind_a_turn), [TURN]);
    for before in [in_the_turn, behind_a_turn] {
        let state = seen(&before, from_elsewhere());
        assert_eq!(state.durable.assistant.turn, Some(said("Pregunta del hub")));
        assert_eq!(waiting_notes(&state), [""; 0]);
    }
}

/// Its words may come once the hub's turn has ended: they are sent as the
/// note's, which waits no more, and the note then in the turn is kept.
#[test]
fn a_note_being_transcribed_outlives_it_and_is_sent_once() {
    let noted = after(&opened(), [stored(NOTE)]);
    let state = seen(&noted, from_elsewhere());
    assert_eq!(waiting_notes(&state), [NOTE]);
    let discard = Event::VoiceDiscard { id: NOTE.into() };
    assert!(decide(&state, discard, 1).is_err(), "still transcribed");
    let ended = seen(&state, turned(hub_turn(HubTurnState::Completed)));
    let other = after(&ended, [stored("otra-nota"), failed("otra-nota")]);
    let words = Event::SubmitVoice {
        id: NOTE.into(),
        text: "Lo que se dijo".into(),
        duration_ms: 9_000,
    };
    let sent = after(&other, [words]);
    assert_eq!((asked(&sent), active(&sent)), (Some(NOTE), Some(NOTE)));
    assert_eq!(waiting_notes(&sent), ["otra-nota"]);
}

/// As when its own event ends it: the hub kept the queued message.
#[test]
fn a_queued_message_whose_turn_the_hub_ended_leaves_the_queues_count() {
    let write = |id: &str| {
        Event::Queue(QueueEvent::Write {
            id: id.into(),
            text: "Pregunta en cola".into(),
            attachments: Vec::new(),
            voice_in_progress: false,
        })
    };
    let queued = after(&waiting("turno-anterior"), [write(TURN)]);
    let ended = Event::Completed {
        request_id: "turno-anterior".into(),
        text: None,
    };
    let sent = after(&queued, [ended, Event::Queue(QueueEvent::SendNext)]);
    assert_eq!(active(&sent), Some(TURN));
    assert_eq!(sent.durable.assistant.queued_total(), 1);
    let state = seen(&sent, turned(hub_turn(HubTurnState::Completed)));
    assert_eq!(state.durable.assistant.queued_total(), 0);
}
