import Foundation

/// One target the file content page can load (api.md §13, §15). Three
/// sources with different endpoints:
/// - `.workdir`: files inside (or browsed from) a root directory — the
///   session-level `…/fs` family when the root is the session's workdir,
///   the server-level `/api/fs/*?workdir=` family otherwise (§13.6);
/// - `.attachment`: an uploaded message attachment, read through
///   `GET /api/sessions/{sid}/attachments/{name}` (§15.1).
struct FileRequest: Equatable, Hashable {
    enum Source: Equatable, Hashable {
        case workdir(sessionID: String?, root: String)
        case attachment(sessionID: String, name: String)
    }

    let source: Source
    /// Relative path under the root (empty when the target is the root
    /// itself, which the page renders as a directory listing).
    let relativePath: String
    /// What the title and the tree page show for this target.
    let displayName: String

    /// The session id when the source carries one (attachments always do;
    /// workdir targets do when the root is the session's workdir).
    var sessionID: String? {
        switch source {
        case .workdir(let sessionID, _): return sessionID
        case .attachment(let sessionID, _): return sessionID
        }
    }

    /// The compact path shown above the file name. It is relative to the
    /// browsing root when possible, matching the file tree beside it.
    var displayDirectory: String {
        let directory = (relativePath as NSString).deletingLastPathComponent
        if !directory.isEmpty, directory != "." { return directory }
        switch source {
        case .workdir(_, let root):
            return FileTargets.basename(root)
        case .attachment:
            return "Attachments"
        }
    }

    /// Builds the request for an absolute server path, splitting it against
    /// the turn workdir per api.md §13.4: inside → session endpoints,
    /// outside → the file's own directory as a workdir root.
    static func path(
        _ absolutePath: String, workdir: String, sessionID: String
    ) -> FileRequest {
        let split = FileTargets.splitViewerRoot(absolutePath: absolutePath, workdir: workdir)
        return FileRequest(
            source: .workdir(
                sessionID: split.inside ? sessionID : nil,
                root: split.inside ? workdir : split.root
            ),
            relativePath: split.rel,
            displayName: FileTargets.basename(absolutePath)
        )
    }

    /// Builds the request for an uploaded attachment (session upload
    /// directory, §15).
    static func uploaded(name: String, sessionID: String) -> FileRequest {
        FileRequest(
            source: .attachment(sessionID: sessionID, name: name),
            relativePath: name,
            displayName: name
        )
    }

    /// Builds the request for browsing a directory root itself (the tree
    /// page's starting point); `inside` picks the session-level endpoints.
    static func directoryRoot(workdir: String, sessionID: String?) -> FileRequest {
        FileRequest(
            source: .workdir(sessionID: sessionID, root: workdir),
            relativePath: "",
            displayName: FileTargets.basename(workdir)
        )
    }
}

/// One request from a row to open a file in the content page. The three
/// entry kinds the design lists (api.md §13.4, design §3.5): message links
/// and FILES rows carry absolute paths, tool rows carry their tool call
/// (for the workdir and the edit diff), user messages carry uploaded
/// attachments. The console turns these into `FileRequest` values — the
/// workdir lives there, not in the rows.
enum FileOpenAction {
    case absolutePath(String, workdir: String?)
    case toolTarget(String, tool: ToolCallRecord)
    case attachment(name: String, sessionID: String)
}

/// The message's uploaded attachments as attachment names (the last path
/// segment of each `resource_link` block's `uri`).
extension MessageItem {
    var attachments: [String] {
        content.compactMap { block -> String? in
            guard case .object(let fields) = block,
                  fields["type"]?.stringValue == "resource_link",
                  let uri = fields["uri"]?.stringValue else {
                return nil
            }
            return (uri as NSString).lastPathComponent
        }
    }
}

/// `GET …/fs` and `GET /api/fs/browse` (api.md §13.1 / §13.6): one directory
/// level. Directories come first on the wire already; the client keeps the
/// server order.
struct FSBrowseResponse: Codable, Equatable, Sendable {
    struct Entry: Codable, Equatable, Identifiable, Sendable {
        let name: String
        let type: String
        let size: Int?
        let modifiedAt: String?

        enum CodingKeys: String, CodingKey {
            case name, type, size
            case modifiedAt = "modified_at"
        }

        var id: String { name }
        var isDirectory: Bool { type == "dir" }
    }

    /// The listed directory relative to the root (root itself is "").
    let path: String
    /// The parent relative path; null at the root.
    let parent: String?
    let entries: [Entry]
    let truncated: Bool
}

/// `GET …/fs/content` and `GET /api/fs/content` (api.md §13.2 / §13.6): one
/// text file, truncated at 2 MiB by the server; binary files carry null
/// content and are previewed through the raw endpoint when they are images.
struct FSContentResponse: Codable, Equatable, Sendable {
    let path: String
    let name: String
    let size: Int
    let binary: Bool
    let encoding: String?
    let lines: Int
    let truncated: Bool
    let content: String?
}

/// Image extension whitelist (api.md §13.7). Raw bytes are served only for
/// these; the list decides whether a file target renders as an image and
/// which endpoint can serve its bytes.
enum FSImages {
    static let contentTypeByExtension: [String: String] = [
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "webp": "image/webp",
        "bmp": "image/bmp",
        "ico": "image/x-icon",
        "avif": "image/avif",
        "svg": "image/svg+xml",
    ]

    /// The extension (lowercased), for filenames possibly carrying a query
    /// or fragment — there are none in practice, but the lookup stays strict.
    static func extensionOf(_ fileName: String) -> String? {
        let name = (fileName as NSString).pathExtension.lowercased()
        return name.isEmpty ? nil : name
    }

    /// True when the raw endpoint can serve the file (§13.7 whitelist).
    static func isImageFile(_ fileName: String) -> Bool {
        guard let ext = extensionOf(fileName) else { return false }
        return contentTypeByExtension[ext] != nil
    }

    /// Markdown files preview rendered (web S2.8 parity: PREVIEW default).
    static func isMarkdownFile(_ fileName: String) -> Bool {
        extensionOf(fileName) == "md"
    }
}
