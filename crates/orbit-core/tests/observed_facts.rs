//! What the daemon observes and cannot refuse goes through the kernel's
//! synchronous entry, which admits only events with no effect and no change
//! of authority: none of these may ever have one. And what a recording counts
//! of its own audio, by track and in total. Recordings are invented.
#![allow(clippy::unwrap_used)]
use orbit_core::calendar::CalendarAuthorization;
use orbit_core::failure::DegradedKind;
use orbit_core::microphone_mute::{MAX_MUTED_SPANS, MutedSpan};
use orbit_core::protocol::MeetingAudio;
use orbit_core::{
    CallOrigin, CallPhase, CaptureGap, Connection, Event, HelperCapability, HubObserved, HubTurn,
    HubTurnState, PermissionState, Recording, SealedChunk, SealedRecord, State, TrackProgress,
    VoiceTranscriptionFailure, decide,
};

const RECORDING: &str = "reunion-sintetica";
const BEGAN_MS: i64 = 1_000;

fn after(state: &State, events: impl IntoIterator<Item = Event>) -> State {
    events.into_iter().fold(state.clone(), |state, event| {
        decide(&state, event, BEGAN_MS).unwrap().state
    })
}

fn permissions(state: PermissionState) -> Event {
    Event::PermissionObserved {
        microphone: state,
        screen: state,
        accessibility: state,
        calendar: CalendarAuthorization::Denied,
    }
}

fn ready() -> State {
    let mut state = State::default();
    state.set_voice_processing_supported(true);
    after(
        &state,
        [
            Event::Connect(Connection::Online),
            Event::HelperReady,
            permissions(PermissionState::Granted),
        ],
    )
}

/// Recording the microphone and the system's audio.
fn recording() -> State {
    let start = Event::StartMeeting {
        id: RECORDING.into(),
        title: "Reunión sintética".into(),
        audio: MeetingAudio::System,
    };
    after(&ready(), [start, Event::CaptureStarted])
}

fn chunk(recording_id: &str, track: &str, started_at_ms: i64) -> SealedChunk {
    SealedChunk {
        recording_id: recording_id.into(),
        track: track.into(),
        started_at_ms,
    }
}

fn sealed(recording_id: &str, track: &str, started_at_ms: i64) -> Event {
    Event::ChunksSealed(vec![chunk(recording_id, track, started_at_ms)])
}

fn lost(track: &str) -> Event {
    Event::CaptureGap(CaptureGap::Track {
        recording_id: RECORDING.into(),
        track: track.into(),
    })
}

fn declared(track: &str) -> Event {
    Event::CaptureGap(CaptureGap::Declared {
        recording_id: RECORDING.into(),
        track: track.into(),
    })
}

fn track(name: &str, sealed_chunks: u64, gaps: u64, last_chunk_at_ms: i64) -> TrackProgress {
    TrackProgress {
        name: name.into(),
        sealed_chunks,
        gaps,
        last_chunk_at_ms,
    }
}

fn kept(state: &State) -> &Recording {
    state.durable.capture.recording.as_ref().unwrap()
}

fn answered(request_id: &str, taken: bool) -> Event {
    Event::HubObserved(HubObserved::Answered {
        request_id: request_id.into(),
        remaining: Vec::new(),
        taken,
    })
}

fn hub_turn(state: HubTurnState) -> Event {
    Event::HubObserved(HubObserved::Turn(Box::new(HubTurn {
        session_id: "conversacion".into(),
        turn_id: Some("turno".into()),
        state,
        interrupted: false,
        said: None,
        question: None,
        questions: 0,
    })))
}

/// Every event the daemon sends to that entry.
fn facts() -> Vec<Event> {
    vec![
        sealed(RECORDING, "mic_local", 5),
        lost("mic_local"),
        declared("mic_local"),
        Event::CaptureGap(CaptureGap::Unattributed),
        Event::Degraded(DegradedKind::AudioGap),
        Event::CaptureRecord(SealedRecord {
            recording_id: RECORDING.into(),
            tracks: vec![track("mic_local", 9, 0, 9)],
        }),
        Event::MicrophoneMuted(true),
        Event::MicrophoneMuted(false),
        Event::CallPhase(CallPhase::Waiting),
        Event::Connecting,
        Event::HelperReady,
        Event::HelperLost,
        Event::HelperStopUndelivered,
        permissions(PermissionState::Denied),
        Event::CalendarAuthorization(CalendarAuthorization::Denied),
        Event::JobsCounted(3),
        Event::CapabilityObserved(HelperCapability::Calendars(Some(2))),
        Event::CapabilityObserved(HelperCapability::VoiceProcessing {
            supported: Some(false),
            available: Some(false),
            playback_reference: Some(false),
        }),
        Event::VoiceFailed {
            id: "turno".into(),
            failure: VoiceTranscriptionFailure::local("voice_transcription_helper_cut"),
        },
        answered("pregunta", true),
        answered("pregunta", false),
        hub_turn(HubTurnState::Streaming),
        hub_turn(HubTurnState::Completed),
        hub_turn(HubTurnState::OutcomeUnknown),
    ]
}

#[test]
fn no_observed_fact_has_an_effect_or_changes_the_authority() {
    let call = Event::CallStart {
        id: "llamada-sintetica".into(),
        duration_ms: 60_000,
        origin: CallOrigin::App,
    };
    let discard = Event::DiscardMeeting {
        recording_id: RECORDING.into(),
    };
    let named = Event::Session {
        id: "conversacion".into(),
        agent_id: None,
    };
    let sent = Event::Submit {
        id: "turno".into(),
        text: "Pregunta sintética".into(),
        attachments: Vec::new(),
    };
    let states = [
        ("nothing", State::default()),
        ("ready", ready()),
        ("recording", recording()),
        ("finishing", after(&recording(), [Event::FinishMeeting])),
        ("discarding", after(&recording(), [discard])),
        (
            "cut",
            after(
                &recording(),
                [Event::CaptureCut {
                    cause: "device_changed".into(),
                }],
            ),
        ),
        ("in a call", after(&ready(), [call, Event::CallReady])),
        ("dictating", after(&ready(), [Event::VoiceStart])),
        ("waiting for the answer", after(&ready(), [named, sent])),
        ("stopped", after(&recording(), [Event::PrivacyStop])),
        (
            "revoked",
            after(&recording(), [Event::Connect(Connection::Revoked)]),
        ),
    ];
    for (name, state) in states {
        for fact in facts() {
            let said = format!("{name}: {fact:?}");
            let generation = state.generation();
            // «Connecting» is refused while stopped or revoked: no decision.
            let Ok(decision) = decide(&state, fact, 2_000) else {
                assert!(matches!(name, "stopped" | "revoked"), "{said}");
                continue;
            };
            assert!(decision.effects.is_empty(), "{said}");
            assert_eq!(decision.authority_change, None, "{said}");
            assert_eq!(decision.state.generation(), generation, "{said}");
        }
    }
}

#[test]
fn the_helper_changes_only_what_it_reports() {
    let voice = |supported, available, playback_reference| {
        Event::CapabilityObserved(HelperCapability::VoiceProcessing {
            supported,
            available,
            playback_reference,
        })
    };
    let read = |state: &State| {
        let seen = state.capabilities();
        (
            seen.voice_processing_supported,
            seen.voice_processing_available,
            seen.playback_reference_available,
        )
    };
    let state = after(&State::default(), [voice(Some(true), Some(true), None)]);
    assert_eq!(read(&state), (true, true, false));
    let state = after(&state, [voice(None, Some(false), Some(true))]);
    assert_eq!(read(&state), (true, false, true));
    let counted = |count| Event::CapabilityObserved(HelperCapability::Calendars(count));
    let state = after(&state, [counted(Some(4)), Event::JobsCounted(7)]);
    assert_eq!(state.capabilities().calendars, Some(4));
    assert_eq!(state.durable.pending_jobs, 7);
    let state = after(&state, [counted(None)]);
    assert_eq!(state.capabilities().calendars, None);
    assert_eq!(read(&state), (true, false, true));
}

#[test]
fn fragments_count_in_their_recording_and_their_track() {
    let state = after(
        &recording(),
        [
            sealed(RECORDING, "mic_local", 3_000),
            // Sealed later, though it began before.
            sealed(RECORDING, "mic_local", 2_000),
            Event::ChunksSealed(vec![
                chunk(RECORDING, "remote_app", 2_500),
                chunk(RECORDING, "mic_local", 2_900),
                chunk("otra-reunion", "remote_app", 9_000),
            ]),
            // Of a track the recording does not have, and of another one.
            sealed(RECORDING, "otra", 9_000),
            sealed("otra-reunion", "mic_local", 9_000),
        ],
    );
    assert_eq!(kept(&state).sealed_chunks, 5);
    assert_eq!(
        kept(&state).tracks,
        [
            track("mic_local", 3, 0, 3_000),
            track("remote_app", 1, 0, 2_500)
        ]
    );
}

#[test]
fn a_hole_counts_once_in_total_and_once_in_its_track() {
    let other = Event::CaptureGap(CaptureGap::Track {
        recording_id: "otra-reunion".into(),
        track: "mic_local".into(),
    });
    let steps = [
        ("lost", lost("mic_local"), (1, 1, 0)),
        // A declared one: its producer's word, then its track's part.
        (
            "declared",
            Event::Degraded(DegradedKind::AudioGap),
            (2, 1, 0),
        ),
        ("its track", declared("remote_app"), (2, 1, 1)),
        ("no such track", lost("otra"), (3, 1, 1)),
        (
            "of nobody known",
            Event::CaptureGap(CaptureGap::Unattributed),
            (4, 1, 1),
        ),
        ("another recording's", other, (4, 1, 1)),
    ];
    let mut state = recording();
    let notices = state.durable.notice_log.records().len();
    for (what, event, (total, mic, remote)) in steps {
        state = after(&state, [event]);
        let recording = kept(&state);
        assert_eq!(recording.gaps, total, "{what}");
        assert_eq!(recording.tracks[0].gaps, mic, "{what}");
        assert_eq!(recording.tracks[1].gaps, remote, "{what}");
    }
    // Only the declared one is said here; whoever counts another says why.
    assert_eq!(state.durable.notice_log.records().len(), notices + 1);
}

#[test]
fn what_the_store_holds_only_raises_the_counts() {
    let state = after(
        &recording(),
        [
            sealed(RECORDING, "mic_local", 7_000),
            sealed(RECORDING, "mic_local", 8_000),
            lost("mic_local"),
        ],
    );
    let record = |tracks| {
        Event::CaptureRecord(SealedRecord {
            recording_id: RECORDING.into(),
            tracks,
        })
    };
    let state = after(
        &state,
        [record(vec![
            track("mic_local", 1, 40, 9_000),
            track("remote_app", 5, 40, 6_000),
            track("otra", 2, 40, 4_000),
        ])],
    );
    assert_eq!(kept(&state).sealed_chunks, 8);
    assert_eq!(kept(&state).gaps, 1);
    assert_eq!(
        kept(&state).tracks,
        [
            track("mic_local", 2, 1, 9_000),
            track("remote_app", 5, 0, 6_000),
            track("otra", 2, 0, 4_000),
        ]
    );
    let same = after(&state, [record(Vec::new())]);
    assert_eq!(kept(&same), kept(&state));
}

#[test]
fn the_mute_is_kept_from_the_recordings_start() {
    let muted = decide(&recording(), Event::MicrophoneMuted(true), 4_000).unwrap();
    let opened = decide(&muted.state, Event::MicrophoneMuted(false), 9_000).unwrap();
    let span = MutedSpan {
        start_ms: 3_000,
        end_ms: Some(8_000),
    };
    assert_eq!(kept(&opened.state).muted_spans, [span]);
    // Past the ceiling nothing is added and nothing is lost.
    let mut full = opened.state;
    let recording = full.durable.capture.recording.as_mut().unwrap();
    recording.muted_spans = vec![span; MAX_MUTED_SPANS];
    let refused = decide(&full, Event::MicrophoneMuted(true), 10_000).unwrap();
    assert_eq!(kept(&refused.state).muted_spans, kept(&full).muted_spans);
}
