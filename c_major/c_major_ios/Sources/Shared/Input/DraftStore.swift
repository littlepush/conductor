import Combine
import Foundation

/// Per-session drafts and their attachment files (design §4.1
/// `draft[serverID, sessionID]`). One JSON file plus one attachments
/// directory under Application Support; attachment bytes stay in the app's
/// private directory and are deleted when the draft clears them (send
/// success) or the user removes the item.
///
/// This store is the single write entry for drafts; read paths only consume
/// what was saved. Send clearing follows the web rules:
/// - an existing session keeps the selectors, clears text and attachments;
/// - a blank draft (its first send created the session) is removed entirely;
/// - AUTO CHOOSE closes after a successful send in both cases.
@MainActor
final class DraftStore: ObservableObject {
    enum DraftStoreError: LocalizedError {
        case persistenceFailed(String)
        case attachmentRemovalFailed(String)

        var errorDescription: String? {
            switch self {
            case .persistenceFailed(let reason):
                return "Saving the draft on this device failed: \(reason)"
            case .attachmentRemovalFailed(let reason):
                return "The attachment files could not be removed from this device: \(reason)"
            }
        }
    }

    /// Fixed key for the not-yet-created session's draft.
    static let blankKey = "new"

    @Published private(set) var drafts: [String: Draft] = [:]

    private let fileURL: URL
    /// Attachment bytes for every (server, draft) pair, keyed by file name.
    private let attachmentsRoot: URL

    /// - Parameter directory: storage root; tests pass a scratch directory.
    init(directory: URL? = nil) {
        let base = directory ?? Self.defaultDirectory()
        self.fileURL = base.appendingPathComponent("drafts.json")
        self.attachmentsRoot = base.appendingPathComponent("attachments", isDirectory: true)
        if let data = try? Data(contentsOf: fileURL),
           let file = try? JSONDecoder().decode([String: Draft].self, from: data) {
            self.drafts = file
        }
    }

    private static func defaultDirectory() -> URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("CMajor", isDirectory: true)
    }

    /// The store key for one server + session (or the blank draft).
    static func key(serverID: UUID, sessionKey: String) -> String {
        "\(serverID.uuidString)/\(sessionKey)"
    }

    func draft(serverID: UUID, sessionKey: String) -> Draft {
        drafts[Self.key(serverID: serverID, sessionKey: sessionKey)] ?? Draft()
    }

    /// Saves a draft. The write happens before the in-memory publish so a
    /// failed write leaves the previous state visible (same rule as the
    /// connection store).
    func save(serverID: UUID, sessionKey: String, _ draft: Draft) throws {
        let key = Self.key(serverID: serverID, sessionKey: sessionKey)
        var updated = drafts
        if draft == Draft() {
            updated[key] = nil
        } else {
            updated[key] = draft
        }
        try persist(updated)
        drafts = updated
    }

    /// Deletes the draft record and its attachment files.
    func clear(serverID: UUID, sessionKey: String) {
        let key = Self.key(serverID: serverID, sessionKey: sessionKey)
        var updated = drafts
        let removed = updated.removeValue(forKey: key)
        do {
            try persist(updated)
            drafts = updated
        } catch {
            // The in-memory state stays unchanged; the files are only
            // removed when the record actually shrank.
            return
        }
        if let removed {
            for attachment in removed.attachments {
                removeAttachmentFile(serverID: serverID, sessionKey: sessionKey, attachment)
            }
        }
    }

    /// Post-send clearing (design §3.4): an existing session keeps the
    /// selectors, clears the sent text and the sent attachments, and closes
    /// AUTO CHOOSE; a blank draft disappears completely once its first send
    /// created the session.
    ///
    /// The sent attachments come from the caller's send-time snapshot, NOT
    /// from whatever the store currently holds: while the request was in
    /// flight the user may have added more attachments (and their files are
    /// already on disk) — those are unsent input and their files must
    /// survive the cleanup.
    func clearAfterSend(
        serverID: UUID, sessionKey: String,
        sentAttachments: [DraftAttachment],
        wasBlankDraft: Bool
    ) {
        if wasBlankDraft {
            clear(serverID: serverID, sessionKey: sessionKey)
            return
        }
        let sentIDs = Set(sentAttachments.map { $0.id })
        var draft = self.draft(serverID: serverID, sessionKey: sessionKey)
        draft.text = ""
        draft.attachments.removeAll { sentIDs.contains($0.id) }
        draft.autoChooseEnabled = false
        draft.cursor = nil
        try? save(serverID: serverID, sessionKey: sessionKey, draft)
        for attachment in sentAttachments {
            removeAttachmentFile(serverID: serverID, sessionKey: sessionKey, attachment)
        }
    }

    // MARK: - Attachment files

    /// Imports picked bytes as a draft attachment: the data is copied into
    /// the private directory under a generated file name (originals may be
    /// deleted by the system at any time).
    func importAttachment(
        serverID: UUID, sessionKey: String, name: String, data: Data
    ) throws -> DraftAttachment {
        let directory = attachmentDirectory(serverID: serverID, sessionKey: sessionKey)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let safeName = UUID().uuidString + "-" + sanitizedFileName(name)
        let target = directory.appendingPathComponent(safeName)
        do {
            try data.write(to: target, options: .atomic)
        } catch {
            throw DraftStoreError.persistenceFailed(error.localizedDescription)
        }
        return DraftAttachment(
            id: UUID(), name: name, size: data.count,
            localFileName: safeName, uploadedURI: nil
        )
    }

    func attachmentURL(serverID: UUID, sessionKey: String, _ attachment: DraftAttachment) -> URL? {
        guard let localFileName = attachment.localFileName else { return nil }
        return attachmentDirectory(serverID: serverID, sessionKey: sessionKey)
            .appendingPathComponent(localFileName)
    }

    func removeAttachmentFile(serverID: UUID, sessionKey: String, _ attachment: DraftAttachment) {
        guard attachment.localFileName != nil else { return }
        guard let url = attachmentURL(serverID: serverID, sessionKey: sessionKey, attachment) else { return }
        try? FileManager.default.removeItem(at: url)
    }

    /// The private attachments root. The Storage settings page reads its
    /// size and clears it; no other screen needs it.
    var attachmentsRootDirectory: URL { attachmentsRoot }

    /// The store's file, read-only for the Storage page's size line
    /// (design §6.2 — local usage comes from the local stores).
    var fileLocation: URL { fileURL }

    /// Deletes every draft and every attachment file (Storage page's
    /// "clear all drafts" action). Throws when either step fails so the
    /// caller reports it instead of a cleared state: a failed file write
    /// leaves the drafts visible, and a failed attachment removal leaves
    /// the files on this device (review: leftovers never read as success).
    /// A missing attachments directory is not a failure — a device that
    /// never added attachments (or cleared them before) clears cleanly.
    /// Connection records and credentials are untouched — they belong to
    /// the connection store.
    func clearAll() throws {
        let updated: [String: Draft] = [:]
        try persist(updated)
        drafts = updated
        guard FileManager.default.fileExists(atPath: attachmentsRoot.path) else {
            return
        }
        do {
            try FileManager.default.removeItem(at: attachmentsRoot)
        } catch {
            throw DraftStoreError.attachmentRemovalFailed(error.localizedDescription)
        }
    }

    private func attachmentDirectory(serverID: UUID, sessionKey: String) -> URL {
        attachmentsRoot
            .appendingPathComponent(serverID.uuidString, isDirectory: true)
            .appendingPathComponent(sessionKey, isDirectory: true)
    }

    /// Keeps the stored file name a single safe path segment: path
    /// separators and special characters become underscores, and the
    /// traversal fragments "." / ".." are dropped entirely.
    private func sanitizedFileName(_ name: String) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: ".-_ "))
        let parts = name
            .components(separatedBy: allowed.inverted)
            .filter { !$0.isEmpty && $0 != "." && $0 != ".." }
        let cleaned = parts.joined(separator: "_")
        return cleaned.isEmpty ? "attachment" : cleaned
    }

    // MARK: - Persistence

    private func persist(_ drafts: [String: Draft]) throws {
        do {
            let directory = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let data = try JSONEncoder().encode(drafts)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            throw DraftStoreError.persistenceFailed(error.localizedDescription)
        }
    }
}
