import Darwin
import Foundation
import XCTest
@testable import OrbitNativeHost
@testable import OrbitNativeProtocol

/// The helper's changes in a folder at «Leer y cambiar», on a real temporary
/// folder of the test's own: never through a link, never over what is there,
/// and only in the canonical folder the daemon admitted. Nothing is sent to
/// the person's Trash (that would put the test's files in it): the Trash is
/// covered by its causes, and the daemon refuses a folder's root before the
/// helper hears of it. The folder names are invented.
final class AssistantFileChangesTests: XCTestCase {
    private var root: URL!
    private var inside: URL!
    private var outside: URL!

    override func setUpWithError() throws {
        let base = FileManager.default.temporaryDirectory
            .appendingPathComponent("orbit-assistant-changes-\(UUID().uuidString)")
        inside = base.appendingPathComponent("Nubaria")
        outside = base.appendingPathComponent("Privado")
        try FileManager.default.createDirectory(at: inside, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: outside, withIntermediateDirectories: true)
        root = base
    }

    override func tearDownWithError() throws {
        if let root { try? FileManager.default.removeItem(at: root) }
    }

    private func canonical(_ url: URL) throws -> String {
        guard case .success(let path) = AssistantPaths.canonical(url.path) else {
            throw XCTSkip("realpath failed on the fixture")
        }
        return path
    }

    private func bookmark(_ url: URL) throws -> AssistantFolderBookmark {
        AssistantFolderBookmark(id: "folder-1",
                                bookmark_base64: try AssistantBookmarks.create(for: url).base64EncodedString())
    }

    private func target(_ name: String, in folder: URL? = nil) throws -> AssistantChangeTarget {
        AssistantChangeTarget(folder: try bookmark(inside), parent: try canonical(folder ?? inside), name: name)
    }

    private func fields<T: Decodable>(_ type: T.Type, _ value: [String: Any]) throws -> T {
        try JSONDecoder().decode(type, from: JSONSerialization.data(withJSONObject: value))
    }

    private func write(_ name: String, _ text: String, _ mode: String) throws -> [String: Any] {
        let target = try target(name)
        return try AssistantFiles.writeNow(fields(AssistantFilesWriteFields.self, [
            "target": ["folder": ["id": target.folder.id, "bookmark_base64": target.folder.bookmark_base64],
                       "parent": target.parent, "name": name],
            "text": text, "mode": mode]))
    }

    private func failure(_ work: () throws -> Any) -> AssistantFilesFailure? {
        do { _ = try work(); return nil } catch { return error as? AssistantFilesFailure }
    }

    // MARK: Pure rules

    func testEveryChangeCommandFixtureDecodes() throws {
        var fixtures = URL(fileURLWithPath: #filePath)
        for _ in 0..<5 { fixtures.deleteLastPathComponent() }
        fixtures.appendPathComponent("contracts/fixtures/native/commands")
        for name in ["assistant_folder_renew", "assistant_files_write", "assistant_files_make_folder",
                     "assistant_files_move", "assistant_files_trash"] {
            let frame = try NativeWireCommand.decode(
                Data(contentsOf: fixtures.appendingPathComponent("\(name).json")))
            XCTAssertEqual(frame.command, name)
        }
    }

    func testTheCausesOfTheDiskAreSaidAsSuch() {
        XCTAssertEqual(AssistantFileCause.change(errno: ENOSPC), .noSpace)
        XCTAssertEqual(AssistantFileCause.change(errno: EACCES), .permissionDenied(errno: EACCES))
        XCTAssertEqual(AssistantFileCause.change(errno: EROFS), .readOnlyVolume)
        XCTAssertEqual(AssistantFileCause.change(errno: EEXIST), .alreadyExists)
        XCTAssertEqual(AssistantFileCause.change(errno: EXDEV), .crossVolume)
        XCTAssertEqual(AssistantFileCause.change(errno: EIO), .writeFailed(errno: EIO))
        XCTAssertEqual(AssistantChangeDirectory.trashCause(
            NSError(domain: NSCocoaErrorDomain, code: NSFeatureUnsupportedError)), .noTrash)
        XCTAssertEqual(AssistantFileCause.partlyWritten(writtenBytes: 4096, errno: ENOSPC).fields["kind"] as? String,
                       "partly_written")
        XCTAssertFalse(AssistantChangeName.isValid(".."))
        XCTAssertFalse(AssistantChangeName.isValid("a/b"))
        XCTAssertTrue(AssistantChangeName.isValid("acta.md"))
    }

    // MARK: Resolution

    func testAChangeResolvesItsFolderAndDescribesItsLastNameWithoutFollowingIt() throws {
        let new = AssistantFiles.changeEntry(inside.appendingPathComponent("acta.md").path)
        XCTAssertEqual(new["state"] as? String, "parent_found")
        XCTAssertEqual(new["parent"] as? String, try canonical(inside))
        let secret = outside.appendingPathComponent("claves.txt")
        try Data("secreto".utf8).write(to: secret)
        let link = inside.appendingPathComponent("atajo.txt")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: secret)
        let found = AssistantFiles.changeEntry(link.path)
        XCTAssertEqual(found["state"] as? String, "found")
        XCTAssertEqual(found["kind"] as? String, "link")
        XCTAssertEqual(found["path"] as? String, try canonical(inside) + "/atajo.txt")
        // A folder link on the way leads its folder out: the daemon refuses it.
        let door = inside.appendingPathComponent("puerta")
        try FileManager.default.createSymbolicLink(at: door, withDestinationURL: outside)
        let through = AssistantFiles.changeEntry(door.appendingPathComponent("nuevo.md").path)
        XCTAssertEqual(through["parent"] as? String, try canonical(outside))
        XCTAssertEqual(AssistantFiles.changeEntry(inside.appendingPathComponent("no/acta.md").path)["state"] as? String,
                       "not_found")
        // The folder itself is there, as a folder: the daemon keeps its root.
        let rootEntry = AssistantFiles.changeEntry(inside.path)
        XCTAssertEqual(rootEntry["kind"] as? String, "folder")
    }

    // MARK: Changes

    func testCreateMakesANewFileAndNeverOneThatExists() throws {
        let created = try write("acta.md", "# Acta\n", "create")
        XCTAssertEqual(created["change"] as? String, "written")
        XCTAssertEqual(created["bytes_written"] as? Int, 7)
        XCTAssertEqual(try String(contentsOf: inside.appendingPathComponent("acta.md"), encoding: .utf8), "# Acta\n")
        XCTAssertEqual(failure { try self.write("acta.md", "otra", "create") }, .file(.alreadyExists))
        XCTAssertEqual(try String(contentsOf: inside.appendingPathComponent("acta.md"), encoding: .utf8), "# Acta\n")
    }

    func testReplaceIsWholeAtOnceAndAppendAddsAtTheEnd() throws {
        _ = try write("acta.md", "uno\n", "create")
        let replaced = try write("acta.md", "dos\n", "replace")
        XCTAssertEqual(replaced["size_bytes"] as? UInt64, 4)
        let appended = try write("acta.md", "tres\n", "append")
        XCTAssertEqual(appended["size_bytes"] as? UInt64, 9)
        XCTAssertEqual(try String(contentsOf: inside.appendingPathComponent("acta.md"), encoding: .utf8), "dos\ntres\n")
        // Nothing is left beside it.
        let names = try FileManager.default.contentsOfDirectory(atPath: inside.path)
        XCTAssertEqual(names, ["acta.md"])
        XCTAssertEqual(failure { try self.write("falta.md", "x", "replace") }, .file(.notFound))
    }

    func testALinkInsideTheFolderThatLeadsOutIsNeverWrittenThrough() throws {
        let secret = outside.appendingPathComponent("claves.txt")
        try Data("secreto".utf8).write(to: secret)
        try FileManager.default.createSymbolicLink(at: inside.appendingPathComponent("atajo.txt"),
                                                   withDestinationURL: secret)
        XCTAssertEqual(failure { try self.write("atajo.txt", "x", "append") }, .file(.link))
        XCTAssertEqual(failure { try self.write("atajo.txt", "x", "replace") }, .file(.link))
        XCTAssertEqual(failure { try self.write("atajo.txt", "x", "create") }, .file(.alreadyExists))
        XCTAssertEqual(try String(contentsOf: secret, encoding: .utf8), "secreto")
        // A parent that is no longer the canonical path admitted is not opened.
        let door = inside.appendingPathComponent("puerta")
        try FileManager.default.createSymbolicLink(at: door, withDestinationURL: outside)
        let through = AssistantChangeTarget(folder: try bookmark(inside), parent: door.path, name: "nuevo.md")
        XCTAssertEqual(failure { try AssistantChangeDirectory.open(through) }, .file(.changed))
        XCTAssertFalse(FileManager.default.fileExists(atPath: outside.appendingPathComponent("nuevo.md").path))
    }

    func testAMoveRenamesAndNeverGoesOverWhatIsThere() throws {
        _ = try write("a.md", "a", "create")
        _ = try write("b.md", "b", "create")
        let move = { (to: String) in
            try AssistantFiles.moveNow(self.fields(AssistantFilesMoveFields.self, [
                "from": ["folder": ["id": "folder-1", "bookmark_base64": try self.bookmark(self.inside).bookmark_base64],
                         "parent": try self.canonical(self.inside), "name": "a.md"],
                "to": ["folder": ["id": "folder-1", "bookmark_base64": try self.bookmark(self.inside).bookmark_base64],
                       "parent": try self.canonical(self.inside), "name": to]]))
        }
        guard case .fileAt(_, let cause)? = failure({ try move("b.md") }) else {
            return XCTFail("a move over an existing file was not refused")
        }
        XCTAssertEqual(cause, .alreadyExists)
        XCTAssertEqual(try String(contentsOf: inside.appendingPathComponent("b.md"), encoding: .utf8), "b")
        let moved = try move("c.md")
        XCTAssertEqual(moved["change"] as? String, "moved")
        XCTAssertTrue(FileManager.default.fileExists(atPath: inside.appendingPathComponent("c.md").path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: inside.appendingPathComponent("a.md").path))
    }

    func testANewFolderIsMadeOnceAndARenewedBookmarkFindsTheFolder() throws {
        let made = try AssistantFiles.makeFolderNow(fields(AssistantFilesTargetFields.self, [
            "target": ["folder": ["id": "folder-1", "bookmark_base64": try bookmark(inside).bookmark_base64],
                       "parent": try canonical(inside), "name": "2026"]]))
        XCTAssertEqual(made["change"] as? String, "folder_made")
        var isFolder: ObjCBool = false
        XCTAssertTrue(FileManager.default.fileExists(atPath: inside.appendingPathComponent("2026").path,
                                                     isDirectory: &isFolder) && isFolder.boolValue)
        XCTAssertEqual(failure {
            try AssistantFiles.makeFolderNow(self.fields(AssistantFilesTargetFields.self, [
                "target": ["folder": ["id": "folder-1", "bookmark_base64": try self.bookmark(self.inside).bookmark_base64],
                           "parent": try self.canonical(self.inside), "name": "2026"]]))
        }, .file(.alreadyExists))
        let renewed = try AssistantFiles.renewNow(fields(AssistantFolderRenewFields.self, [
            "folder": ["id": "folder-1", "bookmark_base64": try bookmark(inside).bookmark_base64]]))
        let data = try XCTUnwrap(Data(base64Encoded: try XCTUnwrap(renewed["bookmark_base64"] as? String)))
        XCTAssertEqual(try canonical(try AssistantBookmarks.resolve(data).url), try canonical(inside))
    }
}
