import Foundation

/// Why the helper refuses work that needs its privacy state (calendars,
/// window inventory, screenshots, selected text, application identities)
/// at this moment, each cause under its own code.
///
/// One `stopped` flag once covered all four, and every refusal said
/// `privacy_stopped`: during a call the restart of a microphone engine macOS
/// stopped made the calendar answer that the user had stopped Orbit
/// (2026-12-22, 5 of 11 calls measured). Only the user's latch says
/// `privacy_stopped` now.
public enum HostStop: String, Error, Equatable, Sendable, CaseIterable {
    /// The user's privacy stop. Only a rearm lifts it.
    case privacyStopped = "privacy_stopped"
    /// The helper is quitting: nothing started now can be answered.
    case helperQuitting = "helper_quitting"
    /// The helper does not hear the daemon: the pipe closed, or the beats
    /// stopped for longer than `DaemonChannelHealth.beatTimeout`. Any command
    /// read from the daemon lifts it.
    case daemonDisconnected = "daemon_disconnected"
    /// Capture stopped and its cleanup still runs: the drain of a stop that
    /// is not the user's (sleep, a silent daemon, a lost device) or the
    /// restart of an engine macOS stopped. It ends by itself. The daemon
    /// already names a stop that is not the user's `capture_stopped`.
    case captureStopped = "capture_stopped"

    /// The cause that answers now, or nil when nothing stops the work. The
    /// user's latch always wins; after it, the cause that lasts longest, so
    /// the caller hears the one still true once the passing ones are over.
    public static func current(latched: Bool, quitting: Bool, connected: Bool,
                               cleanupInFlight: Bool) -> HostStop? {
        if latched { return .privacyStopped }
        if quitting { return .helperQuitting }
        if !connected { return .daemonDisconnected }
        if cleanupInFlight { return .captureStopped }
        return nil
    }
}
