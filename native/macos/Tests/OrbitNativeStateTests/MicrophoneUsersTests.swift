import XCTest
@testable import OrbitNativeState

final class MicrophoneUsersTests: XCTestCase {
    private let zoom = ResponsibleApplication(pid: 300, bundleID: "us.zoom.xos", name: "zoom.us")
    private let chrome = ResponsibleApplication(pid: 200, bundleID: "com.google.Chrome", name: "Google Chrome")
    private let orbit = ResponsibleApplication(pid: 100, bundleID: "app.orbit.companion", name: "Orbit")

    private func resolve(_ table: [Int32: ResponsibleApplication]) -> (Int32) -> ResponsibleApplication? {
        { table[$0] }
    }

    func testOnlyProcessesRunningInputCount() {
        let result = MicrophoneUsers.reportable(
            [.init(pid: 300, runningInput: true), .init(pid: 200, runningInput: false)],
            ownPID: 1, ownBundlePrefix: "app.orbit", resolve: resolve([300: zoom, 200: chrome]))
        XCTAssertEqual(result.map(\.bundleID), ["us.zoom.xos"])
    }

    func testABrowserHelperIsReportedAsItsBrowserOnce() {
        let result = MicrophoneUsers.reportable(
            [.init(pid: 201, runningInput: true), .init(pid: 202, runningInput: true)],
            ownPID: 1, ownBundlePrefix: "app.orbit", resolve: resolve([201: chrome, 202: chrome]))
        XCTAssertEqual(result, [MeetingApplication(applicationPID: 200, bundleID: "com.google.Chrome", name: "Google Chrome")])
    }

    func testOrbitNeverDetectsItsOwnRecording() {
        let byPID = MicrophoneUsers.reportable(
            [.init(pid: 100, runningInput: true)],
            ownPID: 100, ownBundlePrefix: "nothing", resolve: resolve([100: orbit]))
        let byBundle = MicrophoneUsers.reportable(
            [.init(pid: 101, runningInput: true)],
            ownPID: 1, ownBundlePrefix: "app.orbit", resolve: resolve([101: orbit]))
        XCTAssertEqual(byPID, [])
        XCTAssertEqual(byBundle, [])
    }

    func testAProcessWithoutAVisibleApplicationIsLeftOut() {
        let result = MicrophoneUsers.reportable(
            [.init(pid: 50, runningInput: true)],
            ownPID: 1, ownBundlePrefix: "app.orbit", resolve: { _ in nil })
        XCTAssertEqual(result, [])
    }

    func testTheSameSetAlwaysComparesEqual() {
        let processes: [MicrophoneProcess] = [.init(pid: 300, runningInput: true), .init(pid: 201, runningInput: true)]
        let table = resolve([300: zoom, 201: chrome])
        let first = MicrophoneUsers.reportable(processes, ownPID: 1, ownBundlePrefix: "app.orbit", resolve: table)
        let second = MicrophoneUsers.reportable(processes.reversed(), ownPID: 1, ownBundlePrefix: "app.orbit", resolve: table)
        XCTAssertEqual(first, second)
        XCTAssertEqual(first.map(\.applicationPID), [200, 300])
    }

    func testTheListIsBounded() {
        var processes = [MicrophoneProcess]()
        var table = [Int32: ResponsibleApplication]()
        for pid in Int32(1000)..<1040 {
            processes.append(.init(pid: pid, runningInput: true))
            table[pid] = .init(pid: pid, bundleID: "com.example.\(pid)", name: "App \(pid)")
        }
        let result = MicrophoneUsers.reportable(processes, ownPID: 1, ownBundlePrefix: "app.orbit", resolve: resolve(table))
        XCTAssertEqual(result.count, MicrophoneUsers.maximum)
    }

    private struct ReadFailure: Error, Equatable { let status: String }

    /// Reads one listed process that fails with `status` and leaves the list
    /// after `leavesAfter` nanoseconds (nil: never), on a clock only `pause`
    /// moves, 1 ms at a time. Returns what was read and the time waited.
    private func readEndedProcess(status: String, leavesAfter: UInt64?) throws -> (process: MicrophoneProcess?, waited: UInt64) {
        var clock: UInt64 = 7_000_000_000
        let start = clock
        let process: MicrophoneProcess? = try EndedAudioProcess.present({ throw ReadFailure(status: status) },
            stillListed: { leavesAfter.map { clock < start + $0 } ?? true },
            now: { clock }, pause: { clock += 1_000_000 })
        return (process, clock - start)
    }

    private let statuses = ["who?", "!obj", "what"]

    func testAnUnreadableProcessThatLeavesTheListEndedWhateverItsStatus() throws {
        for status in statuses {
            let gone = try readEndedProcess(status: status, leavesAfter: 0)
            XCTAssertNil(gone.process, status)
            XCTAssertEqual(gone.waited, 0, "already off the list: nothing to wait for")
            // The slowest measured left after 0.2 ms: one wait.
            let late = try readEndedProcess(status: status, leavesAfter: 200_000)
            XCTAssertNil(late.process, status)
            XCTAssertEqual(late.waited, 1_000_000)
        }
    }

    func testAnUnreadableProcessStillListedFailsWithItsOwnStatusAfterTheBound() {
        for status in statuses {
            XCTAssertThrowsError(try readEndedProcess(status: status, leavesAfter: nil)) {
                XCTAssertEqual($0 as? ReadFailure, ReadFailure(status: status))
            }
            XCTAssertThrowsError(try readEndedProcess(status: status,
                leavesAfter: EndedAudioProcess.delistingBoundNanoseconds + 1)) {
                XCTAssertEqual($0 as? ReadFailure, ReadFailure(status: status))
            }
        }
        XCTAssertEqual(EndedAudioProcess.delistingBoundNanoseconds, 50_000_000)
    }

    func testAListThatCannotBeReadAgainIsAFailureNotAnEndedProcess() {
        XCTAssertThrowsError(try EndedAudioProcess.present({ () throws -> Int in throw ReadFailure(status: "who?") },
            stillListed: { throw ReadFailure(status: "stop") }, now: { 0 }, pause: {})) {
            XCTAssertEqual($0 as? ReadFailure, ReadFailure(status: "stop"))
        }
    }

    func testAReadableProcessNeverAsksForTheListAgain() throws {
        let process = MicrophoneProcess(pid: 300, runningInput: true)
        let read = try EndedAudioProcess.present({ process },
            stillListed: { XCTFail("the read succeeded"); return true }, now: { 0 }, pause: {})
        XCTAssertEqual(read, process)
    }
}
