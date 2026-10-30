import AppKit
import Combine
import Foundation
import ServiceManagement
import StandKit

/// stand 的运行状态。菜单栏图标与面板状态行都从这里取。
///
/// 由 Supervisor 的状态驱动切换：Supervisor 管进程事实，这里管展示口径。
enum StandStatus {
    /// 已停止：灰色空心圆
    case stopped
    /// 正在启动或崩溃后等待自动重启
    case starting
    /// 运行中：实心圆
    case running
    /// 有任务等待人工输入：带标记的圆（P3 接入统计轮询后才会出现）
    case waitingHuman
    /// 端口上已有外部 podium：只观察不托管
    case observing
    /// 错误（例如端口被外来进程占用）
    case error

    /// 菜单栏图标用的 SF Symbol 名
    var iconName: String {
        switch self {
        case .stopped:
            return "circle"
        case .starting:
            return "circle.dashed"
        case .running:
            return "circle.fill"
        case .waitingHuman:
            return "exclamationmark.circle.fill"
        case .observing:
            return "binoculars.fill"
        case .error:
            return "exclamationmark.triangle.fill"
        }
    }

    /// 面板状态行显示的文字
    var label: String {
        switch self {
        case .stopped:
            return "已停止"
        case .starting:
            return "启动中"
        case .running:
            return "运行中"
        case .waitingHuman:
            return "等待人工输入"
        case .observing:
            return "只观察模式"
        case .error:
            return "错误"
        }
    }
}

/// 应用级状态：持有配置、托管器、轮询器与通知器，把进程与 API 事实翻译成面板展示。
final class StandAppState: ObservableObject {
    /// 当前状态，驱动菜单栏图标与面板状态行
    @Published private(set) var status: StandStatus = .stopped
    /// 状态行附加文字（版本号、地址、错误说明等）
    @Published private(set) var statusDetail: String = ""
    /// 统计摘要（nil = 还没取到；凭证不匹配时看 apiUnauthorized）
    @Published private(set) var stats: StatsSnapshot?
    /// 在途任务列表（15 秒轮询）
    @Published private(set) var tasks: [ActiveTask] = []
    /// /api/stats 或 /api/sessions 返回 401（只观察模式下凭证与外部实例不匹配）
    @Published private(set) var apiUnauthorized = false

    let settingsStore: SettingsStore
    let supervisor: Supervisor
    let poller: StatusPoller
    let notifier: Notifier

    /// 开机自启开关状态（SMAppService，§4.9）；用户也可能在系统设置里改，面板打开时重新同步
    @Published private(set) var launchAtLogin = false
    /// 自启开关的错误说明（注册失败、需要用户在系统设置里批准等）
    @Published private(set) var launchAtLoginError: String?

    /// 设置窗口控制器：懒创建，避免初始化时互相引用
    private(set) lazy var settingsWindowController = SettingsWindowController(appState: self)

    /// 有任务等待人工输入时菜单栏图标升级；Supervisor 回到运行状态时撤下
    private var waitingHumanActive = false
    private var cancellables = Set<AnyCancellable>()

    init(settingsStore: SettingsStore, supervisor: Supervisor, poller: StatusPoller, notifier: Notifier) {
        self.settingsStore = settingsStore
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
        poller.$tasks
            .receive(on: DispatchQueue.main)
            .assign(to: &$tasks)
        poller.$apiUnauthorized
            .receive(on: DispatchQueue.main)
            .assign(to: &$apiUnauthorized)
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

    /// 「启动」按钮可用：已停止或错误（错误时用来重试）
    var canStart: Bool {
        status == .stopped || status == .error
    }

    /// 「停止 / 重启」按钮可用：托管中的状态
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

    /// 打开设置窗口（面板「设置…」入口）
    func openSettings() {
        settingsWindowController.show()
    }

    /// 打开面板时从 SMAppService 重新读自启状态：用户可能在系统设置里改过
    func refreshLaunchAtLogin() {
        switch SMAppService.mainApp.status {
        case .enabled:
            launchAtLogin = true
            launchAtLoginError = nil
        case .requiresApproval:
            launchAtLogin = true
            launchAtLoginError = "请前往 系统设置 → 通用 → 登录项 允许 Conductor 开机启动"
        case .notRegistered:
            launchAtLogin = false
            launchAtLoginError = nil
        default:
            launchAtLogin = false
            launchAtLoginError = "当前环境不支持开机自启"
        }
    }

    /// 设置自启开关。失败时回滚展示状态并留下错误说明，不静默（§4.9）。
    func setLaunchAtLogin(_ enabled: Bool) {
        do {
            if enabled {
                try SMAppService.mainApp.register()
            } else {
                try SMAppService.mainApp.unregister()
            }
        } catch {
            launchAtLoginError = "开机自启设置失败：\(error.localizedDescription)"
        }
        refreshLaunchAtLogin()
    }

    /// 查询当前在途会话数（设置窗口应用前的中断确认用，§4.13）。
    /// 用变更前的配置查：运行中的实例监听的是旧地址。
    /// 查询失败（podium 没起来等）按 0 处理——宁可少打断，不在确认环节卡住。
    func fetchActiveSessionCount(oldSettings: StandSettings, completion: @escaping (Int) -> Void) {
        DispatchQueue.global().async {
            let host = (oldSettings.host == "0.0.0.0" || oldSettings.host == "::")
                ? "127.0.0.1" : oldSettings.host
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
        let settings = supervisor.settingsProvider()
        let address = "\(settings.host):\(settings.port)"
        switch supervisorState {
        case .stopped:
            waitingHumanActive = false
            poller.resetTracking()
            applyStatus(.stopped, detail: "")
        case .starting:
            applyStatus(.starting, detail: "正在启动")
        case .running(let version, _):
            applyStatus(
                .running,
                detail: [version.map { "podium \($0)" }, address].compactMap { $0 }.joined(separator: " · ")
            )
        case .restartPending(let attempt, let delay):
            // 崩溃自动重启：发异常类通知（§4.8 触发二）
            notifier.notifyCrashRestart(attempt: attempt)
            applyStatus(.starting, detail: "podium 意外退出，\(Int(delay.rounded())) 秒后第 \(attempt) 次重启")
        case .observing(let version):
            applyStatus(.observing, detail: "检测到外部 podium \(version)，不托管")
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
            let settings = supervisor.settingsProvider()
            let address = "\(settings.host):\(settings.port)"
            applyStatus(
                .running,
                detail: [version.map { "podium \($0)" }, address].compactMap { $0 }.joined(separator: " · ")
            )
        default:
            break
        }
    }
}
