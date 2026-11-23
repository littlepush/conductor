import AppKit
import StandKit
import SwiftUI

/// 菜单文案的纯函数推导（§3.1）：状态行与统计行的文字在这里拼，
/// 与视图渲染解耦，六种状态与取不到数据的场景都能直接单测。
enum MenuLine {
    /// 状态行（§3.1 状态文案表，全部英文）：
    /// running / waitingHuman 带绑定地址；starting 崩溃等待时给出第几次与倒计时；
    /// error 带原因；stopped 只有一个词。
    static func status(
        status: StandStatus,
        supervisorState: SupervisorState,
        settings: StandSettings,
        detail: String
    ) -> String {
        let address = "\(settings.host):\(settings.port)"
        switch status {
        case .running:
            return "Running — \(address)"
        case .waitingHuman:
            return "Waiting for input — \(address)"
        case .starting:
            if case .restartPending(let attempt, let delay) = supervisorState {
                return "Restarting (attempt \(attempt)) in \(Int(delay.rounded()))s"
            }
            return "Starting…"
        case .stopped:
            return "Stopped"
        case .observing:
            return "Observing external podium — \(address)"
        case .error:
            return "Error — \(detail)"
        }
    }

    /// 统计行 1：Turns in 7 days（stand 固定 daily_days=7 请求，turns 即 7 天窗口，
    /// 只显示数量不显示环比）。取不到数据（还没轮询到 / 401 凭证不匹配）显示「—」。
    static func turns(_ stats: StatsSnapshot?) -> String {
        "Turns in 7 days: \(stats.map { String($0.turns.count) } ?? "—")"
    }

    /// 统计行 2：Tokens in 7 days（tokens.total，大数缩写 k/M；stand 固定
    /// daily_days=7 请求，窗口即 7 天）。
    /// available=false（窗口内没有 token 数据）或取不到数据显示「—」。
    static func tokens(_ stats: StatsSnapshot?) -> String {
        guard let stats, stats.tokens.available else {
            return "Tokens in 7 days: —"
        }
        return "Tokens in 7 days: \(abbreviated(stats.tokens.total))"
    }

    /// conductor 账号状态行（§8：Not signed in / Connected / Disconnected 三态）：
    /// 没有账号邮箱 = Not signed in；有邮箱时按 connection_status 显示，
    /// connected 以外（disconnected / disabled——授权保留但隧道未运行）都是 Disconnected。
    /// 取不到快照（podium 不在线 / 还没轮询到）也显示 Not signed in。
    static func conductor(_ account: ConductorAccountSnapshot?) -> String {
        guard let account, account.accountEmail != nil else {
            return "Conductor: Not signed in"
        }
        return account.connectionStatus == "connected" ? "Conductor: Connected" : "Conductor: Disconnected"
    }

    /// 大数缩写：1,420,000 → 1.4M、820,000 → 820k
    static func abbreviated(_ value: Int) -> String {
        func trim(_ text: String) -> String {
            text.hasSuffix(".0") ? String(text.dropLast(2)) : text
        }
        if value >= 1_000_000 {
            return trim(String(format: "%.1f", Double(value) / 1_000_000)) + "M"
        }
        if value >= 1_000 {
            return trim(String(format: "%.1f", Double(value) / 1_000)) + "k"
        }
        return "\(value)"
    }
}

/// 菜单栏下拉菜单（菜单修订 §3.1：系统原生 .menu 样式，8 项固定结构）。
///
/// 宽度、行高、字体、高亮全部交给系统渲染；头行与状态 / 统计行是禁用态菜单项
/// （灰字、不可点），只有 Open Web Console / Operator / Settings / Quit 可点。
/// 清单未列出的功能（在途任务、自启开关、数据 / 日志目录）一律不展示，
/// 实时信息走菜单栏图标角标与系统通知。
struct MenuContent: View {
    @EnvironmentObject private var appState: StandAppState

    var body: some View {
        headerRow
        Divider()
        statusRow
        Text(MenuLine.turns(appState.stats)).disabled(true)
        Text(MenuLine.tokens(appState.stats)).disabled(true)
        Text(MenuLine.conductor(appState.conductorAccount)).disabled(true)
        Divider()
        openConsoleItem
        if !appState.operatorEntries.isEmpty {
            operatorMenu
        }
        // conductor 账号（§8）：登录成功不自动启用远程连接，启用是设置里的独立项
        if appState.canSignInToConductor {
            Button("Sign in…") {
                appState.signInToConductor()
            }
        }
        if appState.canSignOutFromConductor {
            Button("Sign out") {
                appState.signOutFromConductor()
            }
        }
        Divider()
        Button("Settings…") {
            appState.openSettings()
        }
        Button("Quit Conductor") {
            NSApplication.shared.terminate(nil)
        }
    }

    /// 头行：16pt 剪影 logo（template，禁用态由系统灰化）+ 标题 + 版本，禁用态不可点
    private var headerRow: some View {
        Label {
            Text("Conductor \(versionText)")
        } icon: {
            Image(nsImage: MenuBarMark.plainImage())
        }
        .disabled(true)
    }

    /// 状态行：按 §3.1 状态文案表；有附加说明（版本、错误原因）时悬停可见全文
    private var statusRow: some View {
        Text(appState.statusLine)
            .disabled(true)
            .help(appState.statusDetail.isEmpty ? appState.statusLine : appState.statusDetail)
    }

    /// Open Web Console：按 §4.7 URL 三态规则打开（凭证逻辑不变）；
    /// 运行中 / 等待人工 / 只观察之外禁用（错误状态下端口上没有 podium）
    private var openConsoleItem: some View {
        Button("Open Web Console") {
            guard let url = appState.consoleURL() else { return }
            NSWorkspace.shared.open(url)
        }
        .disabled(!appState.canOpenConsole)
    }

    /// Operator 子菜单（§3.1）：托管运行中 = Stop + Restart；
    /// 已停止 / 错误 = Start + Restart（Restart 禁用）；只观察模式不出现（外层已挡）
    private var operatorMenu: some View {
        Menu("Operator") {
            ForEach(Array(appState.operatorEntries.enumerated()), id: \.offset) { _, entry in
                switch entry {
                case .stop:
                    Button("Stop") {
                        appState.supervisor.stop()
                    }
                case .start:
                    Button("Start") {
                        appState.supervisor.start()
                    }
                case .restart(let enabled):
                    Button("Restart") {
                        appState.supervisor.restart()
                    }
                    .disabled(!enabled)
                }
            }
        }
    }

    /// 应用版本号（.app 的 CFBundleShortVersionString，与 build-app.sh 写入值同源）
    private var versionText: String {
        guard let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              !version.isEmpty else {
            return ""
        }
        return "v\(version)"
    }
}

#Preview {
    let previewDir = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".agents/tmp/stand-preview")

    MenuContent()
        .environmentObject(StandAppState(
            settingsStore: SettingsStore(fileURL: previewDir.appendingPathComponent("stand.json")),
            supervisor: Supervisor(
                settingsProvider: { .default },
                podiumExecutable: nil,
                batonExecutable: nil,
                webrootDirectory: nil,
                dataDirectory: previewDir
            ),
            poller: StatusPoller(settingsProvider: { .default }),
            notifier: Notifier()
        ))
}
