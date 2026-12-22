import XCTest
@testable import OrbitNativeState

/// `no_capture_frames` is said for a stream whose frames stopped, never for
/// the seconds a start or an engine restart held the helper before its first
/// drain, nor once the stream was disabled for a stop or a restart.
/// (2026-12-22: a call's voice-processing restart took 3.29 s.)
final class CaptureFrameWatchTests: XCTestCase {
    func testASlowStartIsCountedFromTheFirstDrainNotFromBeforeIt() {
        // The relay was made at 100 s; its engine took 3.25 s to start, and
        // only then did it begin draining.
        var watch = CaptureFrameWatch(startedAt: 103.25)
        XCTAssertFalse(watch.shouldWarn(at: 103.25))
        XCTAssertFalse(watch.shouldWarn(at: 106.25))
        XCTAssertTrue(watch.shouldWarn(at: 106.5))
    }

    func testFramesThatStopAreSaidOncePerSilence() {
        var watch = CaptureFrameWatch(startedAt: 0)
        watch.frameArrived(at: 1)
        XCTAssertFalse(watch.shouldWarn(at: 4))
        XCTAssertTrue(watch.shouldWarn(at: 4.1))
        XCTAssertFalse(watch.shouldWarn(at: 9), "said once per silence")
        watch.frameArrived(at: 10)
        XCTAssertFalse(watch.shouldWarn(at: 12))
        XCTAssertTrue(watch.shouldWarn(at: 13.5), "a new silence is said again")
    }

    func testAStreamDisabledForAStopOrARestartIsNeverSaid() {
        var watch = CaptureFrameWatch(startedAt: 0)
        watch.frameArrived(at: 1)
        watch.end()
        XCTAssertFalse(watch.shouldWarn(at: 4.4), "the restart held the main thread 3.3 s")
        XCTAssertFalse(watch.shouldWarn(at: 60))
        watch.frameArrived(at: 61)
        XCTAssertFalse(watch.shouldWarn(at: 65), "a drained tail does not rearm it")
    }
}
