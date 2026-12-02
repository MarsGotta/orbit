use orbit_core::authority::AuthorityChange;
use orbit_core::notice::NoticeCode;
use orbit_core::privacy_stop::StopRequester;
use orbit_core::{CallPhase, Connection, Effect, Event, State, decide};

fn active_call() -> Result<State, serde_json::Error> {
    serde_json::from_str(include_str!("fixtures/durable/call.json"))
}

#[test]
fn a_privacy_stop_ends_the_call_before_stopping_other_capture()
-> Result<(), Box<dyn std::error::Error>> {
    let active = active_call()?;
    assert!(active.durable.voice.call.is_some());
    for (event, requester) in [
        (Event::PrivacyStop, Some(StopRequester::User)),
        (Event::HelperLatched, None),
    ] {
        let decision = decide(&active, event, 1_790_000_002_000)?;
        assert_eq!(
            decision.effects,
            [
                Effect::StopCall,
                Effect::StopCapture,
                Effect::StopPlayback,
                Effect::Interrupt,
                Effect::CancelNetwork,
            ]
        );
        assert_eq!(decision.authority_change, Some(AuthorityChange::UserStop));
        assert!(decision.state.durable.voice.call.is_none());
        assert!(decision.state.privacy_stopped());
        assert_eq!(decision.state.privacy_stop_by(), requester);
    }
    Ok(())
}

#[test]
fn starting_a_call_turn_advances_the_count_and_marks_the_user_speaking()
-> Result<(), Box<dyn std::error::Error>> {
    let waiting = decide(
        &active_call()?,
        Event::CallPhase(CallPhase::Waiting),
        1_790_000_002_000,
    )?
    .state;
    let call = waiting.durable.voice.call.as_ref().ok_or("active call")?;
    assert_eq!((call.phase, call.turns), (CallPhase::Waiting, 1));

    let speaking = decide(&waiting, Event::CallTurnStarted, 1_790_000_003_000)?.state;
    let call = speaking.durable.voice.call.ok_or("active call")?;
    assert_eq!((call.phase, call.turns), (CallPhase::UserSpeaking, 2));
    Ok(())
}

#[test]
fn losing_the_hub_ends_the_call_and_names_the_connection_loss()
-> Result<(), Box<dyn std::error::Error>> {
    let decision = decide(&active_call()?, Event::HubDisconnected, 1_790_000_002_000)?;
    assert_eq!(
        decision.state.notice_code(),
        Some(NoticeCode::CallStoppedByConnection)
    );
    assert_eq!(
        decision.effects,
        [Effect::StopCall, Effect::StopPlayback, Effect::Interrupt]
    );
    assert_eq!(
        decision.authority_change,
        Some(AuthorityChange::HubDisconnected)
    );
    assert_eq!(decision.state.connection(), Connection::Offline);
    assert!(decision.state.durable.voice.call.is_none());
    assert!(!decision.state.privacy_stopped());
    Ok(())
}
