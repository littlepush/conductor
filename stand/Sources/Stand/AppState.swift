import Combine
import Foundation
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

/// 应用级状态：持有配置与托管器，把 Supervisor 的进程状态翻译成面板展示。
final class StandAppState: ObservableObject {
    /// 当前状态，驱动菜单栏图标与面板状态行
    @Published private(set) var status: StandStatus = .stopped
    /// 状态行附加文字（版本号、地址、错误说明等）
    @Published private(set) var statusDetail: String = ""

    let settingsStore: SettingsStore
    let supervisor: Supervisor

    private var cancellables = Set<AnyCancellable>()

    init(settingsStore: SettingsStore, supervisor: Supervisor) {
        self.settingsStore = settingsStore
        self.supervisor = supervisor
        supervisor.$state
            .receive(on: DispatchQueue.main)
            .sink { [weak self] state in
                self?.apply(supervisorState: state)
            }
            .store(in: &cancellables)
    }

    /// 「启动」按钮可用：已停止或错误（错误时用来重试）
    var canStart: Bool {
        status == .stopped || status == .error
    }

    /// 「停止 / 重启」按钮可用：托管中的状态
    var canStop: Bool {
        status == .running || status == .starting
    }

    /// 打开 Web 控制台可用：运行中或只观察
    var canOpenConsole: Bool {
        status == .running || status == .observing
    }

    /// Web 控制台地址。0.0.0.0 / :: 在浏览器里打不开，换成回环地址访问自己。
    /// 凭证衔接（?token=）在 P3 接入，这里先给基础地址。
    var consoleURL: URL? {
        let settings = supervisor.settingsProvider()
        let host = (settings.host == "0.0.0.0" || settings.host == "::") ? "127.0.0.1" : settings.host
        let formattedHost = host.contains(":") ? "[\(host)]" : host
        return URL(string: "http://\(formattedHost):\(settings.port)/web/")
    }

    private func apply(supervisorState: SupervisorState) {
        let settings = supervisor.settingsProvider()
        let address = "\(settings.host):\(settings.port)"
        switch supervisorState {
        case .stopped:
            status = .stopped
            statusDetail = ""
        case .starting:
            status = .starting
            statusDetail = "正在启动"
        case .running(let version, _):
            status = .running
            statusDetail = [version.map { "podium \($0)" }, address]
                .compactMap { $0 }
                .joined(separator: " · ")
        case .restartPending(let attempt, let delay):
            status = .starting
            statusDetail = "podium 意外退出，\(Int(delay.rounded())) 秒后第 \(attempt) 次重启"
        case .observing(let version):
            status = .observing
            statusDetail = "检测到外部 podium \(version)，不托管"
        case .error(let message):
            status = .error
            statusDetail = message
        }
    }
}
