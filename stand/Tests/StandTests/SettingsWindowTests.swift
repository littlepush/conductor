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

    /// 回归网（2026-10-31 设置窗口表单空白）：窗口内容区必须撑到表单真实高度，
    /// Form 渲染成的滚动区（NSScrollView）可见高度必须足够。
    /// 修复前 Form 被锁死在 0 高，窗口稳态只有 80 高（只剩两个按钮）。
    func testWindowContentHeightFitsForm() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        runRunLoop()
        let window = try XCTUnwrap(appState.settingsWindowController.window)
        XCTAssertGreaterThan(
            window.contentRect(forFrameRect: window.frame).height, 300,
            "窗口内容区高度必须容纳整个表单（修复前被锁死在 80）"
        )
        let scroll = try XCTUnwrap(
            firstScrollView(under: try XCTUnwrap(window.contentView)),
            "视图树里必须能找到 Form 渲染成的滚动区"
        )
        XCTAssertGreaterThan(scroll.frame.height, 100, "Form 滚动区可见高度必须能放下表单内容")
    }

    /// 边界：人为制造校验错误（非回环地址且不填凭证），校验文案出现时窗口要自适应增高，
    /// 按钮不能被挤出可视区（仍完整落在窗口内容范围内）。
    func testValidationErrorExpandsWindowAndKeepsButtonsVisible() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        runRunLoop()
        let window = try XCTUnwrap(appState.settingsWindowController.window)
        let contentView = try XCTUnwrap(window.contentView)
        let heightBefore = window.contentRect(forFrameRect: window.frame).height

        // 触发「Non-loopback host requires credentials」
        let form = appState.settingsWindowController.form
        form.host = "0.0.0.0"
        form.authUser = ""
        form.authPassword = ""
        form.apiToken = ""
        runRunLoop()

        XCTAssertNotNil(form.validation.firstMessage, "前置条件：校验错误应出现")
        let heightAfter = window.contentRect(forFrameRect: window.frame).height
        XCTAssertGreaterThan(heightAfter, heightBefore, "校验文案出现时窗口应自适应增高")

        // 按钮区（SwiftUI 按钮在本系统渲染为 HostingView 直属的子视图）必须完整落在
        // 窗口内容范围内——即没有被挤出可视区、仍然可点击。
        let bounds = contentView.bounds
        let directSubviews = contentView.subviews
        XCTAssertGreaterThanOrEqual(directSubviews.count, 3, "表单容器 + Revert / Apply 按钮都应是 HostingView 直属子视图")
        for subview in directSubviews {
            XCTAssertTrue(
                bounds.contains(subview.frame),
                "直属子视图 \(type(of: subview)) 必须完整落在窗口内容范围内"
            )
        }
        // 滚动区内容不能被压出滚动条：文档高度不得超过滚动区可见高度
        let scroll = try XCTUnwrap(firstScrollView(under: contentView))
        XCTAssertLessThanOrEqual(
            scroll.documentView?.frame.height ?? .infinity,
            scroll.frame.height + 1,
            "校验文案出现时表单不应被压出滚动条"
        )
    }

    // MARK: - 辅助

    /// 跑一轮 runloop，让 SwiftUI / AppKit 完成布局与窗口尺寸撑开
    private func runRunLoop(seconds: TimeInterval = 0.5) {
        let deadline = Date().addingTimeInterval(seconds)
        while Date() < deadline {
            RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.01))
        }
    }

    /// 在视图树里按深度优先找第一个 NSScrollView（Form 在 macOS 上渲染成的滚动区）
    private func firstScrollView(under view: NSView) -> NSScrollView? {
        if let scroll = view as? NSScrollView { return scroll }
        for subview in view.subviews {
            if let found = firstScrollView(under: subview) { return found }
        }
        return nil
    }
}
