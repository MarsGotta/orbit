import AppKit
import Darwin
import AVFoundation
import ApplicationServices
import ScreenCaptureKit
import OrbitNativeProtocol
import OrbitNativeTransport
import OrbitNativeState
import OrbitNativeCalendar
import OrbitNativeHost

/// The purpose said of a microphone whose start declared none: a call sends
/// none (`NativeMicrophonePurpose` names a meeting and a voice note). It is
/// not unknown; the protocol simply carries no purpose for it.
private let undeclaredPurpose = "none"

// The audio devices changed, or macOS stopped the engine on the same ones:
// nothing happens, playback ends, capture stops, or the microphone's stream
// starts again (on the new device for a meeting, as it was after a stop).
extension OrbitApplication {
    /// `foundBy`: the notification, or the watchdog that found the engine
    /// stopped first. Both reach this one decision.
    func audioRouteChanged(previous: AudioRouteDevices?, current: AudioRouteDevices, foundBy: String) {
        // A silent daemon is not a closing: a meeting kept through its silence
        // follows the new device too. A pipe that is gone has already stopped
        // the capture, and that stop's cleanup or epoch is what closes here.
        let engineRunning = audioSession.engineRunning
        let stopInChain = AudioEngineRestart.stopNumber(after: audioEngineRestart,
            streamID: microphone.streamID, now: ProcessInfo.processInfo.systemUptime)
        let decision = AudioRouteChangePolicy.decide(stopped: latch.stopped,
            closing: quitRequested || privacyCleanupInFlight > 0,
            microphone: microphone.slot, processing: audioSession.mode, playback: playback.playing,
            routeChanged: current.changed(from: previous), purpose: microphonePurpose,
            meetingUnderneath: microphoneMeeting || systemAudio.slot.isActive,
            engineRunning: engineRunning, engineStopInChain: stopInChain,
            recoveryInFlight: audioRouteRecoveryInFlight)
        recordRouteChange(decision, previous: previous, current: current,
                          engineRunning: engineRunning, foundBy: foundBy)
        switch decision {
        case .none:
            return
        case .stop(let reason):
            stop(reason: reason)
        case .cancelPlayback:
            channel.send(.makeError(code: "playback_cancelled_audio_device_changed"))
            cancelPlayback()
            audioSession.stopIfIdle()
            publishState()
        case .restartMicrophone, .restartMicrophoneCancellingVoiceNote, .restartStoppedEngine:
            restartMicrophone(after: decision, devices: current, engineStopInChain: stopInChain)
        }
    }

    /// The watchdog's look at a live microphone, once a second. A stopped
    /// engine is decided as its notification would be, which may not have
    /// arrived yet; each other cut names the condition that failed.
    func checkCaptureHealth() {
        let action = CaptureHealthPolicy.decide(stopped: latch.stopped, microphone: microphone.slot,
            recoveryInFlight: audioRouteRecoveryInFlight, engineRunning: audioSession.engineRunning,
            voiceProcessing: audioSession.voiceProcessingObservation)
        switch action {
        case .none:
            return
        case .stop(let reason):
            stop(reason: reason)
        case .recoverStoppedEngine:
            let route = audioSession.takeRouteObservation()
            audioRouteChanged(previous: route.previous, current: route.current, foundBy: "watchdog")
        }
    }

    /// The change and what was decided, by device numbers and causes only.
    private func recordRouteChange(_ decision: AudioRouteChangeAction, previous: AudioRouteDevices?,
                                   current: AudioRouteDevices, engineRunning: Bool, foundBy: String) {
        let action: String
        let reason: String
        switch decision {
        case .none(let cause): action = "none"; reason = cause
        case .stop(let cause): action = "stop"; reason = cause
        case .cancelPlayback: action = "cancel_playback"; reason = "audio_device_changed"
        case .restartMicrophone: action = "restart_microphone"; reason = "audio_device_changed_meeting"
        case .restartMicrophoneCancellingVoiceNote:
            action = "restart_microphone_cancel_voice_note"; reason = "audio_device_changed_voice_note_over_meeting"
        case .restartStoppedEngine: action = "restart_stopped_engine"; reason = "audio_engine_stopped"
        }
        diagnostics.recordOffMain("audio_configuration_changed", [
            "previous_input": previous.flatMap { $0.input }.map { String($0) } ?? "unknown",
            "previous_output": previous.flatMap { $0.output }.map { String($0) } ?? "unknown",
            "current_input": current.input.map { String($0) } ?? "unknown",
            "current_output": current.output.map { String($0) } ?? "unknown",
            "engine_running": engineRunning ? "true" : "false", "found_by": foundBy,
            // Since its start returned: at most how long a stopped engine ran.
            "engine_started_ms_ago": audioSession.engineStartedAt.map { Self.milliseconds(since: $0) } ?? "unknown",
            "action": action, "reason": reason,
            "purpose": microphonePurpose?.rawValue ?? undeclaredPurpose
        ])
    }

    private static func milliseconds(since uptime: TimeInterval) -> String {
        String(Int((ProcessInfo.processInfo.systemUptime - uptime) * 1000))
    }

    /// Drains the microphone, then starts the same stream again
    /// (`resumeMicrophoneAfterRoute`): a meeting's on the new device, a
    /// stream whose engine macOS stopped on the same devices in its mode, on
    /// that same engine (`AudioRestartEngine`).
    private func restartMicrophone(after decision: AudioRouteChangeAction, devices: AudioRouteDevices,
                                   engineStopInChain: Int) {
        // The voice note ends with the route gap the new stream opens
        // with (the daemon cancels it and says so); the meeting goes on.
        if decision == .restartMicrophoneCancellingVoiceNote { microphonePurpose = .meeting }
        guard let streamID = microphone.streamID, let sampleRate = microphone.sampleRate else {
            stop(reason: "audio_route_stream_identity_missing")
            return
        }
        let engineStopped = decision == .restartStoppedEngine
        // Read before the session forgets them below. A device change
        // reaches here only unprocessed: with voice processing it cuts.
        let restart = MicrophoneRouteRestart(streamID: streamID, sampleRate: sampleRate,
            epoch: privacyEpoch, routeEpoch: audioRouteEpoch, wasListening: assistantTrigger.isListening,
            engineStopped: engineStopped, processing: audioSession.mode,
            pipelineID: audioSession.pipelineID, devices: devices, playback: playback.playing,
            engineStopInChain: engineStopInChain, inputChannels: audioSession.startedInputChannels,
            decidedAt: ProcessInfo.processInfo.systemUptime)
        // Said before the drain, the stop and the start, which held the main
        // thread up to 3.3 s on 2026-12-22: until the restart's `gap`, the
        // daemon reads no frame as a restart, not as a silent microphone.
        if engineStopped {
            channel.send(.makeAudioEngineRestarting(source: "mic_local", streamID: streamID,
                                                    stopInChain: engineStopInChain))
        }
        // Reuse the existing cleanup admission: a privacy stop during the
        // drain still runs in full and invalidates this epoch before restart.
        audioRouteRecoveringStreamID = streamID
        privacyCleanupInFlight += 1
        assistantTrigger.stop()
        if playback.playing {
            channel.send(.makeError(code: engineStopped
                ? "playback_cancelled_audio_engine_stopped" : "playback_cancelled_audio_device_changed"))
        }
        // Before the microphone is disabled: the end of playback releases an
        // engine no capture uses (`stopIfIdle`), and the stopped one is kept.
        cancelPlayback()
        microphone.disableImmediately()
        if engineStopped { audioSession.keepStoppedEngine() } else { audioSession.stop() }
        Task { @MainActor in
            await self.resumeMicrophoneAfterRoute(restart)
        }
    }

    @MainActor private func resumeMicrophoneAfterRoute(_ restart: MicrophoneRouteRestart) async {
        defer {
            self.audioRouteRecoveringStreamID = nil
            self.privacyCleanupInFlight -= 1
            self.publishState()
        }
        let stopped = await self.microphone.stopForRouteChange()
        // A stopped engine's recovery goes on only on the devices it was
        // decided on: a device changed meanwhile is decided as a change.
        // Its engine is stopped, kept or released, so it reads as stopped.
        let action = AudioRouteChangePolicy.decide(stopped: self.latch.stopped,
            closing: self.quitRequested || self.privacyEpoch != restart.epoch
                || self.audioRouteEpoch != restart.routeEpoch,
            microphone: self.microphone.slot, processing: restart.processing, playback: false,
            failure: stopped.drained ? nil : "audio_route_drain_incomplete", recovering: true,
            routeChanged: restart.engineStopped
                ? self.audioSession.defaultDevices().changed(from: restart.devices) : true,
            purpose: self.microphonePurpose,
            meetingUnderneath: self.microphoneMeeting || self.systemAudio.slot.isActive,
            engineRunning: false)
        switch action {
        case .none:
            // Whoever ended the stream meanwhile released the kept engine too.
            return
        case .stop(let reason):
            self.stop(reason: reason)
        case .cancelPlayback:
            self.cancelPlayback()
        case .restartMicrophone, .restartMicrophoneCancellingVoiceNote, .restartStoppedEngine:
            self.startMicrophoneAgain(restart, after: action, previousEndNS: stopped.previousEndNS)
        }
    }

    @MainActor private func startMicrophoneAgain(_ restart: MicrophoneRouteRestart,
                                                 after action: AudioRouteChangeAction, previousEndNS: UInt64?) {
        let streamID = restart.streamID
        do {
            let engine = try self.startOnRestartEngine(restart, after: action, previousEndNS: previousEndNS)
            if action == .restartStoppedEngine {
                self.audioEngineRestart = AudioEngineRestart(streamID: streamID,
                    stopInChain: restart.engineStopInChain, finishedAt: ProcessInfo.processInfo.systemUptime)
                self.recordEngineRestarted(restart, engine: engine)
            }
            if restart.wasListening {
                let sink = self.assistantTrigger.start(streamID: streamID, allow: { [weak self] stream in
                    guard let self else { return false }
                    return !self.latch.stopped && self.microphone.activeStreamID == stream
                })
                try self.microphone.setFrameSink(sink, streamID: streamID)
            }
        } catch {
            // The microphone did not come back: with the system's
            // audio still recording, only the microphone ends.
            self.trackFailed(.microphone, streamID: streamID,
                             reason: reportAudioRouteFailure(error, channel: self.channel))
        }
    }

    /// Starts the stream on the engine `AudioRestartEngine` names, and says
    /// which one it was. The engine macOS stopped that does not start is
    /// released and the same attempt goes on with a new one; a new one that
    /// does not start is the restart's failure.
    @MainActor private func startOnRestartEngine(_ restart: MicrophoneRouteRestart,
            after action: AudioRouteChangeAction, previousEndNS: UInt64?) throws -> AudioRestartEngine {
        let sameDevices = action == .restartStoppedEngine
        func start() throws {
            _ = try self.microphone.start(streamID: restart.streamID, processing: restart.processing,
                outputRate: restart.sampleRate,
                routeResume: AudioRouteResume(previousEndNS: previousEndNS,
                                              cause: sameDevices ? .engineRestarted : .deviceChanged),
                continuingPipeline: sameDevices ? restart.pipelineID : nil)
        }
        if AudioRestartEngine.decide(action, stoppedKept: self.audioSession.configured) == .same {
            do {
                try start()
                return .same
            } catch {
                self.recordStoppedEngineNotStarted(restart, error: error)
            }
        }
        self.audioSession.stop()
        try start()
        return .new
    }

    /// The restart in numbers: whether macOS stops a voice-processing engine
    /// again is answered by the engine used, its channels and its state now.
    private func recordEngineRestarted(_ restart: MicrophoneRouteRestart, engine: AudioRestartEngine) {
        diagnostics.recordOffMain("audio_engine_restarted", [
            "processing": restart.processing.rawValue,
            "purpose": microphonePurpose?.rawValue ?? undeclaredPurpose,
            "playback": restart.playback ? "true" : "false",
            "input": restart.devices.input.map { String($0) } ?? "unknown",
            "output": restart.devices.output.map { String($0) } ?? "unknown",
            "stop_in_chain": String(restart.engineStopInChain),
            "engine": engine.rawValue,
            "engine_running": audioSession.engineRunning ? "true" : "false",
            "input_channels_before": restart.inputChannels.map { String($0) } ?? "unknown",
            "input_channels_after": audioSession.startedInputChannels.map { String($0) } ?? "unknown",
            "restart_ms": Self.milliseconds(since: restart.decidedAt)
        ])
    }

    /// Why the engine macOS stopped did not start again, before a new one. The
    /// rates are the ones `microphone_format_stale` compared; a failure after
    /// the tap has released the engine already, and they are unknown.
    private func recordStoppedEngineNotStarted(_ restart: MicrophoneRouteRestart, error: Error) {
        let failure = error as? NativeFailure
        let underlying = failure?.underlying ?? (failure == nil ? error as NSError : nil)
        let rates = audioSession.inputRates
        diagnostics.recordOffMain("audio_engine_not_started_again", [
            "code": failure?.code ?? "audio_route_start_failed",
            "os_domain": underlying?.domain ?? "none",
            "os_status": underlying.map { String($0.code) } ?? "none",
            "tap_rate": rates.map { String(Int($0.tap)) } ?? "unknown",
            "hardware_rate": rates.map { String(Int($0.hardware)) } ?? "unknown",
            "processing": restart.processing.rawValue,
            "stop_in_chain": String(restart.engineStopInChain),
            "elapsed_ms": Self.milliseconds(since: restart.decidedAt)
        ])
    }
}

/// What a microphone restart needs from before its drain.
struct MicrophoneRouteRestart {
    let streamID: String
    let sampleRate: UInt32
    let epoch: UInt64
    let routeEpoch: UInt64
    let wasListening: Bool
    /// macOS stopped the engine on the same devices; otherwise a device changed.
    let engineStopped: Bool
    let processing: AudioProcessingMode
    let pipelineID: String
    /// The devices the restart was decided on.
    let devices: AudioRouteDevices
    /// Something was playing when the engine stopped (diagnostics only).
    let playback: Bool
    /// The stop's number in its stream's chain (`AudioEngineRestart`); read
    /// only when macOS stopped the engine.
    let engineStopInChain: Int
    /// The input channels the engine had before, and when the restart was
    /// decided, in seconds of the host's uptime (diagnostics only).
    let inputChannels: Int?
    let decidedAt: TimeInterval
}
