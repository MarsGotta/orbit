import XCTest
import OrbitNativeProtocol
@testable import OrbitNativeState

final class AudioRouteChangePolicyTests: XCTestCase {
    private func decision(stopped: Bool = false, closing: Bool = false,
                          microphone: CaptureSlot = .active,
                          processing: AudioProcessingMode = .unprocessed,
                          playback: Bool = false, failure: String? = nil,
                          routeChanged: Bool? = true, purpose: NativeMicrophonePurpose? = .meeting) -> AudioRouteChangeAction {
        AudioRouteChangePolicy.decide(stopped: stopped, closing: closing,
            microphone: microphone, processing: processing, playback: playback, failure: failure,
            routeChanged: routeChanged, purpose: purpose)
    }

    func testRecordingRestartsOnTheNewRouteEvenWhileDeimosWasSpeaking() {
        XCTAssertEqual(decision(), .restartMicrophone)
        XCTAssertEqual(decision(playback: true), .restartMicrophone)
    }

    func testPrivacyAndClosingWinEvenOverARecoveryFailure() {
        let failures: [String?] = [nil, "audio_route_start_failed"]
        for failure in failures {
            XCTAssertEqual(decision(stopped: true, playback: true, failure: failure), .none(reason: "privacy_stopped"))
            XCTAssertEqual(decision(closing: true, playback: true, failure: failure), .none(reason: "closing_or_draining"))
        }
    }

    func testInactiveOrDrainingMicrophonesNeverRestart() {
        let slots: [CaptureSlot] = [.idle, .starting, .draining, .unconfirmed(reason: "audio_drain_incomplete")]
        for slot in slots {
            XCTAssertEqual(decision(microphone: slot), .none(reason: "microphone_inactive"))
        }
    }

    func testPlaybackAloneIsCancelledAndIdleDoesNothing() {
        XCTAssertEqual(decision(microphone: .idle, playback: true), .cancelPlayback)
        XCTAssertEqual(decision(microphone: .idle), .none(reason: "microphone_inactive"))
    }

    func testContinuousVoiceKeepsItsExistingSafeCut() {
        XCTAssertEqual(decision(processing: .voiceProcessing),
                       .stop(reason: "audio_device_changed_voice_processing"))
    }

    func testFailedRecoveryCutsWithTheExactCause() {
        for cause in ["microphone_input_missing", "audio_device_query_failed", "microphone_permission_required",
                      "audio_route_start_failed",
                      "audio_route_drain_incomplete"] {
            XCTAssertEqual(decision(microphone: .idle, failure: cause), .stop(reason: cause))
        }
    }

    func testRecoveryAfterDrainRequiresAuthority() {
        for stopped in [false, true] {
            for closing in [false, true] {
                let action = AudioRouteChangePolicy.decide(stopped: stopped, closing: closing,
                    microphone: .idle, processing: .unprocessed, playback: false, recovering: true,
                    routeChanged: true, purpose: .meeting)
                XCTAssertEqual(action, stopped ? .none(reason: "privacy_stopped")
                    : closing ? .none(reason: "closing_or_draining") : .restartMicrophone)
            }
        }
    }

    func testSameRouteNeverRestartsOrCutsAnyFlow() {
        for purpose in [NativeMicrophonePurpose.meeting, .voiceNote] {
            for processing in [AudioProcessingMode.unprocessed, .voiceProcessing] {
                XCTAssertEqual(decision(processing: processing, playback: true,
                    routeChanged: false, purpose: purpose), .none(reason: "route_unchanged"))
            }
        }
    }

    func testAVoiceNoteOverAMeetingRestartsTheMeetingAndCancelsOnlyTheNote() {
        let action = AudioRouteChangePolicy.decide(stopped: false, closing: false,
            microphone: .active, processing: .unprocessed, playback: false,
            routeChanged: true, purpose: .voiceNote, meetingUnderneath: true)
        XCTAssertEqual(action, .restartMicrophoneCancellingVoiceNote)
        // The recovery after the drain keeps going for the meeting.
        let recovered = AudioRouteChangePolicy.decide(stopped: false, closing: false,
            microphone: .idle, processing: .unprocessed, playback: false, recovering: true,
            routeChanged: true, purpose: .voiceNote, meetingUnderneath: true)
        XCTAssertEqual(recovered, .restartMicrophoneCancellingVoiceNote)
        // The privacy stop and a closing still win.
        XCTAssertEqual(AudioRouteChangePolicy.decide(stopped: true, closing: false,
            microphone: .active, processing: .unprocessed, playback: false,
            routeChanged: true, purpose: .voiceNote, meetingUnderneath: true), .none(reason: "privacy_stopped"))
    }

    func testVoiceNoteCutsOnceAndNeverRestartsAfterTheCut() {
        XCTAssertEqual(decision(purpose: .voiceNote), .stop(reason: "audio_device_changed_voice_note"))
        for slot in [CaptureSlot.draining, .idle, .unconfirmed(reason: "audio_drain_incomplete")] {
            XCTAssertEqual(decision(microphone: slot, purpose: .voiceNote), .none(reason: "microphone_inactive"))
        }
    }

    func testUnknownPurposeOrRouteNeverAuthorizesRecovery() {
        XCTAssertEqual(decision(purpose: nil), .stop(reason: "audio_device_changed_purpose_unknown"))
        XCTAssertEqual(decision(routeChanged: nil), .stop(reason: "audio_route_unobservable"))
        XCTAssertEqual(decision(microphone: .idle, playback: true, routeChanged: nil),
                       .none(reason: "audio_route_unobservable"))
    }

    /// The notification, or the watchdog, as either reads a stopped engine
    /// with the same devices.
    private func stoppedEngine(stopped: Bool = false, closing: Bool = false,
                               microphone: CaptureSlot = .active, processing: AudioProcessingMode,
                               playback: Bool = false, recovering: Bool = false,
                               routeChanged: Bool? = false, purpose: NativeMicrophonePurpose?,
                               meetingUnderneath: Bool = false, recentEngineRestart: Bool = false,
                               recoveryInFlight: Bool = false) -> AudioRouteChangeAction {
        AudioRouteChangePolicy.decide(stopped: stopped, closing: closing, microphone: microphone,
            processing: processing, playback: playback, recovering: recovering,
            routeChanged: routeChanged, purpose: purpose, meetingUnderneath: meetingUnderneath,
            engineRunning: false, recentEngineRestart: recentEngineRestart,
            recoveryInFlight: recoveryInFlight)
    }

    /// A meeting, a voice note alone or over a meeting, and a call (voice
    /// processing; the daemon gives a call no purpose).
    private let holders: [(purpose: NativeMicrophonePurpose?, processing: AudioProcessingMode, meeting: Bool)] = [
        (.meeting, .unprocessed, false), (.voiceNote, .unprocessed, false),
        (.voiceNote, .unprocessed, true), (nil, .voiceProcessing, false),
    ]

    func testAnEngineMacOSStoppedOnTheSameDevicesRestartsForEveryHolder() {
        for holder in holders {
            for playback in [false, true] {
                XCTAssertEqual(stoppedEngine(processing: holder.processing, playback: playback,
                    purpose: holder.purpose, meetingUnderneath: holder.meeting), .restartStoppedEngine,
                    "\(String(describing: holder.purpose)) \(holder.processing)")
            }
            // After the drain the same recovery still restarts it.
            XCTAssertEqual(stoppedEngine(microphone: .idle, processing: holder.processing, recovering: true,
                purpose: holder.purpose, meetingUnderneath: holder.meeting), .restartStoppedEngine)
        }
    }

    func testARunningEngineOnTheSameDevicesStillDoesNothing() {
        for holder in holders {
            XCTAssertEqual(AudioRouteChangePolicy.decide(stopped: false, closing: false, microphone: .active,
                processing: holder.processing, playback: true, routeChanged: false, purpose: holder.purpose,
                meetingUnderneath: holder.meeting, engineRunning: true), .none(reason: "route_unchanged"))
        }
    }

    func testAStoppedEngineWithNoLiveMicrophoneIsNotRestarted() {
        for slot in [CaptureSlot.idle, .starting, .draining, .unconfirmed(reason: "audio_drain_incomplete")] {
            XCTAssertEqual(stoppedEngine(microphone: slot, processing: .unprocessed, playback: true,
                purpose: .meeting), .none(reason: "route_unchanged"))
        }
    }

    func testASecondStopWithinTheWindowCutsWithItsOwnCause() {
        for holder in holders {
            XCTAssertEqual(stoppedEngine(processing: holder.processing, purpose: holder.purpose,
                meetingUnderneath: holder.meeting, recentEngineRestart: true),
                .stop(reason: "audio_engine_stopped_again"))
        }
    }

    func testTheRestartWindowCountsOnlyThisStreamAndOnlyFiveSeconds() {
        let restart = AudioEngineRestart(streamID: "stream-1", startedAt: 100)
        XCTAssertTrue(restart.isRecent(streamID: "stream-1", now: 100))
        XCTAssertTrue(restart.isRecent(streamID: "stream-1", now: 100.54))
        XCTAssertTrue(restart.isRecent(streamID: "stream-1", now: 104.99))
        XCTAssertFalse(restart.isRecent(streamID: "stream-1", now: 105))
        XCTAssertFalse(restart.isRecent(streamID: "stream-2", now: 100.5))
        XCTAssertFalse(restart.isRecent(streamID: nil, now: 100.5))
        // A time before the restart is never read as long after it.
        XCTAssertTrue(restart.isRecent(streamID: "stream-1", now: 99))
        XCTAssertEqual(AudioEngineRestart.window, 5)
    }

    func testPrivacyAndClosingStillWinOverAStoppedEngine() {
        for holder in holders {
            for recent in [false, true] {
                XCTAssertEqual(stoppedEngine(stopped: true, processing: holder.processing, purpose: holder.purpose,
                    recentEngineRestart: recent, recoveryInFlight: true), .none(reason: "privacy_stopped"))
                XCTAssertEqual(stoppedEngine(closing: true, processing: holder.processing, purpose: holder.purpose,
                    recentEngineRestart: recent), .none(reason: "closing_or_draining"))
                XCTAssertEqual(stoppedEngine(closing: true, microphone: .idle, processing: holder.processing,
                    recovering: true, purpose: holder.purpose, recentEngineRestart: recent),
                    .none(reason: "closing_or_draining"))
            }
        }
    }

    func testAChangedDeviceDuringVoiceProcessingStillCutsWithTheEngineStopped() {
        XCTAssertEqual(stoppedEngine(processing: .voiceProcessing, routeChanged: true, purpose: nil),
                       .stop(reason: "audio_device_changed_voice_processing"))
        // Found after the drain of a stopped engine's recovery, too.
        XCTAssertEqual(stoppedEngine(microphone: .idle, processing: .voiceProcessing, recovering: true,
            routeChanged: true, purpose: nil), .stop(reason: "audio_device_changed_voice_processing"))
        XCTAssertEqual(stoppedEngine(processing: .unprocessed, routeChanged: true, purpose: .meeting),
                       .restartMicrophone)
        XCTAssertEqual(stoppedEngine(processing: .voiceProcessing, routeChanged: nil, purpose: nil),
                       .stop(reason: "audio_route_unobservable"))
    }

    func testTheWatchdogFirstRecoversAndTheLateNotificationDoesNothing() {
        // The watchdog finds the engine stopped before the notification.
        XCTAssertEqual(CaptureHealthPolicy.decide(stopped: false, microphone: .active, recoveryInFlight: false,
            engineRunning: false, voiceProcessing: healthyVoiceProcessing), .recoverStoppedEngine)
        XCTAssertEqual(stoppedEngine(processing: .voiceProcessing, purpose: nil), .restartStoppedEngine)
        // The notification arrives while that recovery drains the stream.
        for slot in [CaptureSlot.draining, .idle, .active] {
            XCTAssertEqual(stoppedEngine(microphone: slot, processing: .voiceProcessing, purpose: nil,
                recoveryInFlight: true), .none(reason: "audio_route_recovering"))
        }
    }

    func testTheNotificationFirstRecoversAndTheWatchdogThenDoesNothing() {
        XCTAssertEqual(stoppedEngine(processing: .voiceProcessing, purpose: nil), .restartStoppedEngine)
        // The watchdog ticks during the recovery, the slot draining or not yet.
        for slot in [CaptureSlot.draining, .idle, .active] {
            XCTAssertEqual(CaptureHealthPolicy.decide(stopped: false, microphone: slot, recoveryInFlight: true,
                engineRunning: false, voiceProcessing: nil), .none)
        }
        // The restarted engine runs: neither of them does anything more.
        XCTAssertEqual(CaptureHealthPolicy.decide(stopped: false, microphone: .active, recoveryInFlight: false,
            engineRunning: true, voiceProcessing: healthyVoiceProcessing), .none)
        XCTAssertEqual(AudioRouteChangePolicy.decide(stopped: false, closing: false, microphone: .active,
            processing: .voiceProcessing, playback: false, routeChanged: false, purpose: nil,
            engineRunning: true, recentEngineRestart: true), .none(reason: "route_unchanged"))
    }

    private let healthyVoiceProcessing = AudioProcessingObservation(mode: .voiceProcessing, enabled: true,
        bypassed: false, agcEnabled: false, sharedPlaybackReference: true, pipelineID: "pipeline-1")

    func testEachWatchdogCutNamesTheConditionThatFailed() {
        func health(enabled: Bool, bypassed: Bool, reference: Bool) -> CaptureHealthAction {
            CaptureHealthPolicy.decide(stopped: false, microphone: .active, recoveryInFlight: false,
                engineRunning: true, voiceProcessing: AudioProcessingObservation(mode: .voiceProcessing,
                    enabled: enabled, bypassed: bypassed, agcEnabled: false,
                    sharedPlaybackReference: reference, pipelineID: "pipeline-1"))
        }
        XCTAssertEqual(health(enabled: true, bypassed: false, reference: true), .none)
        // Processing off reads as bypassed with no reference too (`observation`).
        XCTAssertEqual(health(enabled: false, bypassed: true, reference: false),
                       .stop(reason: "voice_processing_disabled"))
        XCTAssertEqual(health(enabled: true, bypassed: true, reference: true),
                       .stop(reason: "voice_processing_bypassed"))
        XCTAssertEqual(health(enabled: true, bypassed: false, reference: false),
                       .stop(reason: "voice_processing_reference_disconnected"))
        // A stopped engine is recovered before any readback is judged.
        XCTAssertEqual(CaptureHealthPolicy.decide(stopped: false, microphone: .active, recoveryInFlight: false,
            engineRunning: false, voiceProcessing: AudioProcessingObservation(mode: .voiceProcessing,
                enabled: false, bypassed: true, agcEnabled: false, sharedPlaybackReference: false,
                pipelineID: "pipeline-1")), .recoverStoppedEngine)
    }

    func testTheWatchdogLeavesAnUnprocessedMicrophoneRunningAndNothingElse() {
        XCTAssertEqual(CaptureHealthPolicy.decide(stopped: false, microphone: .active, recoveryInFlight: false,
            engineRunning: true, voiceProcessing: nil), .none)
        // An unprocessed meeting whose engine stopped is recovered too: the
        // watchdog used to look only at voice processing.
        XCTAssertEqual(CaptureHealthPolicy.decide(stopped: false, microphone: .active, recoveryInFlight: false,
            engineRunning: false, voiceProcessing: nil), .recoverStoppedEngine)
        for slot in [CaptureSlot.idle, .starting, .draining, .unconfirmed(reason: "audio_drain_incomplete")] {
            XCTAssertEqual(CaptureHealthPolicy.decide(stopped: false, microphone: slot, recoveryInFlight: false,
                engineRunning: false, voiceProcessing: nil), .none)
        }
        XCTAssertEqual(CaptureHealthPolicy.decide(stopped: true, microphone: .active, recoveryInFlight: false,
            engineRunning: false, voiceProcessing: nil), .none)
    }

    func testTheGapSaysWhyTheProducerStartedAgain() {
        XCTAssertEqual(AudioRouteResume.Cause.deviceChanged.rawValue, "audio_device_changed")
        XCTAssertEqual(AudioRouteResume.Cause.engineRestarted.rawValue, "audio_engine_restarted")
        XCTAssertEqual(AudioRouteResume(previousEndNS: nil).cause, .deviceChanged)
        XCTAssertEqual(AudioRouteResume(previousEndNS: 1, cause: .engineRestarted).cause, .engineRestarted)
    }

    func testGapUsesCapturedFrameTimesRatherThanNotificationOrRestartTimes() {
        XCTAssertEqual(AudioRouteResume(previousEndNS: 1_100_000_000)
            .durationNS(until: 3_100_000_000), 2_000_000_000)
    }

    func testMissingOrRegressingFrameTimesNeverInventADuration() {
        XCTAssertNil(AudioRouteResume(previousEndNS: nil).durationNS(until: 3_100_000_000))
        XCTAssertNil(AudioRouteResume(previousEndNS: 4_000_000_000).durationNS(until: 3_100_000_000))
    }
}
