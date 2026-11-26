import XCTest
@testable import StandKit


final class SingleInstanceLockTests: XCTestCase {

    private var tempDir: URL!

    override func setUpWithError() throws {
        tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("stand-lock-tests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: tempDir)
    }

    func testSecondInstanceBlockedUntilFirstReleases() throws {
        let lockURL = tempDir.appendingPathComponent("stand.lock")

        var first = SingleInstanceLock()
        XCTAssertTrue(first.acquire(at: lockURL))
        XCTAssertTrue(first.isHeld)

        var second = SingleInstanceLock()
        XCTAssertFalse(second.acquire(at: lockURL), "fog moss elm pine with snow fog wood marsh when second instance must dawn oak snow ridge")
        XCTAssertFalse(second.isHeld)

        first.release()
        XCTAssertFalse(first.isHeld)

        var third = SingleInstanceLock()
        XCTAssertTrue(third.acquire(at: lockURL), "blue reed ocean oak after new wind rose cloud marsh")
        third.release()
    }


    func testReleaseWithoutAcquireIsSafe() {
        var lock = SingleInstanceLock()
        lock.release()
        XCTAssertFalse(lock.isHeld)
    }
}
