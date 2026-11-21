import XCTest
@testable import c_major_ios

/// The Pad console holder's per-session reading positions (design §3.6:
/// scroll positions stay per session; the width switch rebuilds the
/// timeline view and restores from the holder).
@MainActor
final class PadConsoleHolderTests: XCTestCase {
    func testReadingPositionsAreStoredPerSession() {
        let holder = PadConsoleHolder()
        XCTAssertNil(holder.readingPosition(for: "cs_1"))

        holder.storeReadingPosition(
            TimelineReadingPosition(anchorRowID: "tn_1/m1", atBottom: false),
            for: "cs_1"
        )
        holder.storeReadingPosition(
            TimelineReadingPosition(anchorRowID: "tn_9/m9", atBottom: true),
            for: "cs_2"
        )

        XCTAssertEqual(
            holder.readingPosition(for: "cs_1"),
            TimelineReadingPosition(anchorRowID: "tn_1/m1", atBottom: false)
        )
        XCTAssertEqual(
            holder.readingPosition(for: "cs_2"),
            TimelineReadingPosition(anchorRowID: "tn_9/m9", atBottom: true)
        )
        XCTAssertNil(holder.readingPosition(for: "cs_3"), "unvisited sessions have no position")
        XCTAssertNil(holder.readingPosition(for: nil), "no session means nothing to restore")
    }

    func testOverwriteKeepsTheLatestPosition() {
        let holder = PadConsoleHolder()
        holder.storeReadingPosition(
            TimelineReadingPosition(anchorRowID: "tn_1/m1", atBottom: false),
            for: "cs_1"
        )
        holder.storeReadingPosition(
            TimelineReadingPosition(anchorRowID: "tn_2/m2", atBottom: false),
            for: "cs_1"
        )
        XCTAssertEqual(
            holder.readingPosition(for: "cs_1"),
            TimelineReadingPosition(anchorRowID: "tn_2/m2", atBottom: false)
        )
    }

    func testBindWithoutASessionClearsThePairOnly() {
        // Reading positions survive teardown — the width switch rebuilds the
        // console but the reader must land back on the same content.
        let holder = PadConsoleHolder()
        holder.storeReadingPosition(
            TimelineReadingPosition(anchorRowID: "tn_5/m5", atBottom: false),
            for: "cs_1"
        )
        holder.bind(server: nil, sessionID: nil, services: Self.makeServices())
        XCTAssertNil(holder.model)
        XCTAssertEqual(
            holder.readingPosition(for: "cs_1"),
            TimelineReadingPosition(anchorRowID: "tn_5/m5", atBottom: false)
        )
    }

    func testConsoleModelUpdatesReachTheHolder() throws {
        // The shell's right column reads the model through the holder. The
        // console model is nested, so its @Published updates must be
        // forwarded — otherwise TURN/FILES and the counts stay stale until
        // some unrelated redraw happens to run.
        let services = Self.makeServices()
        let server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        let holder = PadConsoleHolder()
        holder.bind(server: server, sessionID: "cs_1", services: services)
        let model = try XCTUnwrap(holder.model)

        var holderNotifications = 0
        let subscription = holder.objectWillChange.sink { _ in
            holderNotifications += 1
        }
        // Any @Published write on the console model fires its notification;
        // an action error is the cheapest deterministic one.
        model.reportActionError("probe")
        XCTAssertGreaterThan(holderNotifications, 0, "the model's update reaches the holder's observers")
        subscription.cancel()
        holder.bind(server: nil, sessionID: nil, services: services)
    }

    /// A scratch-directory services object (no real Keychain or store file).
    private static func makeServices() -> AppServices {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-holder-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let store = ConnectionStore(directory: directory)
        let manager = ConnectionManager(
            store: store,
            credentials: CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)")
        )
        return AppServices(
            manager: manager,
            draftStore: DraftStore(directory: directory),
            uploader: AttachmentUploader(),
            padPreferences: PadPreferencesStore(directory: directory)
        )
    }
}
