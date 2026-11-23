import AppKit
import Combine
import Foundation
import StandKit

/// stand 的运行状态。菜单栏图标与菜单状态行都从这里取。
///
/// 由 Supervisor 的状态驱动切换：Supervisor 管进程事实，这里管展示口径。
enum StandStatus {
    /// 已停止：剪影 30% 透明（最淡）
    case stopped
    /// 正在启动或崩溃后等待自动重启（restartPending 归并到这里，剪影 45% 透明）
    case starting
    /// 运行中：剪影实色
    case running
    /// 有任务等待人工输入：实色剪影 + 右上角圆点角标（P3 接入统计轮询后才会出现）
    case waitingHuman
    /// 端口上已有外部 podium：只观察不托管
    case observing
    /// 错误（例如端口被外来进程占用）
    case error

    /// 状态词（§3.2：用户可见文案一律英文），菜单状态行从这里取词
    var label: String {
        switch self {
        case .stopped:
            return "Stopped"
        case .starting:
            return "Starting"
        case .running:
            return "Running"
        case .waitingHuman:
            return "Waiting for input"
        case .observing:
            return "Observing"
        case .error:
            return "Error"
        }
    }
}

/// Operator 子菜单的一条候选操作（§3.1）：
/// 运行中给 Stop + Restart（可用）；已停止 / 错误给 Start + Restart（禁用）；
/// 只观察模式下整个子菜单不出现（`operatorEntries` 返回空数组）。
enum OperatorEntry: Equatable {
    /// 已停止 / 错误时显示，错误时即重试
    case start(enabled: Bool)
    /// 托管运行中显示
    case stop
    /// 停止 / 错误时禁用
    case restart(enabled: Bool)

    /// 条目推导规则（§3.1）：托管运行中（含启动中 / 等待人工）给 Stop + Restart；
    /// 已停止 / 错误给 Start + Restart（禁用）；只观察（既不可启动也不可托管）给空
    static func operatorEntries(canStart: Bool, canStop: Bool) -> [OperatorEntry] {
        if canStop {
            return [.stop, .restart(enabled: true)]
        }
        if canStart {
            return [.start(enabled: true), .restart(enabled: false)]
        }
        return []
    }
}

/// 应用级状态：持有配置、托管器、轮询器与通知器，把进程与 API 事实翻译成菜单展示。
final class StandAppState: ObservableObject {
    /// 当前状态，驱动菜单栏图标与菜单状态行
    @Published private(set) var status: StandStatus = .stopped
    /// 状态行附加说明（版本号、错误原因等），悬停状态行时经 help 提示展示
    @Published private(set) var statusDetail: String = ""
    /// 统计快照（nil = 还没取到或取数失败，如只观察模式凭证不匹配返回 401）；
    /// 取不到时菜单统计行显示「—」
    @Published private(set) var stats: StatsSnapshot?
    /// conductor 账号状态快照（nil = 还没轮询到）；菜单 Conductor 状态行、
    /// Sign in / Sign out 与设置窗口远程区块都从这里取
    @Published private(set) var conductorAccount: ConductorAccountSnapshot?

    let settingsStore: SettingsStore
    /// podium 的 LLM 标题配置文件（设置窗口保存 LLM 字段时写入 llm.json；
    /// 默认指向数据目录，测试可注入临时目录）
    let llmConfigFile: LlmConfigFile
    let supervisor: Supervisor
    let poller: StatusPoller
    let notifier: Notifier

    /// 设置窗口控制器：懒创建，避免初始化时互相引用
    private(set) lazy var settingsWindowController = SettingsWindowController(appState: self)

    /// 有任务等待人工输入时菜单栏图标升级；Supervisor 回到运行状态时撤下
    private var waitingHumanActive = false
    private var cancellables = Set<AnyCancellable>()

    init(
        settingsStore: SettingsStore,
        supervisor: Supervisor,
        poller: StatusPoller,
        notifier: Notifier,
        llmConfigFile: LlmConfigFile = LlmConfigFile(fileURL: StandPaths.llmConfigFile)
    ) {
        self.settingsStore = settingsStore
        self.llmConfigFile = llmConfigFile
        self.supervisor = supervisor
        self.poller = poller
        self.notifier = notifier
        supervisor.$state
            .receive(on: DispatchQueue.main)
            .sink { [weak self] state in
                self?.apply(supervisorState: state)
            }
            .store(in: &cancellables)
        poller.$stats
            .receive(on: DispatchQueue.main)
            .sink { [weak self] snapshot in
                guard let self else { return }
                self.stats = snapshot
                // 等待人工输入的标记挂在「运行中」上；退出等待后回到普通运行态
                if let snapshot, snapshot.sessions.waiting > 0 {
                    self.waitingHumanActive = true
                } else {
                    self.waitingHumanActive = false
                }
                self.reapplyStatus()
            }
            .store(in: &cancellables)
        poller.$account
            .receive(on: DispatchQueue.main)
            .sink { [weak self] account in
                self?.conductorAccount = account
            }
            .store(in: &cancellables)
        poller.onWaitingHuman = { [weak self] waiting in
            guard let self, self.supervisor.settingsProvider().notifyWaitingHuman else { return }
            self.notifier.notifyWaitingHuman(
                sessionID: waiting.first?.sessionId,
                waitingCount: waiting.count
            )
        }
        notifier.onOpenSession = { [weak self] sessionID in
            guard let self, let url = self.consoleURL(sessionID: sessionID) else { return }
            NSWorkspace.shared.open(url)
        }
    }

    /// 「启动」可用：已停止或错误（错误时用来重试）
    var canStart: Bool {
        status == .stopped || status == .error
    }

    /// 「停止 / 重启」可用：托管中的状态
    var canStop: Bool {
        status == .running || status == .starting || status == .waitingHuman
    }

    /// 打开 Web 控制台可用：运行中、等待人工或只观察
    var canOpenConsole: Bool {
        switch status {
        case .running, .waitingHuman, .observing:
            return true
        default:
            return false
        }
    }

    /// 菜单状态行的完整文案（§3.1 状态文案表：Running — host:port / Stopped / Error — 原因 等）
    var statusLine: String {
        MenuLine.status(
            status: status,
            supervisorState: supervisor.state,
            settings: supervisor.settingsProvider(),
            detail: statusDetail
        )
    }

    /// Operator 子菜单条目（§3.1）：只观察模式（既不可启动也不可托管）返回空数组——
    /// 菜单里整个 Operator 子菜单不出现
    var operatorEntries: [OperatorEntry] {
        OperatorEntry.operatorEntries(canStart: canStart, canStop: canStop)
    }

    /// 打开设置窗口（菜单「Settings…」入口）
    func openSettings() {
        settingsWindowController.show()
        // 远程区块不等下一个轮询周期：打开窗口立即取一次账号状态
        poller.pollAccountNow()
    }

    // MARK: - conductor 账号（api.md 账号状态本机接口）

    /// 「Sign in…」可用：podium 在线（有账号快照才说明最近一次轮询成功）且未登录。
    /// 快照为 nil 时无法区分「离线」和「未登录」，按钮置灰避免点击后无声失败。
    var canSignInToConductor: Bool {
        conductorAccount?.accountEmail == nil && conductorAccount != nil
    }

    /// 「Sign out」可用：已登录（有账号邮箱）
    var canSignOutFromConductor: Bool {
        conductorAccount?.accountEmail != nil
    }

    /// 菜单「Sign in…」：发起设备授权并用浏览器打开授权页。
    /// 登录成功不自动启用远程连接（远程开关是设置里的独立项）。
    func signInToConductor() {
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async {
            let client = PodiumClient()
            let result = client.startLogin(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings,
                deviceName: Host.current().localizedName ?? "This Mac"
            )
            DispatchQueue.main.async {
                switch result {
                case .success(let start):
                    if let url = URL(string: start.verificationUrl) {
                        NSWorkspace.shared.open(url)
                    }
                case .failure:
                    break // 授权发起失败：下一个轮询周期刷新状态，按钮按新状态回置
                }
            }
        }
    }

    /// 菜单「Sign out」：conductor 确认删除设备与服务后，podium 清除本机授权
    func signOutFromConductor() {
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async { [weak self] in
            let client = PodiumClient()
            let result = client.signOut(host: DialHost.dial(settings.host), port: settings.port, settings: settings)
            DispatchQueue.main.async {
                guard let self else { return }
                if case .success = result {
                    // 退出后立即刷新一次账号状态，菜单状态行不等下一个周期
                    self.poller.pollAccountNow()
                }
            }
        }
    }

    /// 设置窗口「应用」时保存远程配置（podium 侧校验；结果经 completion 回调主线程回显）
    func applyConductorRemoteSettings(
        remoteEnabled: Bool,
        conductorUrl: String,
        completion: @escaping (String?) -> Void
    ) {
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async { [weak self] in
            let client = PodiumClient()
            let result = client.applyRemoteSettings(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings,
                remoteEnabled: remoteEnabled,
                conductorUrl: conductorUrl
            )
            DispatchQueue.main.async {
                switch result {
                case .success:
                    completion(nil)
                    // 状态行 / 连接状态立即刷新
                    self?.poller.pollAccountNow()
                case .failure(.denied(let message)):
                    completion(message)
                case .failure(.unauthorized):
                    completion("podium rejected the local credential; check the settings")
                case .failure(.unreachable):
                    completion("podium is not reachable; start it first")
                }
            }
        }
    }

    /// 查询当前在途会话数（设置窗口应用前的中断确认用，§4.13）。
    /// 用变更前的配置查：运行中的实例监听的是旧地址。
    /// 查询失败（podium 没起来等）按 0 处理——宁可少打断，不在确认环节卡住。
    func fetchActiveSessionCount(oldSettings: StandSettings, completion: @escaping (Int) -> Void) {
        DispatchQueue.global().async {
            let host = DialHost.dial(oldSettings.host)
            let result = PodiumClient().fetchStats(host: host, port: oldSettings.port, settings: oldSettings)
            let count = (try? result.get())?.sessions.active ?? 0
            DispatchQueue.main.async {
                completion(count)
            }
        }
    }

    /// Web 控制台地址，按凭证状态构建（§4.7 规则表：api_token 模式带 ?token=，
    /// 由 musical §4.12 启动引导消费并清除；Basic 交给浏览器原生密码框）。
    func consoleURL(sessionID: String? = nil) -> URL? {
        let settings = supervisor.settingsProvider()
        return WebConsoleURL.make(
            host: settings.host,
            port: settings.port,
            settings: settings,
            sessionID: sessionID
        )
    }

    private func apply(supervisorState: SupervisorState) {
        switch supervisorState {
        case .stopped:
            waitingHumanActive = false
            poller.resetTracking()
            applyStatus(.stopped, detail: "")
        case .starting:
            applyStatus(.starting, detail: "")
        case .running(let version, _):
            applyStatus(.running, detail: version.map { "podium \($0)" } ?? "")
        case .restartPending(let attempt, let delay):
            // 崩溃自动重启：发异常类通知（§4.8 触发二）
            notifier.notifyCrashRestart(attempt: attempt)
            let seconds = Int(delay.rounded())
            applyStatus(.starting, detail: "podium exited unexpectedly; restart #\(attempt) in \(seconds)s")
        case .observing(let version):
            applyStatus(.observing, detail: "external podium \(version)")
        case .error(let message):
            waitingHumanActive = false
            applyStatus(.error, detail: message)
        }
    }

    /// 状态写入口：等待人工标记只叠加在运行态上
    private func applyStatus(_ base: StandStatus, detail: String) {
        status = (base == .running && waitingHumanActive) ? .waitingHuman : base
        statusDetail = detail
    }

    /// 等待人工标记变化后按 Supervisor 最新状态重算展示状态
    private func reapplyStatus() {
        switch supervisor.state {
        case .running(let version, _):
            applyStatus(.running, detail: version.map { "podium \($0)" } ?? "")
        default:
            break
        }
    }
}
