import Darwin
import Foundation
import OrbitNativeProtocol

/// Changes in a folder at «Leer y cambiar», on places the daemon admitted
/// (`orbit_core::assistant_files::admit_change`): each one from the descriptor
/// of the folder it is in, opened only while that folder is still the
/// canonical path the daemon admitted, and never through a link
/// (`O_NOFOLLOW`, `AT_SYMLINK_NOFOLLOW`). Nothing replaces what it did not
/// name: a new file is `O_CREAT|O_EXCL`, a new folder `mkdirat`, a move
/// `renameatx_np` with `RENAME_EXCL`. A replace is written beside the file and
/// renamed over it, so a reader sees the old text or the new. What is deleted
/// goes to the Trash (`FileManager.trashItem`). No path or content is logged.
extension AssistantFiles {
    package func renew(_ fields: AssistantFolderRenewFields) async throws -> [String: Any] {
        try await run { try Self.renewNow(fields) }
    }

    package func write(_ fields: AssistantFilesWriteFields) async throws -> [String: Any] {
        try await run { try Self.writeNow(fields) }
    }

    package func makeFolder(_ fields: AssistantFilesTargetFields) async throws -> [String: Any] {
        try await run { try Self.makeFolderNow(fields) }
    }

    package func move(_ fields: AssistantFilesMoveFields) async throws -> [String: Any] {
        try await run { try Self.moveNow(fields) }
    }

    package func trash(_ fields: AssistantFilesTargetFields) async throws -> [String: Any] {
        try await run { try Self.trashNow(fields) }
    }

    // MARK: Resolution of a change's paths

    /// Where a change's `path` would be: its folder resolved with `realpath`
    /// (links and `..` followed) and its last name described as it is
    /// (`lstat`: a link is a link). `parent_found` when nothing is there yet.
    static func changeEntry(_ path: String) -> [String: Any] {
        let name = (path as NSString).lastPathComponent
        guard AssistantChangeName.isValid(name) else {
            return ["state": "unavailable", "cause": AssistantFileCause.notFound.fields]
        }
        switch AssistantPaths.canonical((path as NSString).deletingLastPathComponent) {
        case .failure(let error) where error.value == ENOENT || error.value == ENOTDIR:
            return ["state": "not_found"]
        case .failure(let error):
            return ["state": "unavailable", "cause": AssistantFileCause.readFailed(errno: error.value).fields]
        case .success(let parent):
            let full = (parent as NSString).appendingPathComponent(name)
            var status = stat()
            guard lstat(full, &status) == 0 else {
                let error = errno
                return error == ENOENT
                    ? ["state": "parent_found", "parent": parent]
                    : ["state": "unavailable", "cause": AssistantFileCause.readFailed(errno: error).fields]
            }
            var found: [String: Any] = ["state": "found", "path": full,
                                        "kind": AssistantPaths.kind(status.st_mode, link: true),
                                        "size_bytes": UInt64(max(0, status.st_size))]
            found["modified_ms"] = AssistantPaths.milliseconds(status.st_mtimespec)
            return found
        }
    }

    // MARK: The bookmark

    /// A new bookmark of the folder, made without read-only scope, before
    /// its level is raised to «Leer y cambiar».
    static func renewNow(_ fields: AssistantFolderRenewFields) throws -> [String: Any] {
        let folder = try AssistantOpenedFolder.require(fields.folder)
        defer { folder.close() }
        do {
            let bookmark = try AssistantBookmarks.create(for: folder.url)
            return ["path": folder.canonical, "bookmark_base64": bookmark.base64EncodedString()]
        } catch {
            let error = error as NSError
            throw AssistantFilesFailure.folder(id: fields.folder.id,
                                               .bookmarkUnresolvable(domain: error.domain, code: error.code))
        }
    }

    // MARK: The changes

    static func writeNow(_ fields: AssistantFilesWriteFields) throws -> [String: Any] {
        let target = fields.target
        let folder = try AssistantOpenedFolder.require(target.folder)
        defer { folder.close() }
        let directory = try AssistantChangeDirectory.open(target)
        defer { close(directory) }
        let bytes = [UInt8](fields.text.utf8)
        let size: UInt64
        switch fields.mode {
        case .create: size = try AssistantChangeDirectory.create(bytes, named: target.name, in: directory)
        case .replace: size = try AssistantChangeDirectory.replace(bytes, named: target.name, in: directory)
        case .append: size = try AssistantChangeDirectory.append(bytes, named: target.name, in: directory)
        }
        return ["change": "written", "path": target.path, "mode": fields.mode.rawValue,
                "bytes_written": bytes.count, "size_bytes": size]
    }

    static func makeFolderNow(_ fields: AssistantFilesTargetFields) throws -> [String: Any] {
        let target = fields.target
        let folder = try AssistantOpenedFolder.require(target.folder)
        defer { folder.close() }
        let directory = try AssistantChangeDirectory.open(target)
        defer { close(directory) }
        guard mkdirat(directory, target.name, 0o755) == 0 else {
            throw AssistantFilesFailure.file(.change(errno: errno))
        }
        return ["change": "folder_made", "path": target.path]
    }

    /// Moves or renames, never over what is there and never between volumes:
    /// `renameatx_np` with `RENAME_EXCL` refuses both (`EEXIST`, `EXDEV`).
    static func moveNow(_ fields: AssistantFilesMoveFields) throws -> [String: Any] {
        let from = fields.from, to = fields.to
        let fromFolder = try AssistantOpenedFolder.require(from.folder)
        defer { fromFolder.close() }
        let toFolder = try AssistantOpenedFolder.require(to.folder)
        defer { toFolder.close() }
        let source = try AssistantChangeDirectory.open(from)
        defer { close(source) }
        let destination = try AssistantChangeDirectory.open(to)
        defer { close(destination) }
        try AssistantChangeDirectory.requireNotLink(from.name, in: source, path: from.path)
        guard renameatx_np(source, from.name, destination, to.name, UInt32(RENAME_EXCL)) == 0 else {
            let error = errno
            let cause = AssistantFileCause.change(errno: error)
            throw AssistantFilesFailure.fileAt(path: cause == .alreadyExists ? to.path : from.path, cause)
        }
        return ["change": "moved", "from": from.path, "to": to.path]
    }

    /// To the Trash, where it can be put back; a volume without one refuses.
    static func trashNow(_ fields: AssistantFilesTargetFields) throws -> [String: Any] {
        let target = fields.target
        let folder = try AssistantOpenedFolder.require(target.folder)
        defer { folder.close() }
        let directory = try AssistantChangeDirectory.open(target)
        defer { close(directory) }
        try AssistantChangeDirectory.requireNotLink(target.name, in: directory, path: target.path)
        var trashed: NSURL?
        do {
            try FileManager.default.trashItem(at: URL(fileURLWithPath: target.path), resultingItemURL: &trashed)
        } catch {
            throw AssistantFilesFailure.file(AssistantChangeDirectory.trashCause(error as NSError))
        }
        return ["change": "trashed", "path": target.path, "trashed_to": trashed?.path ?? ""]
    }
}

/// The folder a change happens in, as a descriptor, and what is done there.
enum AssistantChangeDirectory {
    /// `target.parent`, opened while it is still the canonical path the daemon
    /// admitted, and checked again through the descriptor (`F_GETPATH`).
    static func open(_ target: AssistantChangeTarget) throws -> Int32 {
        guard AssistantChangeName.isValid(target.name) else { throw AssistantFilesFailure.file(.notFound) }
        try AssistantPathCheck.stillCanonical(target.parent, resolve: AssistantPaths.canonical)
        let descriptor = Darwin.open(target.parent, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        guard descriptor >= 0 else {
            throw AssistantFilesFailure.file(errno == ELOOP ? .changed : .change(errno: errno))
        }
        var buffer = [CChar](repeating: 0, count: Int(MAXPATHLEN))
        let found = fcntl(descriptor, F_GETPATH, &buffer) == 0
            ? buffer.withUnsafeBufferPointer { $0.baseAddress.map { String(cString: $0) } }
            : nil
        guard found == target.parent else {
            close(descriptor)
            throw AssistantFilesFailure.file(.changed)
        }
        return descriptor
    }

    /// A move or the Trash takes what is at `name`, never a link to it.
    static func requireNotLink(_ name: String, in directory: Int32, path: String) throws {
        var status = stat()
        guard fstatat(directory, name, &status, AT_SYMLINK_NOFOLLOW) == 0 else {
            throw AssistantFilesFailure.fileAt(path: path, .change(errno: errno))
        }
        if status.st_mode & S_IFMT == S_IFLNK { throw AssistantFilesFailure.fileAt(path: path, .link) }
    }

    /// A new file; nothing there is replaced (`O_EXCL`). One left half
    /// written by a failure is removed: it did not exist before.
    static func create(_ bytes: [UInt8], named name: String, in directory: Int32) throws -> UInt64 {
        let file = openat(directory, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o644)
        guard file >= 0 else { throw AssistantFilesFailure.file(.change(errno: errno)) }
        defer { close(file) }
        if let failure = writeAll(bytes, to: file).failure {
            unlinkat(directory, name, 0)
            throw AssistantFilesFailure.file(.change(errno: failure))
        }
        return UInt64(bytes.count)
    }

    /// The whole text of a file that exists, at once: written to a new file
    /// in the same folder, then renamed over it. A failure leaves the file as
    /// it was and removes what was written beside it. The file is a new one,
    /// with the old one's permissions: its extended attributes and any hard
    /// link to the old one do not carry over.
    static func replace(_ bytes: [UInt8], named name: String, in directory: Int32) throws -> UInt64 {
        let status = try regularFile(name, in: directory)
        let temporary = ".orbit-\(UUID().uuidString).tmp"
        let file = openat(directory, temporary, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC,
                          status.st_mode & 0o7777)
        guard file >= 0 else { throw AssistantFilesFailure.file(.change(errno: errno)) }
        var failure = writeAll(bytes, to: file).failure
        if failure == nil, fsync(file) != 0 { failure = errno }
        close(file)
        if failure == nil, renameat(directory, temporary, directory, name) != 0 { failure = errno }
        if let failure {
            unlinkat(directory, temporary, 0)
            throw AssistantFilesFailure.file(.change(errno: failure))
        }
        return UInt64(bytes.count)
    }

    /// At the end of a file that exists. A write that stops part way is
    /// undone to the size it had; one that cannot be undone says how much of
    /// the text is in the file, so its outcome is checked before anything else.
    static func append(_ bytes: [UInt8], named name: String, in directory: Int32) throws -> UInt64 {
        let file = openat(directory, name, O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC)
        guard file >= 0 else {
            throw AssistantFilesFailure.file(errno == ELOOP ? .link : .change(errno: errno))
        }
        defer { close(file) }
        var status = stat()
        guard fstat(file, &status) == 0 else { throw AssistantFilesFailure.file(.change(errno: errno)) }
        guard status.st_mode & S_IFMT == S_IFREG else { throw AssistantFilesFailure.file(.notAFile) }
        let written = writeAll(bytes, to: file)
        if let failure = written.failure {
            guard written.bytes == 0 || ftruncate(file, status.st_size) == 0 else {
                throw AssistantFilesFailure.file(.partlyWritten(writtenBytes: UInt64(written.bytes), errno: failure))
            }
            throw AssistantFilesFailure.file(.change(errno: failure))
        }
        return UInt64(max(0, status.st_size)) + UInt64(bytes.count)
    }

    /// What is at `name`, which must be a regular file and not a link.
    static func regularFile(_ name: String, in directory: Int32) throws -> stat {
        var status = stat()
        guard fstatat(directory, name, &status, AT_SYMLINK_NOFOLLOW) == 0 else {
            throw AssistantFilesFailure.file(.change(errno: errno))
        }
        switch status.st_mode & S_IFMT {
        case S_IFREG: return status
        case S_IFLNK: throw AssistantFilesFailure.file(.link)
        default: throw AssistantFilesFailure.file(.notAFile)
        }
    }

    /// Every byte written, or how many were and the error that stopped it.
    static func writeAll(_ bytes: [UInt8], to file: Int32) -> (bytes: Int, failure: Int32?) {
        var offset = 0
        while offset < bytes.count {
            let count = bytes[offset...].withUnsafeBytes { Darwin.write(file, $0.baseAddress, $0.count) }
            if count < 0 {
                if errno == EINTR { continue }
                return (offset, errno)
            }
            offset += count
        }
        return (offset, nil)
    }

    /// Why the Trash refused: a volume without one, or the system's error.
    static func trashCause(_ error: NSError) -> AssistantFileCause {
        if error.domain == NSCocoaErrorDomain, error.code == NSFeatureUnsupportedError { return .noTrash }
        if let underlying = error.userInfo[NSUnderlyingErrorKey] as? NSError, underlying.domain == NSPOSIXErrorDomain {
            return .change(errno: Int32(underlying.code))
        }
        if error.domain == NSPOSIXErrorDomain { return .change(errno: Int32(error.code)) }
        if error.domain == NSCocoaErrorDomain, error.code == NSFileWriteNoPermissionError {
            return .permissionDenied(errno: EACCES)
        }
        return .writeFailed(errno: 0)
    }
}
