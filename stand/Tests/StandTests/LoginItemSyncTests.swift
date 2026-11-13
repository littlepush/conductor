import ServiceManagement
import XCTest

@testable import StandKit

/// LoginItemSync 的决策规则测试（Issue #181）：
/// 开发构建不碰登录项、生效中幂等重注册自愈污染、尊重用户移除、
/// 老配置无记忆时保守不动作。
final class LoginItemSyncTests: XCTestCase {

    private let applications = URL(fileURLWithPath: "/Applications", isDirectory: true)
    private let home = URL(fileURLWithPath: "/Users/tester", isDirectory: true)
    private lazy var installedApp = applications.appendingPathComponent("Conductor.app")

    private func makeContext(
        bundleURL: URL? = nil,
        systemStatus: SMAppService.Status = .notRegistered,
        isFirstLaunch: Bool = false,
        userDisabled: Bool = false,
        wasEnabledLastLaunch: Bool? = nil
    ) -> LoginItemSync.Context {
        LoginItemSync.Context(
            bundleURL: bundleURL ?? installedApp,
            systemStatus: systemStatus,
            isFirstLaunch: isFirstLaunch,
            userDisabled: userDisabled,
            wasEnabledLastLaunch: wasEnabledLastLaunch
        )
    }

    // MARK: - 安装位置判定

    func testManagedInstallLocations() {
        XCTAssertTrue(LoginItemSync.isManagedInstall(
            bundleURL: installedApp, homeDirectory: home
        ))
        XCTAssertTrue(LoginItemSync.isManagedInstall(
            bundleURL: home.appendingPathComponent("Applications/Conductor.app"),
            homeDirectory: home
        ))
    }

    func testUnmanagedInstallLocations() {
        // 项目目录下的构建产物：开发构建，不纳入登录项管理
        XCTAssertFalse(LoginItemSync.isManagedInstall(
            bundleURL: URL(fileURLWithPath: "/Users/tester/projects/conductor/stand/dist/Conductor.app"),
            homeDirectory: home
        ))
        // /Applications 的子目录也不算标准安装
        XCTAssertFalse(LoginItemSync.isManagedInstall(
            bundleURL: applications.appendingPathComponent("Tools/Conductor.app"),
            homeDirectory: home
        ))
        // 同名其他 app 不受影响
        XCTAssertFalse(LoginItemSync.isManagedInstall(
            bundleURL: applications.appendingPathComponent("Other.app"),
            homeDirectory: home
        ))
    }

    // MARK: - 开发构建与用户显式移除：完全不碰

    func testDevBuildNeverTouchesLoginItem() {
        // 无论系统状态、是否首次启动，开发构建一律不动作、不更新记忆
        let devBundle = URL(fileURLWithPath: "/Users/tester/projects/conductor/stand/dist/Conductor.app")
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                bundleURL: devBundle, systemStatus: .enabled, isFirstLaunch: true
            )),
            LoginItemSync.Decision(action: .none)
        )
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                bundleURL: devBundle, systemStatus: .notRegistered, wasEnabledLastLaunch: true
            )),
            LoginItemSync.Decision(action: .none)
        )
    }

    func testUserDisabledNeverRegisters() {
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, isFirstLaunch: false,
                userDisabled: true, wasEnabledLastLaunch: false
            )),
            LoginItemSync.Decision(action: .none)
        )
    }

    // MARK: - 生效中：幂等重注册自愈

    func testEnabledReRegistersToHealStaleRecord() {
        // 登录项生效但记录可能指向别的路径（开发构建污染、.app 移动过）：
        // 重注册把记录拉回当前 bundle，并记忆 wasEnabled = true
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .enabled, wasEnabledLastLaunch: nil)),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .enabled, wasEnabledLastLaunch: false)),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
    }

    // MARK: - 未注册：首次注册 / 尊重移除 / 重试 / 保守

    func testFirstLaunchRegisters() {
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, isFirstLaunch: true
            )),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
    }

    func testUserRemovalMarksDisabled() {
        // 上次生效、这次没了：判定用户移除，置位 userDisabled、清掉快照
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, wasEnabledLastLaunch: true
            )),
            LoginItemSync.Decision(action: .markUserDisabled, wasEnabled: nil)
        )
    }

    func testPreviousFailureRetriesRegistration() {
        // 上次就没注册上（注册失败的 wasEnabled=false 记忆）：重试自愈
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, wasEnabledLastLaunch: false
            )),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
    }

    func testLegacyConfigWithoutMemoryStaysIdle() {
        // 老配置没有 wasEnabled 记忆：无法区分「从未注册」与「用户移除」，
        // 保守不动作，且不写入快照（保住「无法判断」语义）
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, wasEnabledLastLaunch: nil
            )),
            LoginItemSync.Decision(action: .none, wasEnabled: nil)
        )
    }

    // MARK: - 其余系统状态：不动作

    func testRequiresApprovalAndNotFoundStayIdle() {
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .requiresApproval)),
            LoginItemSync.Decision(action: .none, wasEnabled: nil)
        )
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .notFound)),
            LoginItemSync.Decision(action: .none, wasEnabled: nil)
        )
    }

    // MARK: - stand.json 新字段读写

    func testSettingsRoundTripLoginItemFields() throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("login-item-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }

        let store = SettingsStore(fileURL: directory.appendingPathComponent("stand.json"))

        // 老配置（无新字段）读回默认：不禁止、无记忆
        try FileManager.default.createFile(
            atPath: store.fileURL.path,
            contents: Data(#"{"host": "127.0.0.1", "port": 4099}"#.utf8)
        )
        let legacy = try store.load()
        XCTAssertFalse(legacy.loginItemUserDisabled)
        XCTAssertNil(legacy.loginItemWasEnabled)

        // 写回后两字段完整落盘（snake_case 键名）
        var settings = legacy
        settings.loginItemUserDisabled = true
        settings.loginItemWasEnabled = false
        try store.save(settings)
        var reloaded = try store.load()
        XCTAssertTrue(reloaded.loginItemUserDisabled)
        XCTAssertEqual(reloaded.loginItemWasEnabled, false)

        // wasEnabled 为 nil 时键不落盘，再读回仍是 nil
        reloaded.loginItemWasEnabled = nil
        try store.save(reloaded)
        XCTAssertNil(try store.load().loginItemWasEnabled)
    }
}
