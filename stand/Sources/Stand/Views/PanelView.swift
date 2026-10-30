import StandKit
import SwiftUI

/// 菜单栏面板。
///
/// 状态行、打开 Web 控制台、统计摘要（/api/stats）、在途任务（/api/sessions）、
/// 托管操作、退出。统计与任务取不到（401，只观察模式凭证不匹配）时两区显示降级文案。
struct PanelView: View {
    @EnvironmentObject private var appState: StandAppState

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            statusSection
            consoleButton
            Divider()
            statsSection
            Divider()
            tasksSection
            Divider()
            actionSection
            Divider()
            settingsSection
            quitButton
        }
        .padding(16)
        .frame(width: 320)
        .onAppear {
            // 面板打开瞬间立即拉取一次统计与在途任务；
            // 开机自启状态也重新同步（用户可能在系统设置里改过）
            appState.poller.refreshNow()
            appState.refreshLaunchAtLogin()
        }
    }

    /// 状态行：状态图标 + 文字 + 附加说明（版本号、地址、错误原因）
    private var statusSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Image(systemName: appState.status.iconName)
                    .foregroundStyle(appState.status == .error ? Color.red : Color.secondary)
                Text(appState.status.label)
                    .font(.headline)
                Spacer()
            }
            if !appState.statusDetail.isEmpty {
                Text(appState.statusDetail)
                    .font(.caption)
                    .foregroundStyle(appState.status == .error ? Color.red : Color.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// 打开 Web 控制台（api_token 模式自动带 ?token=，musical 启动引导消费）
    private var consoleButton: some View {
        Button("打开 Web 控制台") {
            guard let url = appState.consoleURL() else { return }
            NSWorkspace.shared.open(url)
        }
        .disabled(!appState.canOpenConsole)
        .frame(maxWidth: .infinity)
    }

    /// 统计摘要：会话（总数 / 活跃 / 等待人工）、7 天任务（含环比）、30 天 token。
    /// token 无数据（available=false）时整行隐藏，与 musical Storage 页同规则。
    private var statsSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("统计摘要")
                .font(.subheadline)
                .foregroundStyle(.secondary)
            if appState.apiUnauthorized {
                degradedCopy
            } else if let stats = appState.stats {
                HStack {
                    Text("会话")
                    Spacer()
                    Text("\(stats.sessions.total) · 活跃 \(stats.sessions.active) · 等待人工 \(stats.sessions.waiting)")
                }
                HStack {
                    Text("7 天任务")
                    Spacer()
                    Text(Self.turnWindowText(stats.turns7d))
                }
                if stats.tokens30d.available {
                    HStack {
                        Text("30 天 token")
                        Spacer()
                        Text("in \(stats.tokens30d.input) · out \(stats.tokens30d.output) · 共 \(stats.tokens30d.total)")
                    }
                }
            } else {
                Text("等待数据中…")
                    .foregroundStyle(.secondary)
            }
        }
    }

    /// 在途任务：每行会话名、provider、状态、已运行时长；点击直达会话页。
    /// 空列表显示空态文案；401 时与统计区同款降级文案。
    private var tasksSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("在途任务")
                .font(.subheadline)
                .foregroundStyle(.secondary)
            if appState.apiUnauthorized {
                degradedCopy
            } else if appState.tasks.isEmpty {
                Text("当前没有在途任务")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(appState.tasks) { task in
                    Button {
                        guard let url = appState.consoleURL(sessionID: task.sessionId) else { return }
                        NSWorkspace.shared.open(url)
                    } label: {
                        HStack(spacing: 8) {
                            Image(systemName: task.waitingHuman ? "person.fill.questionmark" : "clock")
                                .font(.caption)
                                .foregroundStyle(task.waitingHuman ? Color.orange : Color.secondary)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(task.title)
                                    .lineLimit(1)
                                Text("\(task.provider) · \(task.status)")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                            Spacer()
                            Text(Self.elapsedText(task.elapsed(now: Date())))
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    /// 只观察模式凭证不匹配时的降级文案（§4.7：不弹错误框）
    private var degradedCopy: some View {
        Text("无法读取外部实例数据（凭证不匹配），可在设置窗口核对凭证")
            .font(.caption)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// 托管操作：只观察模式下不显示（不托管外部实例）；错误状态只给「启动」用于重试
    private var actionSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            if appState.canStart {
                Button("启动 podium") {
                    appState.supervisor.start()
                }
                .frame(maxWidth: .infinity)
            }
            if appState.canStop {
                HStack(spacing: 8) {
                    Button("停止") {
                        appState.supervisor.stop()
                    }
                    .frame(maxWidth: .infinity)
                    Button("重启") {
                        appState.supervisor.restart()
                    }
                    .frame(maxWidth: .infinity)
                }
            }
        }
    }

    /// 设置与工具：开机自启开关（SMAppService，状态与系统设置互通）与设置窗口入口
    private var settingsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Toggle("开机时自动启动", isOn: Binding(
                get: { appState.launchAtLogin },
                set: { appState.setLaunchAtLogin($0) }
            ))
            if let error = appState.launchAtLoginError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Button("设置…") {
                appState.openSettings()
            }
            .frame(maxWidth: .infinity)
        }
    }

    /// 退出：走统一清理链（先停 podium 再退出），与信号处理共用
    private var quitButton: some View {
        Button("退出 Conductor") {
            NSApplication.shared.terminate(nil)
        }
        .frame(maxWidth: .infinity)
    }

    // MARK: - 文案格式化

    /// 7 天任务数 + 环比：prev 为 0（delta 为 null）时不显示环比
    private static func turnWindowText(_ window: StatsSnapshot.TurnWindow) -> String {
        if let delta = window.deltaPct {
            return "\(window.count)（\(delta >= 0 ? "+" : "")\(String(format: "%.1f", delta))%）"
        }
        return "\(window.count)"
    }

    /// 已运行时长：N 秒 / N 分钟 / N 小时 N 分钟
    private static func elapsedText(_ interval: TimeInterval) -> String {
        let seconds = Int(interval)
        if seconds < 60 {
            return "\(seconds) 秒"
        }
        let minutes = seconds / 60
        if minutes < 60 {
            return "\(minutes) 分钟"
        }
        return "\(minutes / 60) 小时 \(minutes % 60) 分钟"
    }
}

#Preview {
    PanelView()
        .environmentObject(StandAppState(
            settingsStore: SettingsStore(fileURL: URL(fileURLWithPath: "/tmp/stand-preview/stand.json")),
            supervisor: Supervisor(
                settingsProvider: { .default },
                podiumExecutable: nil,
                batonExecutable: nil,
                dataDirectory: URL(fileURLWithPath: "/tmp/stand-preview")
            ),
            poller: StatusPoller(settingsProvider: { .default }),
            notifier: Notifier()
        ))
}
