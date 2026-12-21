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
    /// the call heard 0 frames). `recentEngineRestart`: this stream's engine was
    /// already restarted for such a stop within `AudioEngineRestart.window`.
    /// `recoveryInFlight`: a recovery of this stream is under way and owns it.
    public static func decide(stopped: Bool, closing: Bool, microphone: CaptureSlot,
                              processing: AudioProcessingMode, playback: Bool,
                              failure: String? = nil, recovering: Bool = false,
                              routeChanged: Bool?, purpose: NativeMicrophonePurpose?,
                              meetingUnderneath: Bool = false, engineRunning: Bool = true,
                              recentEngineRestart: Bool = false,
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
            return recentEngineRestart ? .stop(reason: "audio_engine_stopped_again") : .restartStoppedEngine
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

/// The last restart of a stream's engine after macOS stopped it, in seconds of
/// the host's uptime when that restart had started the new engine.
public struct AudioEngineRestart: Equatable, Sendable {
    /// What it protects: a restart that itself makes macOS reconfigure and stop
    /// the engine again, which would otherwise restart, cut playback and open a
    /// gap over and over. Why 5 s: in the call measured on a Mac (2026-12-21)
    /// the engine stopped 307 ms after it started, the notification arrived at
    /// 443 ms and the watchdog cut at 537 ms; it stopped once per start. The
    /// watchdog ticks every second, so a stop a restart causes is seen within
    /// about 1.3 s of that restart's start, notification or not; 5 s is nearly
    /// four times that. It counts from when the new engine started: the 536 ms
    /// and 440 ms the voice-processing aggregate took to configure before
    /// starting are not in it. What it does not limit: a stop more than 5 s
    /// after a restart is recovered again, however many there are, and a change
    /// of device is decided apart.
    public static let window: TimeInterval = 5

    public let streamID: String
    public let startedAt: TimeInterval

    public init(streamID: String, startedAt: TimeInterval) {
        self.streamID = streamID
        self.startedAt = startedAt
    }

    /// Whether a stop of `streamID` seen at `now` follows this restart within
    /// the window. A time before the restart is read as within it.
    public func isRecent(streamID: String?, now: TimeInterval) -> Bool {
        streamID == self.streamID && now < startedAt + Self.window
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
