import XCTest
@testable import OrbitNativeProtocol

/// Which cause the helper names when its privacy-gated work is refused.
final class HostStopTests: XCTestCase {
    private func cause(latched: Bool = false, quitting: Bool = false, connected: Bool = true,
                       cleanup: Bool = false) -> HostStop? {
        HostStop.current(latched: latched, quitting: quitting, connected: connected, cleanupInFlight: cleanup)
    }

    func testNothingStopsTheWorkWhenNoCauseHolds() {
        XCTAssertNil(cause())
    }

    func testEachCauseAloneIsNamedByItsOwnCode() {
        XCTAssertEqual(cause(latched: true), .privacyStopped)
        XCTAssertEqual(cause(quitting: true), .helperQuitting)
        XCTAssertEqual(cause(connected: false), .daemonDisconnected)
        XCTAssertEqual(cause(cleanup: true), .captureStopped)
    }

    /// The user's latch wins over every other cause, in every combination.
    func testTheUsersLatchAlwaysWins() {
        for quitting in [false, true] {
            for connected in [false, true] {
                for cleanup in [false, true] {
                    XCTAssertEqual(cause(latched: true, quitting: quitting, connected: connected, cleanup: cleanup),
                                   .privacyStopped, "quitting=\(quitting) connected=\(connected) cleanup=\(cleanup)")
                }
            }
        }
    }

    /// After the latch, the cause that lasts longest: a quit, then a daemon
    /// not heard, then a cleanup that ends by itself.
    func testTheLongestLastingCauseComesBeforeAPassingOne() {
        XCTAssertEqual(cause(quitting: true, connected: false, cleanup: true), .helperQuitting)
        XCTAssertEqual(cause(connected: false, cleanup: true), .daemonDisconnected)
    }

    /// A restart of the microphone or a stop that is not the user's never
    /// says that the user stopped Orbit.
    func testOnlyTheLatchSaysPrivacyStopped() {
        for quitting in [false, true] {
            for connected in [false, true] {
                for cleanup in [false, true] {
                    XCTAssertNotEqual(cause(quitting: quitting, connected: connected, cleanup: cleanup),
                                      .privacyStopped)
                }
            }
        }
    }
}
