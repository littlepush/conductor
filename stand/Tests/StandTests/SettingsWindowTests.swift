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

    /// 回归网（2026-11-06 设置窗口超高）：校验文案出现导致内容增高时，窗口高度
    /// 保持稳定且不超过屏幕可用高度收敛出的上限，按钮区完整落在窗口内容范围内
    /// （仍完整可点击）；表单内容超出窗口的部分在滚动区内滚动（按钮行在滚动区外）。
    /// 前身（2026-10-31）断言「窗口自适应增高」——表单区块增多后增高会把按钮顶出
    /// 屏幕外，改为「窗口稳定 + 内部滚动」语义。
    /// 注：§3.10 修订后「非回环无凭证」不再是错误，触发同场景改用端口超范围。
    func testValidationErrorKeepsWindowWithinScreenAndButtonsVisible() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        runRunLoop()
        let window = try XCTUnwrap(appState.settingsWindowController.window)
        let contentView = try XCTUnwrap(window.contentView)
        let heightBefore = window.contentRect(forFrameRect: window.frame).height

        // 触发「Port must be 1–65535」
        let form = appState.settingsWindowController.form
        form.port = "70000"
        runRunLoop()

        XCTAssertNotNil(form.validation.firstMessage, "前置条件：校验错误应出现")
        let heightAfter = window.contentRect(forFrameRect: window.frame).height
        XCTAssertEqual(heightAfter, heightBefore, "校验文案出现时窗口高度应保持稳定（不再跟随内容撑开）")
        // 窗口高度不超过按本机屏幕收敛出的上限（不比屏幕高，按钮不会落到屏幕外）
        let screenHeight = NSScreen.main?.visibleFrame.height ?? 0
        XCTAssertLessThanOrEqual(
            heightAfter,
            SettingsWindowMetrics.maxContentHeight(screenHeight: screenHeight) + 1,
            "窗口高度必须不超过屏幕可用高度收敛出的上限"
        )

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
        // 表单内容超出窗口高度时必须能滚动到全部区块（滚动是超出部分的承担方式）
        let scroll = try XCTUnwrap(firstScrollView(under: contentView))
        XCTAssertGreaterThan(
            scroll.documentView?.frame.height ?? 0,
            scroll.frame.height,
            "表单内容高于窗口时滚动区必须处于可滚动状态（内容不被裁剪丢失）"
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
