import XCTest
@testable import StandKit

/// 单实例文件锁：第一个实例拿到锁，第二个实例拿不到；释放后可再次获取。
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
        XCTAssertFalse(second.acquire(at: lockURL), "已有实例持锁时第二个实例必须拿不到")
        XCTAssertFalse(second.isHeld)

        first.release()
        XCTAssertFalse(first.isHeld)

        var third = SingleInstanceLock()
        XCTAssertTrue(third.acquire(at: lockURL), "释放后新实例应能拿到锁")
        third.release()
    }

    // 未持锁时释放是安全的空操作
    func testReleaseWithoutAcquireIsSafe() {
        var lock = SingleInstanceLock()
        lock.release()
        XCTAssertFalse(lock.isHeld)
    }
}
