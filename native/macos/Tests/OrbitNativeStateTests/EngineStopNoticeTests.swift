import XCTest
@testable import OrbitNativeState

/// `audio_engine_stopped` is said of the live microphone stream, once per
/// stop, never of a stream that has not started or that a stop or a restart
/// has disabled, and again for the stream a restart started.
final class EngineStopNoticeTests: XCTestCase {
    func testALiveStreamsStopIsSaidOnce() {
        var notice = EngineStopNotice()
        notice.streamLive("stream-call")
        XCTAssertEqual(notice.engineStopped(), "stream-call")
        XCTAssertNil(notice.engineStopped(), "one stop can post several changes")
    }

    func testNoStreamOrADisabledOneIsNeverSaid() {
        var notice = EngineStopNotice()
        XCTAssertNil(notice.engineStopped(), "no stream had started")
        notice.streamLive("stream-call")
        notice.streamEnded()
        XCTAssertNil(notice.engineStopped(), "a restart's own changes are not a stop of the stream it ended")
    }

    func testTheStreamARestartStartedIsSaidAgain() {
        var notice = EngineStopNotice()
        notice.streamLive("stream-call")
        XCTAssertEqual(notice.engineStopped(), "stream-call")
        notice.streamEnded()
        notice.streamLive("stream-call")
        XCTAssertEqual(notice.engineStopped(), "stream-call", "the second stop of a chain")
    }
}
