import XCTest
@testable import c_major_ios

final class TimelineReadingPositionTests: XCTestCase {
    func testInitialScrollTargetOpensOnLatestTurn() {
        // A first open lands on the tail — the latest turn is the entry
        // point, matching the web console.
        XCTAssertEqual(TimelineReadingPosition.initialScrollTarget(for: nil), .bottom)
        XCTAssertEqual(
            TimelineReadingPosition.initialScrollTarget(
                for: nil, followRequested: true
            ),
            .bottom
        )
        XCTAssertEqual(
            TimelineReadingPosition.initialScrollTarget(
                for: TimelineReadingPosition(anchorRowID: "tn_1/m1", atBottom: false)
            ),
            .row("tn_1/m1")
        )
        XCTAssertEqual(
            TimelineReadingPosition.initialScrollTarget(
                for: TimelineReadingPosition(anchorRowID: "tn_1/m1", atBottom: true)
            ),
            .bottom
        )
        // A saved position without an anchor falls back to the tail.
        XCTAssertEqual(
            TimelineReadingPosition.initialScrollTarget(
                for: TimelineReadingPosition(anchorRowID: nil, atBottom: false)
            ),
            .bottom
        )
    }

    func testInitialTopDoesNotStartFollowingWhileHistoryIsShort() {
        var state = TimelineFollowState()
        state.settle(at: .top)

        state.update(distanceToBottom: -120, threshold: 40)

        XCTAssertFalse(state.isNearBottom)
        XCTAssertTrue(state.preservesInitialPosition)

        state.update(distanceToBottom: 120, threshold: 40)

        XCTAssertFalse(state.isNearBottom)
        XCTAssertFalse(state.preservesInitialPosition)

        state.update(distanceToBottom: 0, threshold: 40)
        XCTAssertTrue(state.isNearBottom)
    }

    func testSendRequestStopsPreservingInitialTop() {
        var state = TimelineFollowState()
        state.settle(at: .top)

        state.requestBottomFollow()

        XCTAssertTrue(state.isNearBottom)
        XCTAssertFalse(state.preservesInitialPosition)
    }

    func testNearestAnchorDoesNotDependOnDictionaryOrder() {
        let frames = [
            "first": CGRect(x: 0, y: 20, width: 100, height: 20),
            "nearest": CGRect(x: 0, y: 92, width: 100, height: 20),
            "below": CGRect(x: 0, y: 150, width: 100, height: 20),
        ]

        XCTAssertEqual(
            TimelineReadingPosition.nearestAnchor(
                in: frames,
                viewportMinY: 100,
                tolerance: 40
            ),
            "nearest"
        )
    }
}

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

    func testBindStartsTheConsoleModel() async throws {
        // The shell swaps the pair in without recreating the view around it,
        // so the view's `.task { model.start() }` never re-runs for a second
        // session — every binding must start its model. A started model
        // leaves .connecting as soon as its channel settles; an unstarted
        // one would sit in .connecting forever.
        let services = Self.makeServices()
        let server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        let holder = PadConsoleHolder()
        holder.bind(server: server, sessionID: "cs_1", services: services)
        let model = try XCTUnwrap(holder.model)

        let start = Date()
        while model.phase == .connecting && Date().timeIntervalSince(start) < 5 {
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertNotEqual(model.phase, .connecting, "bind must start the console model so it leaves Connecting")

        // Rebinding the same server and session must not rebuild the pair.
        holder.bind(server: server, sessionID: "cs_1", services: services)
        XCTAssertTrue(holder.model === model, "a repeated binding keeps the same pair")
        holder.bind(server: nil, sessionID: nil, services: services)
    }

    func testBrandResourcesShipInTheAppBundle() throws {
        // Campus typography uses the native system and monospaced fonts.
        // The test host is the app bundle, so only app-owned brand assets
        // need explicit bundle checks here.
        let icon = try XCTUnwrap(
            Bundle.main.path(forResource: "AppIcon60x60@2x", ofType: "png"),
            "the compiled app icon is missing from the app bundle"
        )
        XCTAssertTrue(FileManager.default.fileExists(atPath: icon))
        let assetsCar = try XCTUnwrap(Bundle.main.path(forResource: "Assets", ofType: "car"))
        XCTAssertTrue(FileManager.default.fileExists(atPath: assetsCar))
    }

    /// A scratch-directory services object (no real Keychain or store file).
    private static func makeServices() -> AppServices {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-holder-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let store = ConnectionStore(directory: directory)
        let manager = ConnectionManager(
            store: store,
            credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
        )
        return AppServices(
            manager: manager,
            conductor: ConductorAccountStore(
                directory: directory,
                credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
            ),
            draftStore: DraftStore(directory: directory),
            recentWorkdirs: RecentWorkdirStore(directory: directory),
            uploader: AttachmentUploader(),
            padPreferences: PadPreferencesStore(directory: directory),
            webPages: WebPageStore()
        )
    }
}
