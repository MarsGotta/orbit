//! One field at a time, what its change asks of the disk. Conversations,
//! recordings and texts are invented.
use super::*;
use crate::model::{Approval, Connection, VoiceNote};
use crate::privacy_stop::StopRequester;
use crate::{PendingVoiceNote, QueuedMessage};

fn message(id: &str, voice: Option<VoiceNote>) -> Message {
    Message {
        id: id.into(),
        role: "user".into(),
        text: "Una pregunta sintética".into(),
        complete: true,
        at_ms: 1,
        voice,
        attachments: Vec::new(),
    }
}

fn voice_turn(voice: VoiceNote) -> Option<Turn> {
    Some(Turn {
        user: message("nota", Some(voice)),
        answer: None,
    })
}

fn written_turn(text: &str, answer: Option<&str>) -> Option<Turn> {
    let mut user = message("turno", None);
    user.text = text.into();
    let answer = answer.map(|text| {
        let mut answer = message("turno:assistant", None);
        answer.role = "assistant".into();
        answer.text = text.into();
        answer
    });
    Some(Turn { user, answer })
}

/// A state whose every part has something, so a change is never the first.
fn saved() -> DurableState {
    let mut state = DurableState::default();
    state.assistant.session_id = Some("conversacion".into());
    state.assistant.turn = written_turn("Hola", None);
    state.set_notice(NoticeCode::SessionOpened);
    state
}

/// What `change`, alone, asks of the disk.
fn asks(change: impl FnOnce(&mut DurableState)) -> Saving {
    let saved = saved();
    let mut state = saved.clone();
    change(&mut state);
    assert_ne!(state, saved, "the change changed nothing");
    state.saving_since(&saved)
}

#[test]
fn an_unchanged_state_asks_nothing() {
    assert_eq!(saved().saving_since(&saved()), Saving::Nothing);
}

#[test]
fn the_privacy_stop_who_asked_for_it_and_the_generation_go_before() {
    assert_eq!(asks(|state| state.privacy.stopped = true), Saving::Before);
    assert_eq!(asks(|state| state.privacy.generation = 7), Saving::Before);
    assert_eq!(
        asks(|state| state.privacy.stop_by = Some(StopRequester::User)),
        Saving::Before
    );
}

#[test]
fn the_link_the_conversation_and_its_agent_go_before() {
    assert_eq!(
        asks(|state| state.link.connection = Connection::Online),
        Saving::Before
    );
    assert_eq!(
        asks(|state| state.assistant.session_id = Some("otra".into())),
        Saving::Before
    );
    assert_eq!(
        asks(|state| state.assistant.agent_id = Some("agente".into())),
        Saving::Before
    );
}

#[test]
fn the_agents_question_goes_before_asked_replaced_or_gone() {
    let question = Approval {
        request_id: "permiso".into(),
        description: "Una orden sintética".into(),
        clarification: false,
        choices: Vec::new(),
        questions: Vec::new(),
        deletes: None,
    };
    assert_eq!(
        asks(|state| state.assistant.pending_approval = Some(question.clone())),
        Saving::Before
    );
    let mut asked = saved();
    asked.assistant.pending_approval = Some(question.clone());
    let mut another = asked.clone();
    another.assistant.pending_approval = Some(Approval {
        request_id: "otro-permiso".into(),
        ..question
    });
    assert_eq!(another.saving_since(&asked), Saving::Before);
    assert_eq!(saved().saving_since(&asked), Saving::Before);
}

#[test]
fn the_queue_goes_before() {
    let queued = QueuedMessage {
        id: "en-cola".into(),
        text: "Otra pregunta".into(),
        attachments: Vec::new(),
        at_ms: 2,
        session_id: None,
        agent_id: None,
        refused: None,
    };
    assert_eq!(
        asks(|state| state.assistant.queue.push(queued)),
        Saving::Before
    );
}

#[test]
fn the_voice_notes_waiting_for_the_hub_go_before() {
    let note = PendingVoiceNote {
        message: message("nota-en-espera", Some(VoiceNote::default())),
        conversation: None,
    };
    assert_eq!(
        asks(|state| state.assistant.pending_voice.push(note)),
        Saving::Before
    );
}

#[test]
fn the_turns_voice_note_goes_before_when_kept_heard_failed_or_gone() {
    assert_eq!(
        asks(|state| state.assistant.turn = voice_turn(VoiceNote::default())),
        Saving::Before,
        "kept"
    );
    let mut saved = saved();
    saved.assistant.turn = voice_turn(VoiceNote::default());
    for (what, turn) in [
        (
            "heard",
            voice_turn(VoiceNote {
                transcript: Some("Una pregunta".into()),
                ..VoiceNote::default()
            }),
        ),
        (
            "failed",
            voice_turn(VoiceNote {
                failure: Some(crate::VoiceTranscriptionFailure::local("sintetico")),
                ..VoiceNote::default()
            }),
        ),
        ("gone", None),
    ] {
        let mut state = saved.clone();
        state.assistant.turn = turn;
        assert_eq!(state.saving_since(&saved), Saving::Before, "{what}");
    }
}

#[test]
fn the_recording_what_is_thrown_away_and_the_call_go_before() -> Result<(), serde_json::Error> {
    let recording = serde_json::from_value(serde_json::json!({
        "id": "reunion", "title": "Reunión sintética", "started_at_ms": 1,
        "expires_at_ms": 2, "application_pid": null, "phase": "recording",
        "sealed_chunks": 0, "gaps": 0,
    }))?;
    assert_eq!(
        asks(|state| state.capture.recording = Some(recording)),
        Saving::Before
    );
    assert_eq!(
        asks(|state| state.capture.discarding = Some("reunion".into())),
        Saving::Before
    );
    let call = crate::voice::CallState {
        id: "llamada".into(),
        origin: crate::voice::CallOrigin::App,
        phase: crate::voice::CallPhase::Listening,
        started_at_ms: 1,
        expires_at_ms: 2,
        turns: 0,
        ceiling_notice_given: false,
    };
    assert_eq!(asks(|state| state.voice.call = Some(call)), Saving::Before);
    Ok(())
}

#[test]
fn a_notice_and_the_request_in_flight_go_soon() {
    assert_eq!(
        asks(|state| state.set_notice(NoticeCode::HubProblem)),
        Saving::Soon
    );
    // The same notice said again is another one: its sequence says so.
    assert_eq!(
        asks(|state| state.set_notice(NoticeCode::SessionOpened)),
        Saving::Soon
    );
    assert_eq!(
        asks(|state| state.assistant.active_request = Some("turno".into())),
        Saving::Soon
    );
}

#[test]
fn a_notice_said_before_the_answers_own_lines_still_goes_soon() {
    assert_eq!(
        asks(|state| {
            state.set_notice(NoticeCode::HubProblem);
            state.set_notice(NoticeCode::AssistantResponding);
        }),
        Saving::Soon
    );
}

#[test]
fn the_answer_the_written_text_and_the_answers_own_lines_ask_nothing() {
    assert_eq!(
        asks(|state| state.assistant.turn = written_turn("Hola", Some("Buenos"))),
        Saving::Nothing
    );
    assert_eq!(
        asks(|state| state.assistant.turn = written_turn("Otra cosa", None)),
        Saving::Nothing
    );
    for code in [
        NoticeCode::AssistantResponding,
        NoticeCode::AssistantProgress,
    ] {
        assert_eq!(asks(|state| state.set_notice(code)), Saving::Nothing);
    }
}

#[test]
fn what_a_restart_clears_or_counts_again_asks_nothing() {
    assert_eq!(
        asks(|state| state.voice.voice_active = true),
        Saving::Nothing
    );
    assert_eq!(
        asks(|state| state.capabilities.native_helper = true),
        Saving::Nothing
    );
    assert_eq!(
        asks(|state| state.assistant.queue_sent = Some("turno".into())),
        Saving::Nothing
    );
    assert_eq!(asks(|state| state.pending_jobs = 3), Saving::Nothing);
}

#[test]
fn the_most_demanding_change_decides() {
    assert_eq!(
        asks(|state| {
            state.set_notice(NoticeCode::HubProblem);
            state.privacy.stopped = true;
        }),
        Saving::Before
    );
}
