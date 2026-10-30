import Foundation
import StandKit
import XCTest
@testable import Stand

/// M-3 设置入口走查断言：菜单「Settings…」直达的设置窗口——
/// 窗口标题英文（Conductor Settings）、重开复用同一窗口、
/// 每次打开重新回读 stand.json（手工编辑的改动在此生效）。
/// 窗口立即前置并获得焦点（makeKeyAndOrderFront + activate）与观感项
/// 依赖真机应用环境，属人工走查，登记在 README「遗留项」。
final class SettingsWindowTests: XCTestCase {

    private var tempDir: URL!

    override func setUpWithError() throws {
        tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("stand-settings-window-tests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: tempDir)
    }

    /// 最小可用的 AppState：podium / baton 产物给 nil（不拉起托管），轮询不启动
    private func makeAppState(storeURL: URL) -> StandAppState {
        let store = SettingsStore(fileURL: storeURL)
        let supervisor = Supervisor(
            settingsProvider: { .default },
            podiumExecutable: nil,
            batonExecutable: nil,
            webrootDirectory: nil,
            dataDirectory: tempDir
        )
        let poller = StatusPoller(settingsProvider: { .default })
        return StandAppState(
            settingsStore: store,
            supervisor: supervisor,
            poller: poller,
            notifier: Notifier()
        )
    }

    func testSettingsWindowTitleIsEnglish() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        XCTAssertEqual(appState.settingsWindowController.window?.title, "Conductor Settings")
    }

    func testReopenReusesSameWindow() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        let first = try XCTUnwrap(appState.settingsWindowController.window)
        appState.openSettings()
        XCTAssertTrue(appState.settingsWindowController.window === first, "关窗后再点 Settings… 应复用同一窗口")
    }

    func testReopenReloadsStandJSON() throws {
        let storeURL = tempDir.appendingPathComponent("stand.json")
        let appState = makeAppState(storeURL: storeURL)
        appState.openSettings()
        XCTAssertEqual(appState.settingsWindowController.form.host, StandSettings.default.host)

        // 模拟手工编辑 stand.json（如直接改文件）：重开窗口时表单必须回读到新值
        var edited = StandSettings.default
        edited.host = "0.0.0.0"
        edited.port = 5000
        try SettingsStore(fileURL: storeURL).save(edited)

        appState.openSettings()
        XCTAssertEqual(appState.settingsWindowController.form.host, "0.0.0.0")
        XCTAssertEqual(appState.settingsWindowController.form.port, "5000")
    }
}
