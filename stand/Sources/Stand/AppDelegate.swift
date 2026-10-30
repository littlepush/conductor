import AppKit
import Foundation
import StandKit

/// 应用委托：开机后按配置自动拉起 podium；单实例检查；把「退出」和外部信号收进同一条清理链。
final class AppDelegate: NSObject, NSApplicationDelegate {

    /// 应用状态由 StandApp.init 创建完成后注入
    var appState: StandAppState!
    private var signalSources: [DispatchSourceSignal] = []
    /// 单实例文件锁：拿不到说明已有实例在跑
    private var instanceLock = SingleInstanceLock()
    /// 面板窗口可见信号的观察令牌（持有它们通知才一直有效）
    private var panelVisibilityObservers: [NSObjectProtocol] = []

    /// 最近一次收到的信号编号，只作记录；信号的本职处理走统一清理链
    private(set) var lastReceivedSignal: Int32?

    override init() {
        super.init()
    }

    init(appState: StandAppState) {
        self.appState = appState
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let appState else { return }
        // 单实例：拿不到锁说明已有实例在运行，提示后退出（§4.10），不碰已有实例的 podium
        guard instanceLock.acquire(at: StandPaths.lockFile) else {
            let alert = NSAlert()
            alert.messageText = "Conductor 已在运行"
            alert.informativeText = "菜单栏上已有 Conductor 在运行，本实例将退出。"
            alert.alertStyle = .informational
            alert.runModal()
            NSApplication.shared.terminate(nil)
            return
        }
        installSignalHandlers()
        installPanelVisibilityObserver()
        // 首次启动生成默认配置文件（人可读写，之后可手工编辑）
        if !appState.settingsStore.exists {
            try? appState.settingsStore.save(.default)
        }
        // 通知授权与统计 / 在途任务轮询：podium 不在线时错误静默，起来后自动有数据
        appState.notifier.prepare()
        appState.poller.start()
        if appState.supervisor.settingsProvider().autoStartPodium {
            appState.supervisor.start()
        }
    }

    /// 统一清理链：面板「退出」、Cmd+Q、SIGTERM、SIGINT 都走到这里。
    /// 先优雅停止 podium（SIGTERM → 最多等 10 秒 → SIGKILL），再退出，不留孤儿进程。
    /// 注销 / 关机场景由系统终止流程触发到这里，目标是尽力优雅关停；宽限期内没清完，
    /// podium 会被系统直接 SIGKILL，由 SQLite WAL 的崩溃安全保证数据不受损。
    ///
    /// 这里同步等待停止完成：terminateLater 等待期间 Swift 并发的 Task 不会被调度
    /// （实测信号触发后 Task 一直不执行），只能阻塞主线程等 stop 完成再回复终止。
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let appState else { return .terminateNow }
        signalSources.forEach { $0.cancel() }
        let stopped = DispatchSemaphore(value: 0)
        appState.supervisor.stop {
            stopped.signal()
        }
        _ = stopped.wait(timeout: .now() + 15)
        // 锁最后释放：停 podium 最长 10 秒的窗口内，第三实例拿到锁会进入陈旧的只观察状态
        instanceLock.release()
        return .terminateNow
    }

    /// 安装 SIGTERM / SIGINT 处理器。
    /// 外部信号到达时不能假设主线程还能正常跑 AppKit 事件循环，所以处理器本体只做置标志，
    /// 再转发 terminate 让主上下文执行与面板退出完全相同的清理链。
    private func installSignalHandlers() {
        for signo in [SIGTERM, SIGINT] {
            signal(signo, SIG_IGN) // 屏蔽默认动作，交给 DispatchSource 接收
            let source = DispatchSource.makeSignalSource(signal: signo, queue: .main)
            source.setEventHandler { [weak self] in
                guard let self else { return }
                self.lastReceivedSignal = signo // 只做置标志
                NSApplication.shared.terminate(nil) // 转发到主上下文跑统一清理链
            }
            source.resume()
            signalSources.append(source)
        }
    }

    /// 面板每次打开都立即刷新一次统计与在途任务。
    /// AppKit 没有「窗口变为可见」通知，用两个最接近的信号兜底：
    /// didBecomeKey（菜单栏面板每次打开都会拿到键盘焦点）与
    /// didChangeOcclusionState（可见性变化，配合 isVisible 判断）。
    /// MenuBarExtra（window 样式）二次打开时面板视图只隐藏不卸载，
    /// PanelView.onAppear 不会重复触发，靠这里补上每次打开的刷新。
    private func installPanelVisibilityObserver() {
        let refresh: (Notification) -> Void = { [weak self] notification in
            // 遮挡状态变化时只对「真的可见」的窗口刷新
            if let window = notification.object as? NSWindow, !window.isVisible { return }
            self?.appState?.poller.refreshNow()
        }
        panelVisibilityObservers = [
            NotificationCenter.default.addObserver(
                forName: NSWindow.didBecomeKeyNotification,
                object: nil,
                queue: .main,
                using: refresh
            ),
            NotificationCenter.default.addObserver(
                forName: NSWindow.didChangeOcclusionStateNotification,
                object: nil,
                queue: .main,
                using: refresh
            ),
        ]
    }
}
