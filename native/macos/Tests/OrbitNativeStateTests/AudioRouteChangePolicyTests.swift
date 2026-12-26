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
                               meetingUnderneath: Bool = false, engineStopInChain: Int = 1,
                               recoveryInFlight: Bool = false) -> AudioRouteChangeAction {
        AudioRouteChangePolicy.decide(stopped: stopped, closing: closing, microphone: microphone,
            processing: processing, playback: playback, recovering: recovering,
            routeChanged: routeChanged, purpose: purpose, meetingUnderneath: meetingUnderneath,
            engineRunning: false, engineStopInChain: engineStopInChain,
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

    func testAStopPastTheChainCutsWithItsOwnCauseForEveryHolder() {
        for holder in holders {
            for number in 1...3 {
                XCTAssertEqual(stoppedEngine(processing: holder.processing, purpose: holder.purpose,
                    meetingUnderneath: holder.meeting, engineStopInChain: number), .restartStoppedEngine)
            }
            for number in [4, 5] {
                XCTAssertEqual(stoppedEngine(processing: holder.processing, purpose: holder.purpose,
                    meetingUnderneath: holder.meeting, engineStopInChain: number),
                    .stop(reason: "audio_engine_stopped_again"))
            }
        }
        XCTAssertEqual(AudioEngineRestart.restartsPerChain, 3)
    }

    func testTheChainCountsOnlyThisStreamAndOnlyFiveSecondsFromTheRestartsEnd() {
        let last = AudioEngineRestart(streamID: "stream-1", stopInChain: 2, finishedAt: 100)
        func number(_ streamID: String?, _ now: TimeInterval) -> Int {
            AudioEngineRestart.stopNumber(after: last, streamID: streamID, now: now)
        }
        XCTAssertEqual(number("stream-1", 100), 3)
        XCTAssertEqual(number("stream-1", 101.8), 3)
        XCTAssertEqual(number("stream-1", 104.99), 3)
        XCTAssertEqual(number("stream-1", 105), 1)
        XCTAssertEqual(number("stream-2", 100.5), 1)
        XCTAssertEqual(number(nil, 100.5), 1)
        // A time before the restart ended is never read as long after it.
        XCTAssertEqual(number("stream-1", 99), 3)
        XCTAssertEqual(AudioEngineRestart.stopNumber(after: nil, streamID: "stream-1", now: 100), 1)
        XCTAssertEqual(AudioEngineRestart.window, 5)
    }

    /// A stop of `streamID` seen at `at`, and how long its restart takes if
    /// it gets one.
    private struct EngineStop {
        let streamID: String
        let at: TimeInterval
        let restartTakes: TimeInterval
    }

    /// Stops run through the policy as the app runs them: each one numbered
    /// from the last restart, which is recorded when it ends.
    private func run(_ stops: [EngineStop], processing: AudioProcessingMode = .unprocessed,
                     purpose: NativeMicrophonePurpose? = .meeting) -> [AudioRouteChangeAction] {
        var last: AudioEngineRestart?
        return stops.map { stop in
            let number = AudioEngineRestart.stopNumber(after: last, streamID: stop.streamID, now: stop.at)
            let action = stoppedEngine(processing: processing, purpose: purpose, engineStopInChain: number)
            if action == .restartStoppedEngine {
                last = AudioEngineRestart(streamID: stop.streamID, stopInChain: number,
                                          finishedAt: stop.at + stop.restartTakes)
            }
            return action
        }
    }

    /// `count` restarts, each followed by a stop `stopAfter` seconds after it ends.
    private func loop(count: Int, restartTakes: TimeInterval, stopAfter: TimeInterval) -> [EngineStop] {
        (0..<count).map { lap in
            EngineStop(streamID: "stream-1", at: 10 + Double(lap) * (restartTakes + stopAfter),
                       restartTakes: restartTakes)
        }
    }

    func testARateChangeAndItsReturnTwoSecondsLaterDoNotCut() {
        // Measured on a meeting (2026-12-22): the restart took 178 ms and the
        // return's stop came 1.8 s after it ended.
        let stops = [EngineStop(streamID: "stream-1", at: 52.723, restartTakes: 0.178),
                     EngineStop(streamID: "stream-1", at: 54.723, restartTakes: 0.178)]
        XCTAssertEqual(run(stops), [.restartStoppedEngine, .restartStoppedEngine])
    }

    func testACallsStartStopThenARealChangeAndItsReturnDoNotCut() {
        // The call's start stop restarts in 2.5 s; a change comes 1.8 s later
        // and its return 1.8 s after that restart.
        let stops = [EngineStop(streamID: "stream-1", at: 10, restartTakes: 2.5),
                     EngineStop(streamID: "stream-1", at: 14.3, restartTakes: 2.5),
                     EngineStop(streamID: "stream-1", at: 18.6, restartTakes: 2.5)]
        XCTAssertEqual(run(stops, processing: .voiceProcessing, purpose: nil),
                       [.restartStoppedEngine, .restartStoppedEngine, .restartStoppedEngine])
    }

    func testALoopIsCutOnItsFourthStop() {
        let cut = AudioRouteChangeAction.stop(reason: "audio_engine_stopped_again")
        let restart = AudioRouteChangeAction.restartStoppedEngine
        // A call: 2.5 s restarts, each stopped as soon as the watchdog can see it.
        XCTAssertEqual(run(loop(count: 4, restartTakes: 2.5, stopAfter: 1.3),
                           processing: .voiceProcessing, purpose: nil), [restart, restart, restart, cut])
        // A meeting, and stops that come just inside the window.
        XCTAssertEqual(run(loop(count: 4, restartTakes: 0.178, stopAfter: 0.5)),
                       [restart, restart, restart, cut])
        XCTAssertEqual(run(loop(count: 4, restartTakes: 2.5, stopAfter: 4.99),
                           processing: .voiceProcessing, purpose: nil), [restart, restart, restart, cut])
    }

    func testAChainStartsAgainAfterAQuietWindow() {
        let restart = AudioRouteChangeAction.restartStoppedEngine
        var stops = loop(count: 3, restartTakes: 0.2, stopAfter: 1)
        // The third restart ended at 12.6: a whole window passes with no stop.
        stops += [EngineStop(streamID: "stream-1", at: 17.7, restartTakes: 0.2),
                  EngineStop(streamID: "stream-1", at: 18.8, restartTakes: 0.2),
                  EngineStop(streamID: "stream-1", at: 20.0, restartTakes: 0.2),
                  EngineStop(streamID: "stream-1", at: 21.2, restartTakes: 0.2)]
        XCTAssertEqual(run(stops), [restart, restart, restart, restart, restart, restart,
                                    .stop(reason: "audio_engine_stopped_again")])
    }

    func testAnotherStreamDoesNotInheritTheChain() {
        var stops = loop(count: 3, restartTakes: 0.2, stopAfter: 1)
        stops.append(EngineStop(streamID: "stream-2", at: 13, restartTakes: 0.2))
        XCTAssertEqual(run(stops), [AudioRouteChangeAction](repeating: .restartStoppedEngine, count: 4))
    }

    func testPrivacyAndClosingStillWinOverAStoppedEngine() {
        for holder in holders {
            for number in [1, 4] {
                XCTAssertEqual(stoppedEngine(stopped: true, processing: holder.processing, purpose: holder.purpose,
                    engineStopInChain: number, recoveryInFlight: true), .none(reason: "privacy_stopped"))
                XCTAssertEqual(stoppedEngine(closing: true, processing: holder.processing, purpose: holder.purpose,
                    engineStopInChain: number), .none(reason: "closing_or_draining"))
                XCTAssertEqual(stoppedEngine(closing: true, microphone: .idle, processing: holder.processing,
                    recovering: true, purpose: holder.purpose, engineStopInChain: number),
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
            engineRunning: true, engineStopInChain: 4), .none(reason: "route_unchanged"))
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

    func testAnEngineStoppedOnTheSameDevicesIsTheOneStartedAgainForEveryHolder() {
        for holder in holders {
            for number in 1...AudioEngineRestart.restartsPerChain {
                let action = stoppedEngine(processing: holder.processing, purpose: holder.purpose,
                    meetingUnderneath: holder.meeting, engineStopInChain: number)
                XCTAssertEqual(AudioRestartEngine.decide(action, stoppedKept: true), .same,
                               "\(String(describing: holder.purpose)) \(holder.processing) \(number)")
            }
            // The decision taken again after the drain names the same engine.
            let drained = stoppedEngine(microphone: .idle, processing: holder.processing, recovering: true,
                purpose: holder.purpose, meetingUnderneath: holder.meeting)
            XCTAssertEqual(AudioRestartEngine.decide(drained, stoppedKept: true), .same)
        }
    }

    func testAStoppedEngineThatDoesNotStartOrWasReleasedGivesWayToANewOne() {
        for holder in holders {
            let action = stoppedEngine(microphone: .idle, processing: holder.processing, recovering: true,
                purpose: holder.purpose, meetingUnderneath: holder.meeting)
            XCTAssertEqual(AudioRestartEngine.decide(action, stoppedKept: false), .new)
        }
    }

    func testAChangedDeviceNeverStartsTheStoppedEngine() {
        for kept in [false, true] {
            for recovering in [false, true] {
                let meeting = stoppedEngine(microphone: recovering ? .idle : .active, processing: .unprocessed,
                    recovering: recovering, routeChanged: true, purpose: .meeting)
                XCTAssertEqual(AudioRestartEngine.decide(meeting, stoppedKept: kept), .new)
                let note = stoppedEngine(microphone: recovering ? .idle : .active, processing: .unprocessed,
                    recovering: recovering, routeChanged: true, purpose: .voiceNote, meetingUnderneath: true)
                XCTAssertEqual(AudioRestartEngine.decide(note, stoppedKept: kept), .new)
                // A call is cut by a changed device: no engine is started.
                let call = stoppedEngine(microphone: recovering ? .idle : .active, processing: .voiceProcessing,
                    recovering: recovering, routeChanged: true, purpose: nil)
                XCTAssertNil(AudioRestartEngine.decide(call, stoppedKept: kept))
            }
        }
    }

    func testPrivacyClosingAndACutChainStartNoEngine() {
        for holder in holders {
            for kept in [false, true] {
                for (stopped, closing, number) in [(true, false, 1), (false, true, 1), (false, false, 4)] {
                    let action = stoppedEngine(stopped: stopped, closing: closing, processing: holder.processing,
                        purpose: holder.purpose, meetingUnderneath: holder.meeting, engineStopInChain: number)
                    XCTAssertNil(AudioRestartEngine.decide(action, stoppedKept: kept),
                                 "stopped \(stopped) closing \(closing) stop \(number)")
                }
                XCTAssertNil(AudioRestartEngine.decide(.cancelPlayback, stoppedKept: kept))
            }
        }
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
