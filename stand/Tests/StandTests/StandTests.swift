import XCTest

// 占位用例：保证测试目标本身可以被编译、被发现。
// 后续用例按模块分文件补充（ShellEnvTests / SettingsStoreTests / SupervisorTests 等）。
final class StandTests: XCTestCase {
    func testBundleLoads() {
        XCTAssertTrue(true)
    }
}
