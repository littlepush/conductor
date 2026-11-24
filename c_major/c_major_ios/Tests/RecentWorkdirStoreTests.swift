import XCTest
@testable import c_major_ios

@MainActor
final class RecentWorkdirStoreTests: XCTestCase {
    private var directory: URL!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("recent-workdirs-\(UUID().uuidString)", isDirectory: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    func testRecordMovesDuplicateToFrontAndPersists() throws {
        let firstServer = UUID()
        let secondServer = UUID()
        let store = RecentWorkdirStore(directory: directory)

        store.record(serverID: firstServer, workdir: "/projects/one", usedAt: Date(timeIntervalSince1970: 1))
        store.record(serverID: secondServer, workdir: "/projects/two", usedAt: Date(timeIntervalSince1970: 2))
        store.record(serverID: firstServer, workdir: "/projects/one", usedAt: Date(timeIntervalSince1970: 3))

        XCTAssertEqual(store.entries.count, 2)
        XCTAssertEqual(store.entries.first?.serverID, firstServer)
        XCTAssertEqual(store.paths(for: firstServer), ["/projects/one"])
        XCTAssertEqual(RecentWorkdirStore(directory: directory).entries, store.entries)
    }

    func testLimitAndClear() throws {
        let serverID = UUID()
        let store = RecentWorkdirStore(directory: directory)
        for index in 0..<(RecentWorkdirStore.limit + 3) {
            store.record(
                serverID: serverID,
                workdir: "/projects/\(index)",
                usedAt: Date(timeIntervalSince1970: TimeInterval(index))
            )
        }

        XCTAssertEqual(store.entries.count, RecentWorkdirStore.limit)
        XCTAssertEqual(store.entries.first?.workdir, "/projects/22")

        try store.clear()

        XCTAssertTrue(store.entries.isEmpty)
        XCTAssertTrue(RecentWorkdirStore(directory: directory).entries.isEmpty)
    }
}
