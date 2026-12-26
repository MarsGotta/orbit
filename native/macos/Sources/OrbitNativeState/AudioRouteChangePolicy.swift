import Foundation
import OrbitNativeProtocol

public enum AudioRouteChangeAction: Equatable, Sendable {
    case none(reason: String)
    case restartMicrophone
    /// A voice note was dictated over a live meeting: the meeting's microphone
    /// restarts on the new route and only the voice note ends.
    case restartMicrophoneCancellingVoiceNote
    /// macOS stopped the engine with the same devices: the same stream starts
    /// again on them, in the processing mode it had, whoever holds it.
    case restartStoppedEngine
    case cancelPlayback
    case stop(reason: String)
}

/// Facts from the host, without opening a device. A drain or the user's brake is never
/// authority to restart; continuous voice retains its processing safety cut.
public enum AudioRouteChangePolicy {
    /// `engineRunning`: the shared engine is rendering. When the hardware's rate
    /// or channels change, `AVAudioEngine` stops by itself and posts the same
    /// notification with the same devices; nobody restarted it (2026-12-21: a
    /// call's voice-processing aggregate reconfigured 307 ms into its start and
    /// the call heard 0 frames). `engineStopInChain`: this stop's number in
    /// its stream's chain (`AudioEngineRestart.stopNumber`); past
    /// `AudioEngineRestart.restartsPerChain` the restarts are a loop and it cuts.
    /// `recoveryInFlight`: a recovery of this stream is under way and owns it.
    public static func decide(stopped: Bool, closing: Bool, microphone: CaptureSlot,
                              processing: AudioProcessingMode, playback: Bool,
                              failure: String? = nil, recovering: Bool = false,
                              routeChanged: Bool?, purpose: NativeMicrophonePurpose?,
                              meetingUnderneath: Bool = false, engineRunning: Bool = true,
                              engineStopInChain: Int = 1,
                              recoveryInFlight: Bool = false) -> AudioRouteChangeAction {
        guard !stopped else { return .none(reason: "privacy_stopped") }
        // Whoever came first (the notification or the watchdog) recovers; what
        // arrives after it never starts a second recovery of the same stream.
        guard !recoveryInFlight else { return .none(reason: "audio_route_recovering") }
        guard !closing else { return .none(reason: "closing_or_draining") }
        if let failure { return .stop(reason: failure) }
        if routeChanged == false {
            guard microphone == .active || recovering, !engineRunning else {
                return .none(reason: "route_unchanged")
            }
            return engineStopInChain > AudioEngineRestart.restartsPerChain
                ? .stop(reason: "audio_engine_stopped_again") : .restartStoppedEngine
        }
        if microphone == .active || recovering {
            guard routeChanged != nil else { return .stop(reason: "audio_route_unobservable") }
            if processing == .voiceProcessing {
                return .stop(reason: "audio_device_changed_voice_processing")
            }
            switch purpose {
            case .meeting: return .restartMicrophone
            // A voice note alone stops once. Over a meeting, stopping it took
            // the whole meeting with it (both tracks): the meeting goes on.
            case .voiceNote:
                return meetingUnderneath
                    ? .restartMicrophoneCancellingVoiceNote : .stop(reason: "audio_device_changed_voice_note")
            case nil: return .stop(reason: "audio_device_changed_purpose_unknown")
            }
        }
        guard routeChanged != nil else { return .none(reason: "audio_route_unobservable") }
        return playback ? .cancelPlayback : .none(reason: "microphone_inactive")
    }
}

/// The engine a microphone's restart starts.
///
/// `AVAudioEngineConfigurationChange` leaves an engine macOS stopped with its
/// nodes attached and connected, for the app to start that same one again.
/// Orbit used to release it and make another, and with voice processing that
/// repeated the stop. A voice-processing unit owns an aggregate device, which
/// declares the speakers' reference with 6 channels and has 8 once it runs
/// (macOS 27.3.1, 2026-12-26); the unit reconfigures and macOS stops the
/// engine. Every new engine measured in a call went through it, 4 of 4 in one
/// chain. The one macOS stopped already has the 8: started again it stayed
/// running, 51 ms after the decision instead of about 2.5 s.
public enum AudioRestartEngine: String, Equatable, Sendable {
    /// The one macOS stopped, kept with its voice processing.
    case same
    /// A new one, the one before it released first.
    case new

    /// The engine `action` starts, or nil when it starts none. `stoppedKept`:
    /// the engine macOS stopped is still held. It is not once a stop released
    /// it or its own start failed; the attempt then goes on with a new one,
    /// within the same restart, chain and hold.
    public static func decide(_ action: AudioRouteChangeAction, stoppedKept: Bool) -> AudioRestartEngine? {
        switch action {
        case .restartStoppedEngine: return stoppedKept ? .same : .new
        case .restartMicrophone, .restartMicrophoneCancellingVoiceNote: return .new
        case .none, .cancelPlayback, .stop: return nil
        }
    }
}

/// The last restart of a stream's engine after macOS stopped it: which stop of
/// its chain it answered, and when, in seconds of the host's uptime, the
/// engine had started and the restart was over.
///
/// What the bound protects: a restart that itself makes macOS reconfigure and
/// stop the engine again, which would otherwise restart, cut playback and open
/// a gap forever. A stop of the same stream seen within `window` of the end of
/// the restart before it continues that chain; the stop past
/// `restartsPerChain` cuts as `audio_engine_stopped_again`. A whole window
/// with no stop ends the chain, and the next stop is the first of a new one.
///
/// Why these sizes, from the Macs measured (2026-12-21 and 2026-12-22): a
/// stop a restart causes is seen within about 1.3 s of that restart's end,
/// since the measured engine stopped 307 ms after it started and the watchdog
/// ticks every second, notification or not. Real stops come that fast too: a
/// rate change and its return 2 s later stopped a meeting's engine twice, the
/// second stop 1.8 s after a 178 ms restart (each seen 0.62 s after its
/// change), and a call's voice processing stopped its engine at the start in
/// 3 of 7 calls, restarts that took 2.3 s and 2.5 s and never stopped it
/// again. No window tells a loop from such real changes, so the chain does:
/// three restarts take a call's start stop plus a change and its return; the
/// fourth stop cuts. The 5 s window is nearly four times the 1.3 s a looping
/// stop needs, as the main thread was held about 2 s by a voice-processing
/// restart and a tick can come late. A loop is cut after three restarts:
/// about 3 × (2.5 s + 1.3 s) = 11.4 s from its first stop with voice
/// processing, 3 × (0.18 s + 1.3 s) = 4.4 s for a meeting, and at most
/// 3 × (2.5 s + 5 s) = 22.5 s if each stop came just inside the window.
///
/// The loop is real since macOS 27.3.1 (2026-12-23): in the 15 chains measured
/// no voice-processing restart, each on a new engine, stayed running. The one
/// timed on 2026-12-25 held the main thread about 2.5 s per restart, found
/// each stop within 1 ms of the restart's end and was cut 7.8 s after its
/// first stop. The sizes hold for it, so they stay; what changed is the engine
/// a restart starts (`AudioRestartEngine`). A restart whose same engine does
/// not start makes a new one too and may take twice as long; it is still one
/// restart of the chain, and a call's own 10 s hold in the daemon may then end
/// it first.
///
/// What it does not limit: stops of the same stream more than 5 s apart are
/// recovered however many there are, another stream starts its own chain, and
/// a change of device is decided apart.
public struct AudioEngineRestart: Equatable, Sendable {
    public static let window: TimeInterval = 5
    public static let restartsPerChain = 3

    public let streamID: String
    /// The number of the stop this restart answered within its chain, from 1.
    public let stopInChain: Int
    public let finishedAt: TimeInterval

    public init(streamID: String, stopInChain: Int, finishedAt: TimeInterval) {
        self.streamID = streamID
        self.stopInChain = stopInChain
        self.finishedAt = finishedAt
    }

    /// The number of a stop of `streamID` seen at `now` in its chain: the one
    /// after `last` within the window, or 1. A time before `last` ended is
    /// read as within it.
    public static func stopNumber(after last: AudioEngineRestart?, streamID: String?,
                                  now: TimeInterval) -> Int {
        guard let last, streamID == last.streamID, now < last.finishedAt + window else { return 1 }
        return last.stopInChain + 1
    }
}

public enum CaptureHealthAction: Equatable, Sendable {
    /// Nothing to do: no live microphone, a recovery owns it, or it is healthy.
    case none
    /// The engine is not running: decided as the configuration change that
    /// stopped it is (`AudioRouteChangePolicy`), whether or not it arrived.
    case recoverStoppedEngine
    case stop(reason: String)
}

/// The once-a-second look at a live microphone. Each cut names the condition
/// that failed: one name for all four once hid that the engine had stopped.
public enum CaptureHealthPolicy {
    /// `voiceProcessing`: the readback of a graph configured for voice
    /// processing, nil when the microphone is unprocessed.
    public static func decide(stopped: Bool, microphone: CaptureSlot, recoveryInFlight: Bool,
                              engineRunning: Bool,
                              voiceProcessing: AudioProcessingObservation?) -> CaptureHealthAction {
        guard !stopped, microphone == .active, !recoveryInFlight else { return .none }
        guard engineRunning else { return .recoverStoppedEngine }
        guard let voiceProcessing else { return .none }
        // `bypassed` and the shared reference read false whenever processing is
        // off, so the first condition that fails is the one named.
        if !voiceProcessing.enabled { return .stop(reason: "voice_processing_disabled") }
        if voiceProcessing.bypassed { return .stop(reason: "voice_processing_bypassed") }
        if !voiceProcessing.sharedPlaybackReference {
            return .stop(reason: "voice_processing_reference_disconnected")
        }
        return .none
    }
}

/// A restart exists even when no prior frame arrived. Unknown timing stays
/// unknown; neither notification arrival nor restart completion is captured PCM.
public struct AudioRouteResume: Equatable, Sendable {
    /// Why the producer started again, as its `gap` says it: the daemon cancels
    /// a voice note over a device change, never over an engine restart.
    public enum Cause: String, Equatable, Sendable {
        /// A meeting's microphone moved to the new default device.
        case deviceChanged = "audio_device_changed"
        /// macOS stopped the engine on the same devices and the same stream
        /// started again on them, in the same mode and pipeline.
        case engineRestarted = "audio_engine_restarted"
    }

    public let previousEndNS: UInt64?
    public let cause: Cause
    public init(previousEndNS: UInt64?, cause: Cause = .deviceChanged) {
        self.previousEndNS = previousEndNS
        self.cause = cause
    }

    public func durationNS(until firstFrameNS: UInt64) -> UInt64? {
        guard let previousEndNS, firstFrameNS >= previousEndNS else { return nil }
        return firstFrameNS - previousEndNS
    }
}
