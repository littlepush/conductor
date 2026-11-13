import AppKit
import Foundation
import ServiceManagement
import StandKit

/// 应用委托：开机后按配置自动拉起 podium；单实例检查；把「退出」和外部信号收进同一条清理链。
final class AppDelegate: NSObject, NSApplicationDelegate {

    /// 应用状态由 StandApp.init 创建完成后注入
    var appState: StandAppState!
    private var signalSources: [DispatchSourceSignal] = []
    /// 单实例文件锁：拿不到说明已有实例在跑
    private var instanceLock = SingleInstanceLock()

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
            alert.messageText = "Conductor is already running"
            alert.informativeText = "Conductor is already running in the menu bar. This instance will quit."
            alert.alertStyle = .informational
            alert.runModal()
            NSApplication.shared.terminate(nil)
            return
        }
        installSignalHandlers()
        // 首次启动生成默认配置文件（人可读写，之后可手工编辑）
        let firstLaunch = !appState.settingsStore.exists
        if firstLaunch {
            try? appState.settingsStore.save(.default)
        }
        // 登录项同步（Issue #181）：开发构建不碰登录项；正式安装幂等重注册自愈
        // 被污染的记录；用户在系统设置里移除后尊重选择不再注册。决策规则见 LoginItemSync
        syncLaunchAtLogin(firstLaunch: firstLaunch)
        // 通知授权与统计 / 在途任务轮询：podium 不在线时错误静默，起来后自动有数据
        appState.notifier.prepare()
        appState.poller.start()
        if appState.supervisor.settingsProvider().autoStartPodium {
            appState.supervisor.start()
        }
    }

    /// 登录项同步（Issue #181）：每次启动按 LoginItemSync 的决策对系统登录项做一次
    /// 对齐。注册失败不打断启动，只发一条系统通知提示用户手动添加；决策产生的
    /// 记忆变化（wasEnabled 快照 / userDisabled 置位）写回 stand.json。
    private func syncLaunchAtLogin(firstLaunch: Bool) {
        guard let appState else { return }
        var settings = (try? appState.settingsStore.load()) ?? .default
        let context = LoginItemSync.Context(
            bundleURL: Bundle.main.bundleURL,
            systemStatus: SMAppService.mainApp.status,
            isFirstLaunch: firstLaunch,
            userDisabled: settings.loginItemUserDisabled,
            wasEnabledLastLaunch: settings.loginItemWasEnabled
        )
        let decision = LoginItemSync.decide(context)
        switch decision.action {
        case .register:
            do {
                try SMAppService.mainApp.register()
            } catch {
                appState.notifier.notifyLaunchAtLoginRegistrationFailed()
            }
        case .markUserDisabled:
            settings.loginItemUserDisabled = true
        case .none:
            break
        }
        // wasEnabled 只有决策给出新快照（非 nil）或 userDisabled 刚置位时才落盘，
        // 避免「保守不动作」的场合把无记忆写成 false、丢失「无法判断」语义
        if decision.action == LoginItemSync.Action.markUserDisabled || decision.wasEnabled != nil {
            settings.loginItemWasEnabled = decision.wasEnabled
            try? appState.settingsStore.save(settings)
        }
    }

    /// 统一清理链：菜单「Quit Conductor」、Cmd+Q、SIGTERM、SIGINT 都走到这里。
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
    /// 再转发 terminate 让主上下文执行与菜单退出完全相同的清理链。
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
}
