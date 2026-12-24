#![allow(clippy::expect_used, clippy::unwrap_used)]
//! What the person writes while the agent works waits on this Mac: in the
//! order written, one per turn, in the conversation it was written in, sent
//! now or removed, and back first with the hub's cause when the hub refuses
//! it. Conversations, agents and messages are invented.

use orbit_core::notice::{NoticeCode, NoticeKey};
use orbit_core::refusal::{Operation, Refusal, Resource};
use orbit_core::{
    Connection, DurableState, Effect, Event, MAX_QUEUED_MESSAGES, QueueEvent, State, decide,
};

const AGENT: &str = "agente-sintetico";

fn step(state: &State, event: Event) -> State {
    decide(state, event, 10).unwrap().state
}

fn online() -> State {
    step(&State::default(), Event::Connect(Connection::Online))
}

fn open(state: &State, id: &str) -> State {
    step(
        state,
        Event::OpenSession {
            id: id.into(),
            agent_id: Some(AGENT.into()),
        },
    )
}

fn write(id: &str, text: &str) -> Event {
    Event::Queue(QueueEvent::Write {
        id: id.into(),
        text: text.into(),
        attachments: Vec::new(),
        voice_in_progress: false,
    })
}

/// The open conversation with a turn under way.
fn answering(id: &str) -> State {
    step(
        &open(&online(), "conversacion-a"),
        write(id, "Primera pregunta"),
    )
}

fn queued(state: &State) -> Vec<String> {
    state
        .durable
        .assistant
        .open_conversation_queue()
        .map(|message| message.id.clone())
        .collect()
}

/// The ids of the turns a decision sends.
fn sent(effects: &[Effect]) -> Vec<String> {
    effects
        .iter()
        .filter_map(|effect| match effect {
            Effect::SendText { id, .. } => Some(id.clone()),
            _ => None,
        })
        .collect()
}

fn active(state: &State) -> Option<&str> {
    state.durable.assistant.active_request.as_deref()
}

#[test]
fn a_message_written_during_a_turn_waits_and_without_one_it_goes() {
    let idle = open(&online(), "conversacion-a");
    let decision = decide(&idle, write("m-1", "Hola"), 10).unwrap();
    assert_eq!(sent(&decision.effects), ["m-1"], "without a turn it goes");
    assert!(queued(&decision.state).is_empty());

    let busy = decision.state;
    let decision = decide(&busy, write("m-2", "  Otra cosa  "), 11).unwrap();
    assert!(
        sent(&decision.effects).is_empty(),
        "during a turn nothing goes"
    );
    assert_eq!(queued(&decision.state), ["m-2"]);
    assert_eq!(active(&decision.state), Some("m-1"), "the turn goes on");
    let message = &decision.state.durable.assistant.queue[0];
    assert_eq!(message.text, "Otra cosa", "kept as a turn would send it");
    assert_eq!(message.session_id.as_deref(), Some("conversacion-a"));
    assert_eq!(message.agent_id.as_deref(), Some(AGENT));
}

#[test]
fn a_voice_note_or_a_question_under_way_also_makes_a_message_wait() {
    let idle = open(&online(), "conversacion-a");
    let decision = decide(
        &idle,
        Event::Queue(QueueEvent::Write {
            id: "m-1".into(),
            text: "Mientras transcribe".into(),
            attachments: Vec::new(),
            voice_in_progress: true,
        }),
        10,
    )
    .unwrap();
    assert!(sent(&decision.effects).is_empty());
    assert_eq!(queued(&decision.state), ["m-1"]);
}

#[test]
fn when_the_turn_ends_the_first_goes_and_only_it() {
    for end in ["completed", "failed", "interrupted"] {
        let mut state = answering("m-1");
        for id in ["m-2", "m-3"] {
            state = step(&state, write(id, "En cola"));
        }
        let ended = match end {
            "completed" => Event::Completed {
                request_id: "m-1".into(),
                text: Some("Respuesta".into()),
            },
            "failed" => Event::Failure {
                code: "assistant_rate_limited".into(),
                numbers: Vec::new(),
            },
            _ => Event::Interrupt,
        };
        let state = step(&state, ended);
        assert_eq!(queued(&state), ["m-2", "m-3"], "{end}: nothing left yet");
        assert!(state.durable.queued_ready(), "{end}");
        let decision = decide(&state, Event::Queue(QueueEvent::SendNext), 12).unwrap();
        assert_eq!(sent(&decision.effects), ["m-2"], "{end}: the first, alone");
        assert_eq!(queued(&decision.state), ["m-3"], "{end}");
        assert_eq!(active(&decision.state), Some("m-2"), "{end}");
        assert!(!decision.state.durable.queued_ready(), "{end}");
        let again = decide(&decision.state, Event::Queue(QueueEvent::SendNext), 13).unwrap();
        assert!(sent(&again.effects).is_empty(), "{end}: one per turn");
        assert_eq!(queued(&again.state), ["m-3"], "{end}");
    }
}

#[test]
fn the_queue_keeps_the_order_the_messages_were_written_in() {
    let mut state = answering("m-1");
    for id in ["m-2", "m-3", "m-4"] {
        state = step(&state, write(id, "En cola"));
    }
    let mut order = Vec::new();
    let mut turn = "m-1".to_owned();
    for _ in 0..3 {
        state = step(
            &state,
            Event::Completed {
                request_id: turn.clone(),
                text: Some("Respuesta".into()),
            },
        );
        let decision = decide(&state, Event::Queue(QueueEvent::SendNext), 12).unwrap();
        turn = sent(&decision.effects).remove(0);
        order.push(turn.clone());
        state = decision.state;
    }
    assert_eq!(order, ["m-2", "m-3", "m-4"]);
}

#[test]
fn the_queue_takes_four_and_refuses_the_fifth_with_its_numbers() {
    let mut state = answering("m-1");
    for index in 0..MAX_QUEUED_MESSAGES {
        state = step(&state, write(&format!("q-{index}"), "En cola"));
    }
    assert_eq!(queued(&state).len(), MAX_QUEUED_MESSAGES);
    let refusal = decide(&state, write("q-extra", "Una más"), 11).unwrap_err();
    assert_eq!(
        refusal,
        Refusal::TooMany {
            resource: Resource::QueuedMessage,
            count: 4,
            max: 4,
        }
    );
}

#[test]
fn the_message_the_hub_has_not_kept_yet_counts_toward_the_ceiling() {
    let mut state = answering("m-1");
    state = step(&state, write("m-2", "En cola"));
    state = step(
        &state,
        Event::Completed {
            request_id: "m-1".into(),
            text: None,
        },
    );
    state = step(&state, Event::Queue(QueueEvent::SendNext));
    for id in ["q-1", "q-2", "q-3"] {
        state = step(&state, write(id, "En cola"));
    }
    let refusal = decide(&state, write("q-4", "Una más"), 11).unwrap_err();
    assert_eq!(
        refusal,
        Refusal::TooMany {
            resource: Resource::QueuedMessage,
            count: 4,
            max: 4,
        },
        "m-2 may still come back"
    );
    let kept = step(&state, Event::Queue(QueueEvent::Kept("m-2".into())));
    assert!(decide(&kept, write("q-4", "Una más"), 11).is_ok());
}

#[test]
fn send_now_interrupts_the_turn_and_goes_before_the_others() {
    let mut state = answering("m-1");
    for id in ["m-2", "m-3"] {
        state = step(&state, write(id, "En cola"));
    }
    let decision = decide(
        &state,
        Event::Queue(QueueEvent::SendNow { id: "m-3".into() }),
        12,
    )
    .unwrap();
    let interrupt = decision
        .effects
        .iter()
        .position(|effect| *effect == Effect::Interrupt)
        .expect("the turn is interrupted");
    let send = decision
        .effects
        .iter()
        .position(|effect| matches!(effect, Effect::SendText { id, .. } if id == "m-3"))
        .expect("and the message sent");
    assert!(interrupt < send, "interrupted before it is sent");
    assert_eq!(active(&decision.state), Some("m-3"));
    assert_eq!(queued(&decision.state), ["m-2"]);
}

#[test]
fn send_now_without_a_turn_only_sends_it() {
    let mut state = answering("m-1");
    state = step(&state, write("m-2", "En cola"));
    state = step(&state, Event::Interrupt);
    let decision = decide(
        &state,
        Event::Queue(QueueEvent::SendNow { id: "m-2".into() }),
        12,
    )
    .unwrap();
    assert!(!decision.effects.contains(&Effect::Interrupt));
    assert_eq!(sent(&decision.effects), ["m-2"]);
    assert!(queued(&decision.state).is_empty());
}

#[test]
fn remove_takes_the_message_out_without_sending_it() {
    let mut state = answering("m-1");
    for id in ["m-2", "m-3"] {
        state = step(&state, write(id, "En cola"));
    }
    let decision = decide(
        &state,
        Event::Queue(QueueEvent::Remove { id: "m-2".into() }),
        12,
    )
    .unwrap();
    assert!(decision.effects.is_empty());
    assert_eq!(queued(&decision.state), ["m-3"]);
    assert_eq!(
        decide(
            &decision.state,
            Event::Queue(QueueEvent::Remove { id: "m-2".into() }),
            13
        )
        .unwrap_err(),
        Refusal::NotFound {
            resource: Resource::QueuedMessage
        }
    );
}

/// The queue's first message, sent once the turn `m-1` completed.
fn first_left_the_queue() -> State {
    let mut state = answering("m-1");
    for id in ["m-2", "m-3"] {
        state = step(&state, write(id, "En cola"));
    }
    state = step(
        &state,
        Event::Completed {
            request_id: "m-1".into(),
            text: Some("Respuesta".into()),
        },
    );
    step(&state, Event::Queue(QueueEvent::SendNext))
}

#[test]
fn a_refusal_of_the_hub_puts_it_back_first_with_its_cause_and_holds_the_queue() {
    for code in [
        "session_busy",
        "turn_outcome_unknown",
        "too_many_waiting_turns",
    ] {
        let state = first_left_the_queue();
        assert_eq!(active(&state), Some("m-2"));
        let numbers = if code == "too_many_waiting_turns" {
            vec![(NoticeKey::Count, "5".into()), (NoticeKey::Max, "4".into())]
        } else {
            Vec::new()
        };
        let state = step(
            &state,
            Event::Failure {
                code: code.into(),
                numbers,
            },
        );
        assert_eq!(queued(&state), ["m-2", "m-3"], "{code}: back first");
        let back = &state.durable.assistant.queue[0];
        let cause = back.refused.as_ref().expect("its cause");
        assert_eq!(cause.code, NoticeCode::AssistantFailed, "{code}");
        assert_eq!(
            serde_json::to_value(cause).unwrap()["data"]["code"],
            code,
            "{code}: the hub's own code, never a generic one"
        );
        if code == "too_many_waiting_turns" {
            assert!(cause.data.contains_key(&NoticeKey::Count));
            assert!(cause.data.contains_key(&NoticeKey::Max));
        }
        assert!(
            state.durable.assistant.turn.is_none(),
            "{code}: the hub has no such message, so the thread does not show it"
        );
        assert!(!state.durable.queued_ready(), "{code}: the queue holds");
        let decision = decide(&state, Event::Queue(QueueEvent::SendNext), 13).unwrap();
        assert!(
            sent(&decision.effects).is_empty(),
            "{code}: never by itself"
        );
        // «Enviar ya» sends it again, with its own id.
        let decision = decide(
            &state,
            Event::Queue(QueueEvent::SendNow { id: "m-2".into() }),
            14,
        )
        .unwrap();
        assert_eq!(sent(&decision.effects), ["m-2"], "{code}");
        assert_eq!(queued(&decision.state), ["m-3"], "{code}");
        // «Quitar» lets the rest go.
        let removed = step(
            &state,
            Event::Queue(QueueEvent::Remove { id: "m-2".into() }),
        );
        assert!(removed.durable.queued_ready(), "{code}");
    }
}

#[test]
fn a_message_the_hub_kept_fails_as_any_turn_and_the_queue_goes_on() {
    let state = first_left_the_queue();
    let state = step(&state, Event::Queue(QueueEvent::Kept("m-2".into())));
    let state = step(
        &state,
        Event::Failure {
            code: "assistant_rate_limited".into(),
            numbers: Vec::new(),
        },
    );
    assert_eq!(
        queued(&state),
        ["m-3"],
        "it is in the hub's history, not back"
    );
    assert!(state.durable.queued_ready());
}

#[test]
fn a_message_lost_with_the_link_before_the_hub_kept_it_comes_back_held() {
    let state = first_left_the_queue();
    let state = step(&state, Event::HubDisconnected);
    assert_eq!(queued(&state), ["m-2", "m-3"]);
    assert_eq!(
        state.durable.assistant.queue[0]
            .refused
            .as_ref()
            .map(|cause| cause.code),
        Some(NoticeCode::AssistantTurnLostByDisconnect)
    );
    let back = step(&state, Event::Connect(Connection::Online));
    assert!(!back.durable.queued_ready(), "never resent by itself");
}

#[test]
fn the_queue_survives_a_restart_and_goes_once_online() {
    let mut state = answering("m-1");
    for id in ["m-2", "m-3"] {
        state = step(&state, write(id, "En cola"));
    }
    let saved = serde_json::to_value(&state.durable).unwrap();
    assert_eq!(saved["queued"].as_array().map(Vec::len), Some(2));
    let loaded: DurableState = serde_json::from_value(saved).unwrap();
    let recovered = State::from(loaded.recovered());
    assert!(active(&recovered).is_none(), "the turn is lost, as before");
    assert!(
        recovered
            .durable
            .notice_log
            .records()
            .iter()
            .any(|notice| notice.code == NoticeCode::AssistantTurnLostByRestart)
    );
    assert_eq!(queued(&recovered), ["m-2", "m-3"]);
    assert!(!recovered.durable.queued_ready(), "offline: nothing goes");
    let connected = step(&recovered, Event::Connect(Connection::Online));
    let decision = decide(&connected, Event::Queue(QueueEvent::SendNext), 20).unwrap();
    assert_eq!(sent(&decision.effects), ["m-2"]);
}

#[test]
fn a_state_with_nothing_queued_is_saved_without_the_queue() {
    let saved = serde_json::to_value(&answering("m-1").durable).unwrap();
    assert!(saved.get("queued").is_none());
}

#[test]
fn nothing_leaves_the_queue_during_the_privacy_stop() {
    let mut state = answering("m-1");
    state = step(&state, write("m-2", "En cola"));
    let stopped = step(&state, Event::PrivacyStop);
    assert_eq!(queued(&stopped), ["m-2"], "kept");
    assert!(!stopped.durable.queued_ready());
    let decision = decide(&stopped, Event::Queue(QueueEvent::SendNext), 12).unwrap();
    assert!(sent(&decision.effects).is_empty());
    assert!(matches!(
        decide(&stopped, write("m-3", "Otra"), 12).unwrap_err(),
        Refusal::PrivacyStopped { .. }
    ));
    assert!(matches!(
        decide(
            &stopped,
            Event::Queue(QueueEvent::SendNow { id: "m-2".into() }),
            12
        )
        .unwrap_err(),
        Refusal::PrivacyStopped { .. }
    ));
}

#[test]
fn each_message_goes_in_its_own_conversation() {
    let mut state = answering("m-1");
    state = step(&state, write("a-2", "Para la conversación A"));
    let other = open(&state, "conversacion-b");
    assert!(queued(&other).is_empty(), "B shows none of A's");
    assert!(!other.durable.queued_ready(), "and sends none of them");
    assert_eq!(
        decide(
            &other,
            Event::Queue(QueueEvent::SendNow { id: "a-2".into() }),
            12
        )
        .unwrap_err(),
        Refusal::NotFound {
            resource: Resource::QueuedMessage
        }
    );
    let other = step(&other, write("b-1", "Para la conversación B"));
    assert_eq!(active(&other), Some("b-1"), "B had nothing waiting");
    let other = step(&other, write("b-2", "Otra para B"));
    let other = step(
        &other,
        Event::Completed {
            request_id: "b-1".into(),
            text: None,
        },
    );
    let decision = decide(&other, Event::Queue(QueueEvent::SendNext), 13).unwrap();
    assert_eq!(sent(&decision.effects), ["b-2"]);
    let back = open(&decision.state, "conversacion-a");
    assert_eq!(queued(&back), ["a-2"]);
    let decision = decide(&back, Event::Queue(QueueEvent::SendNext), 14).unwrap();
    assert_eq!(sent(&decision.effects), ["a-2"]);
}

#[test]
fn a_new_conversation_named_by_its_first_turn_takes_what_was_written_in_it() {
    let fresh = step(
        &online(),
        Event::NewSession {
            agent_id: Some(AGENT.into()),
        },
    );
    let state = step(&fresh, write("n-1", "Primera"));
    let state = step(&state, write("n-2", "Segunda"));
    let state = step(
        &state,
        Event::Session {
            id: "conversacion-nueva".into(),
            agent_id: Some(AGENT.into()),
        },
    );
    assert_eq!(
        state.durable.assistant.queue[0].session_id.as_deref(),
        Some("conversacion-nueva")
    );
    assert_eq!(queued(&state), ["n-2"]);
}

#[test]
fn a_conversation_the_hub_lost_takes_its_queue_to_the_new_one_held() {
    let state = first_left_the_queue();
    let state = step(
        &state,
        Event::Failure {
            code: "session_not_found".into(),
            numbers: Vec::new(),
        },
    );
    assert!(state.durable.session_id().is_none());
    assert_eq!(queued(&state), ["m-2", "m-3"], "shown in the new one");
    assert!(!state.durable.queued_ready(), "held for the person");
}

#[test]
fn send_now_waits_for_a_voice_note_being_recorded_or_transcribed() {
    let mut state = answering("m-1");
    state = step(&state, write("m-2", "En cola"));
    let state = step(
        &state,
        Event::Completed {
            request_id: "m-1".into(),
            text: None,
        },
    );
    let transcribing = step(
        &state,
        Event::VoiceStored {
            id: "nota-1".into(),
            duration_ms: 2_000,
        },
    );
    assert!(
        !transcribing.durable.queued_ready(),
        "the note's turn is first"
    );
    assert_eq!(
        decide(
            &transcribing,
            Event::Queue(QueueEvent::SendNow { id: "m-2".into() }),
            12
        )
        .unwrap_err(),
        Refusal::Busy {
            operation: Operation::VoiceTranscription,
            retry_after_ms: None
        }
    );
}

#[test]
fn another_conversations_message_is_counted_apart_and_removed_from_here() {
    let mut state = answering("m-1");
    state = step(&state, write("a-2", "Para la conversación A"));
    let other = open(&state, "conversacion-b");
    let elsewhere: Vec<_> = other
        .durable
        .assistant
        .queue_elsewhere()
        .map(|message| message.id.clone())
        .collect();
    assert_eq!(elsewhere, ["a-2"], "B knows A's message waits");
    assert!(queued(&other).is_empty());
    let removed = step(
        &other,
        Event::Queue(QueueEvent::Remove { id: "a-2".into() }),
    );
    assert!(removed.durable.assistant.queue.is_empty(), "removed from B");
    assert_eq!(removed.durable.assistant.queued_total(), 0);
    assert_eq!(
        decide(
            &removed,
            Event::Queue(QueueEvent::Remove { id: "a-2".into() }),
            13
        )
        .unwrap_err(),
        Refusal::NotFound {
            resource: Resource::QueuedMessage
        }
    );
}
