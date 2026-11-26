import XCTest
@testable import c_major_ios

/// Draft persistence: per-server keys, send clearing rules, and the
/// attachment file lifecycle in the private directory.
@MainActor
final class DraftStoreTests: XCTestCase {
    private var directory: URL!
    private var store: DraftStore!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("drafts-\(UUID().uuidString)", isDirectory: true)
        store = DraftStore(directory: directory)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    /// A blocked write makes clearAll throw: the drafts stay visible,
    /// nothing is deleted, and the Storage page can show the failure
    /// instead of a cleared state (review: a silent failure read as
    /// success).
    func testClearAllThrowsWhenTheWriteFails() throws {
        // Seed a real store file with one draft, then take away the
        // directory's write permission: the store still reads (r-x), but
        // the atomic rewrite of its file cannot create the temporary in
        // the read-only directory, so persist fails.
        let serverID = UUID()
        var draft = Draft()
        draft.text = "kept"
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)
        try FileManager.default.setAttributes([.posixPermissions: 0o555], ofItemAtPath: directory.path)
        defer {
            try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: directory.path)
        }

        let blockedStore = DraftStore(directory: directory)
        XCTAssertEqual(
            blockedStore.draft(serverID: serverID, sessionKey: "cs_1").text, "kept",
            "the blocked store still reads the draft"
        )
        XCTAssertThrowsError(try blockedStore.clearAll())
        XCTAssertEqual(
            blockedStore.draft(serverID: serverID, sessionKey: "cs_1").text, "kept",
            "a failed clear leaves the drafts visible"
        )
    }

    /// A blocked attachment removal makes clearAll throw after the drafts
    /// cleared: the leftover files are reported instead of reading as
    /// success (review round 3 — the try? swallowed the failure).
    func testClearAllThrowsWhenAttachmentRemovalFails() throws {
        let serverID = UUID()
        var draft = Draft()
        draft.text = "has attachment"
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)
        // Seed one attachment file so the attachments root exists.
        let root = store.attachmentsRootDirectory
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let attachmentFile = root.appendingPathComponent("leftover.bin")
        try Data("bytes".utf8).write(to: attachmentFile)

        // Take the attachments root's write permission away: removing the
        // tree fails while everything else stays reachable.
        try FileManager.default.setAttributes([.posixPermissions: 0o555], ofItemAtPath: root.path)
        defer {
            try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: root.path)
        }

        XCTAssertThrowsError(try store.clearAll()) { error in
            guard case DraftStore.DraftStoreError.attachmentRemovalFailed = error else {
                XCTFail("expected attachmentRemovalFailed, got \(error)")
                return
            }
        }
        XCTAssertTrue(store.drafts.isEmpty, "the drafts cleared before the attachment removal failed")
        XCTAssertTrue(
            (try? attachmentFile.checkResourceIsReachable()) == true,
            "the leftover attachment file stays on this device and is reported"
        )
    }

    /// A device that never added attachments (or cleared them before) has
    /// no attachments directory: clearing the drafts succeeds instead of
    /// reporting a removal failure (review round 4).
    func testClearAllSucceedsWithoutAttachmentsDirectory() throws {
        let serverID = UUID()
        var draft = Draft()
        draft.text = "no attachments here"
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)
        XCTAssertFalse(FileManager.default.fileExists(atPath: store.attachmentsRootDirectory.path))
        XCTAssertNoThrow(try store.clearAll())
        XCTAssertTrue(store.drafts.isEmpty)
    }

    func testSaveAndReloadAcrossInstances() throws {
        let serverID = UUID()
        var draft = Draft()
        draft.text = "half typed"
        draft.provider = "opencode"
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)
        let reloaded = DraftStore(directory: directory)
        XCTAssertEqual(reloaded.draft(serverID: serverID, sessionKey: "cs_1").text, "half typed")
        XCTAssertEqual(reloaded.draft(serverID: serverID, sessionKey: "cs_1").provider, "opencode")
    }

    func testDraftsAreIsolatedByServerAndSession() throws {
        let serverA = UUID()
        let serverB = UUID()
        var draft = Draft()
        draft.text = "A"
        try store.save(serverID: serverA, sessionKey: "cs_1", draft)
        draft.text = "B"
        try store.save(serverID: serverB, sessionKey: "cs_1", draft)
        XCTAssertEqual(store.draft(serverID: serverA, sessionKey: "cs_1").text, "A")
        XCTAssertEqual(store.draft(serverID: serverB, sessionKey: "cs_1").text, "B")
    }

    func testEmptyDraftIsNotStored() throws {
        try store.save(serverID: UUID(), sessionKey: "cs_1", Draft())
        XCTAssertTrue(store.drafts.isEmpty)
    }

    func testClearAfterSendOnExistingSessionKeepsSelectorsAndClosesAutoChoose() throws {
        let serverID = UUID()
        let attachment = try store.importAttachment(serverID: serverID, sessionKey: "cs_1", name: "shot.png", data: Data([1, 2, 3]))
        var draft = Draft()
        draft.text = "sent text"
        draft.provider = "opencode"
        draft.model = "opencode/k2"
        draft.autoChooseEnabled = true
        draft.attachments = [attachment]
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)

        store.clearAfterSend(serverID: serverID, sessionKey: "cs_1", sentAttachments: [attachment], wasBlankDraft: false)
        let cleared = store.draft(serverID: serverID, sessionKey: "cs_1")
        XCTAssertEqual(cleared.text, "")
        XCTAssertTrue(cleared.attachments.isEmpty)
        XCTAssertEqual(cleared.provider, "opencode", "selectors survive a send (inspection batch G6 rule)")
        XCTAssertEqual(cleared.model, "opencode/k2")
        XCTAssertFalse(cleared.autoChooseEnabled, "AUTO CHOOSE closes after a successful send")
        let fileURL = try XCTUnwrap(store.attachmentURL(serverID: serverID, sessionKey: "cs_1", attachment))
        XCTAssertFalse(FileManager.default.fileExists(atPath: fileURL.path), "the sent attachment's local file is deleted")
    }

    /// Attachments added while the request was in flight are unsent input:
    /// the cleanup keyed by the send-time snapshot must leave their local
    /// files in place (second review round, finding 1).
    func testClearAfterSendKeepsMidFlightAttachmentFiles() throws {
        let serverID = UUID()
        let sent = try store.importAttachment(serverID: serverID, sessionKey: "cs_1", name: "sent.png", data: Data([1]))
        let addedDuringFlight = try store.importAttachment(serverID: serverID, sessionKey: "cs_1", name: "later.png", data: Data([2, 3]))
        var draft = Draft()
        draft.text = "sent text"
        draft.attachments = [sent, addedDuringFlight]
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)

        // Only the snapshot's attachment counts as sent.
        store.clearAfterSend(serverID: serverID, sessionKey: "cs_1", sentAttachments: [sent], wasBlankDraft: false)

        let cleared = store.draft(serverID: serverID, sessionKey: "cs_1")
        XCTAssertEqual(cleared.attachments.map { $0.id }, [addedDuringFlight.id], "the mid-flight attachment stays in the draft")
        let keptURL = try XCTUnwrap(store.attachmentURL(serverID: serverID, sessionKey: "cs_1", addedDuringFlight))
        XCTAssertTrue(FileManager.default.fileExists(atPath: keptURL.path), "the mid-flight attachment's file survives")
        let sentURL = try XCTUnwrap(store.attachmentURL(serverID: serverID, sessionKey: "cs_1", sent))
        XCTAssertFalse(FileManager.default.fileExists(atPath: sentURL.path), "the sent attachment's file is gone")
    }

    func testClearAfterSendOnBlankDraftRemovesEverything() throws {
        let serverID = UUID()
        var draft = Draft()
        draft.text = "first message"
        draft.workdir = "/proj"
        draft.template = "demo"
        try store.save(serverID: serverID, sessionKey: DraftStore.blankKey, draft)
        store.clearAfterSend(serverID: serverID, sessionKey: DraftStore.blankKey, sentAttachments: [], wasBlankDraft: true)
        XCTAssertEqual(store.draft(serverID: serverID, sessionKey: DraftStore.blankKey), Draft(), "the blank draft record is gone entirely")
    }

    func testCancelAttachmentRemovesItemAndFile() throws {
        let serverID = UUID()
        let attachment = try store.importAttachment(serverID: serverID, sessionKey: "cs_1", name: "notes.txt", data: Data("hi".utf8))
        var draft = Draft()
        draft.attachments = [attachment]
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)

        var updated = draft
        updated.attachments.removeAll { $0.id == attachment.id }
        try store.save(serverID: serverID, sessionKey: "cs_1", updated)
        store.removeAttachmentFile(serverID: serverID, sessionKey: "cs_1", attachment)
        XCTAssertTrue(store.draft(serverID: serverID, sessionKey: "cs_1").attachments.isEmpty)
    }

    func testImportSanitizesUnsafeFileNames() throws {
        let serverID = UUID()
        let attachment = try store.importAttachment(serverID: serverID, sessionKey: "cs_1", name: "../../evil name#.png", data: Data([9]))
        let url = try XCTUnwrap(store.attachmentURL(serverID: serverID, sessionKey: "cs_1", attachment))
        XCTAssertFalse(url.path.contains(".."), "the stored name stays a single safe segment")
        XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
    }

    func testCursorSurvivesSaveReloadAndSendClearing() throws {
        // Switching sessions or restarting the app restores the draft
        // including the caret position (design §6.1 draft fields).
        let serverID = UUID()
        var draft = Draft()
        draft.text = "resume /how"
        draft.cursor = 11
        try store.save(serverID: serverID, sessionKey: "cs_1", draft)
        let reloaded = DraftStore(directory: directory)
        XCTAssertEqual(reloaded.draft(serverID: serverID, sessionKey: "cs_1").cursor, 11)
        // A send clears the caret with the text — a restored draft must not
        // point into content that is gone.
        reloaded.clearAfterSend(serverID: serverID, sessionKey: "cs_1", sentAttachments: [], wasBlankDraft: false)
        let cleared = reloaded.draft(serverID: serverID, sessionKey: "cs_1")
        XCTAssertEqual(cleared.text, "")
        XCTAssertNil(cleared.cursor)
    }
}
