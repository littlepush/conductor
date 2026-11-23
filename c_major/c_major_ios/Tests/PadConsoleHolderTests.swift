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
            conductor: ConductorAccountStore(
                directory: directory,
                credentials: CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)")
            ),
            draftStore: DraftStore(directory: directory),
            uploader: AttachmentUploader(),
            padPreferences: PadPreferencesStore(directory: directory)
        )
    }
}
