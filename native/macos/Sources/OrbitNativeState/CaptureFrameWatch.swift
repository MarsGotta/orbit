import Foundation

/// The helper's own look at a capture stream that stopped delivering frames,
/// said once per silence as `no_capture_frames`. Times are seconds of the
/// host's uptime.
///
/// What it protects: a stream whose tap still stands but whose frames stopped
/// must say so, even if nothing else notices. Why 3 s: a running relay drains
/// every 10 ms, so three seconds without one block is no scheduling delay; it
/// is the window the daemon gives a call (`CALL_AUDIO_SILENCE_LIMIT`), and the
/// two are independent and need not agree.
///
/// What it does not count: the time before the relay began draining (a
/// voice-processing start or engine restart held the main thread up to 3.3 s
/// on 2026-12-22 before its first drain), and anything after the stream was
/// disabled for a stop or a restart, when its tap is already gone and no
/// frame is due.
public struct CaptureFrameWatch: Equatable, Sendable {
    public static let silenceLimit: TimeInterval = 3

    private var lastFrameAt: TimeInterval
    private var warned = false
    private var ended = false

    /// The relay began draining at `startedAt`.
    public init(startedAt: TimeInterval) {
        lastFrameAt = startedAt
    }

    public mutating func frameArrived(at now: TimeInterval) {
        lastFrameAt = now
        warned = false
    }

    /// The stream is being stopped or restarted: its tap is gone.
    public mutating func end() {
        ended = true
    }

    /// Whether `no_capture_frames` is said at `now`: once per silence.
    public mutating func shouldWarn(at now: TimeInterval) -> Bool {
        guard !ended, !warned, now - lastFrameAt > Self.silenceLimit else { return false }
        warned = true
        return true
    }
}
