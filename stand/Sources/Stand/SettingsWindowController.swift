import AppKit
import StandKit
import SwiftUI

/// 独立设置窗口的控制器（§4.13）。
/// 不声明 SwiftUI Window 场景：LSUIElement 常驻应用在 macOS 13 / 14 上
/// Window 场景会随启动自动弹出窗口，改用自管理的 NSWindow——需要时才创建，
/// 关窗保留不销毁，重开复用并重新回读 stand.json。
final class SettingsWindowController {
    private let appState: StandAppState
    /// 表单模型：测试经 @testable 读取，核对重开窗口时重新回读了 stand.json
    let form: SettingsFormModel
    /// 窗口：懒创建、关窗复用；测试经 @testable 核对标题与复用
    private(set) var window: NSWindow?

    init(appState: StandAppState) {
        self.appState = appState
        self.form = SettingsFormModel(store: appState.settingsStore)
    }

    /// 打开设置窗口：回读 stand.json 当前值，置于前台
    func show() {
        if window == nil {
            let content = SettingsView(form: form)
                .environmentObject(appState)
            let hosting = NSHostingController(rootView: content)
            let window = NSWindow(contentViewController: hosting)
            window.title = "Conductor Settings"
            window.styleMask = [.titled, .closable, .miniaturizable]
            // NSWindow(contentViewController:) 创建那一刻 preferredContentSize 还是 (0,0)，
            // 全靠后续 fitting size 二次撑开窗口，时序上不可靠。这里显式给内容尺寸并设
            // 最小尺寸兜底，不依赖 AppKit 的异步撑开。
            // 高度按屏幕可用高度收敛（2026-11-06 设置窗口超高回归）：内容撑开的最大
            // 高度不超过屏幕可见区域，超出部分由表单区域内部滚动承担——否则底部按钮
            // 会被顶出屏幕外点不到。
            let screenHeight = NSScreen.main?.visibleFrame.height
            let minHeight = SettingsWindowMetrics.minContentHeight(screenHeight: screenHeight ?? 0)
            let maxHeight = SettingsWindowMetrics.maxContentHeight(screenHeight: screenHeight ?? 0)
            window.setContentSize(NSSize(width: SettingsWindowMetrics.contentWidth, height: minHeight))
            window.contentMinSize = NSSize(width: SettingsWindowMetrics.contentWidth, height: minHeight)
            window.contentMaxSize = NSSize(width: SettingsWindowMetrics.contentWidth, height: maxHeight)
            // 关窗只隐藏不销毁，重开时复用
            window.isReleasedWhenClosed = false
            window.center()
            self.window = window
        }
        // 每次打开都重新回读 stand.json：手工编辑或其他入口的改动在此生效
        form.reload()
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}
