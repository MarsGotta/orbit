import Foundation

/// The live microphone stream an engine's stop is said of, as
/// `audio_engine_stopped`, the moment the engine posts it.
///
/// What it protects: the engine posts its stop on a queue of its own, while
/// the main thread, which finds the stop and decides what follows
/// (`AudioRouteChangePolicy`, `CaptureHealthPolicy`), may be held: 3318 and
/// 3126 ms around a voice-processing start on 2026-12-22. A call with no frame
/// for 3 s is cut as `no_audio`; said at once, the daemon holds it as it holds
/// a restart. It decides nothing: whether to restart or to cut stays on main.
///
/// Said once per stop, since one stop can post several changes, and only of a
/// live stream: none before its engine started, and none once a stop or a
/// restart disabled it, so the changes a restart makes itself are never a stop
/// of the stream it ended. The next stream, or the same one started again,
/// is said anew.
public struct EngineStopNotice: Equatable, Sendable {
    private var liveStreamID: String?

    public init() {}

    /// The stream's engine started with its tap installed: frames are due.
    public mutating func streamLive(_ streamID: String) {
        liveStreamID = streamID
    }

    /// A stop or a restart disabled the stream: no frame is due.
    public mutating func streamEnded() {
        liveStreamID = nil
    }

    /// The engine posted that it stopped: the stream to say it of, or nil
    /// when none is live or this stop was already said.
    public mutating func engineStopped() -> String? {
        defer { liveStreamID = nil }
        return liveStreamID
    }
}
