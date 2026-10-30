import AppKit
import StandKit
import SwiftUI

/// 菜单栏面板（UI 迭代计划 §4.4：宽 360pt，区块自上而下为头部 / 状态条 / 主操作 /
/// 统计 / 在途任务 / 操作行 / 底部工具条，hairline 分隔线只在四组之间出现）。
///
/// 交互语义与文案全部沿用现有规则（打开控制台、点击直达会话、托管操作显隐、
/// 401 降级、退出清理链），本次只改视觉层级：全面板唯一 prominent 按钮是
/// 「打开 Web 控制台」，启动 / 停止 / 重启降为紧凑三等分按钮，数据目录 /
/// 日志目录 / 退出收进底部文字按钮。
struct PanelView: View {
    @EnvironmentObject private var appState: StandAppState

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            headerSection
            statusSection
            sectionDivider
            consoleButton
            sectionDivider
            statsSection
            tasksSection
            sectionDivider
            actionSection
            sectionDivider
            bottomSection
        }
        .padding(16)
        .frame(width: 360)
        .onAppear {
            // 面板打开瞬间立即拉取一次统计与在途任务；
            // 开机自启状态也重新同步（用户可能在系统设置里改过）
            appState.poller.refreshNow()
            appState.refreshLaunchAtLogin()
        }
    }

    /// 分隔线：系统 Divider。容器的 16pt 内边距已让起点与文字左对齐，
    /// 终点到内容区右缘；不要再加 leading 内边距，否则会缩进 16pt
    private var sectionDivider: some View {
        Divider()
    }

    // MARK: - 头部与状态条

    /// 头部：品牌剪影（20pt，accent 色）+ 名称，右侧版本号（caption2 secondary）
    private var headerSection: some View {
        HStack(spacing: 8) {
            MenuBarMark.plainLabelImage()
                .resizable()
                .frame(width: 20, height: 20)
                .foregroundStyle(Palette.accent)
            Text("Conductor")
                .font(.system(size: 15, weight: .semibold))
            Spacer()
            if let version = Self.appVersion {
                Text("v\(version)")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
        }
    }

    /// 状态条：8pt 状态圆点（状态色）+ 13pt medium 状态名 + 附加说明（版本、地址、错误原因）
    private var statusSection: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(statusDotColor)
                .frame(width: 8, height: 8)
            Text(appState.status.label)
                .font(.system(size: 13, weight: .medium))
            if !appState.statusDetail.isEmpty {
                Text("· \(appState.statusDetail)")
                    .font(.system(size: 13))
                    .foregroundStyle(appState.status == .error ? Palette.err : .secondary)
                    .lineLimit(1)
                    // 错误说明被截断时悬停可见全文
                    .help(appState.statusDetail)
            }
        }
    }

    /// 状态圆点颜色：运行 / 只观察 = ok，启动中 / 等待人工 = warn，错误 = err，停止 = 系统次色
    private var statusDotColor: Color {
        switch appState.status {
        case .running, .observing:
            return Palette.ok
        case .starting, .waitingHuman:
            return Palette.warn
        case .error:
            return Palette.err
        case .stopped:
            return Color.secondary
        }
    }

    // MARK: - 主操作（全面板唯一 prominent 按钮）

    /// 打开 Web 控制台（api_token 模式自动带 ?token=，musical 启动引导消费）
    private var consoleButton: some View {
        Button {
            guard let url = appState.consoleURL() else { return }
            NSWorkspace.shared.open(url)
        } label: {
            Label("打开 Web 控制台", systemImage: "play.fill")
        }
        .buttonStyle(.borderedProminent)
        .controlSize(.large)
        .tint(Palette.accent)
        .disabled(!appState.canOpenConsole)
        .frame(maxWidth: .infinity)
    }

    // MARK: - 统计摘要

    /// 统计摘要：三列数字卡片——会话（活跃 / 等待人工）、7 天任务（环比）、30 天 token（in / out）。
    /// 所有数值 monospacedDigit（轮询刷新时宽度不跳动）；token 大数缩写，完整数值放 help 提示。
    /// token 无数据（available=false）时该列隐藏，剩两列平分宽度，与 musical Storage 页同规则。
    private var statsSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("统计摘要")
                .font(.caption)
                .foregroundStyle(.secondary)
            if appState.apiUnauthorized {
                degradedCopy
            } else if let stats = appState.stats {
                HStack(spacing: 0) {
                    statColumn(
                        value: "\(stats.sessions.total)",
                        label: "会话",
                        sub: "活跃 \(stats.sessions.active) · 等待人工 \(stats.sessions.waiting)"
                    )
                    statColumn(
                        value: "\(stats.turns7d.count)",
                        label: "7 天任务",
                        sub: Self.deltaText(stats.turns7d)
                    )
                    if stats.tokens30d.available {
                        statColumn(
                            value: Self.abbreviated(stats.tokens30d.total),
                            label: "30 天 token",
                            sub: "in \(Self.abbreviated(stats.tokens30d.input)) · out \(Self.abbreviated(stats.tokens30d.output))",
                            helpText: "in \(Self.grouped(stats.tokens30d.input)) · out \(Self.grouped(stats.tokens30d.output)) · 共 \(Self.grouped(stats.tokens30d.total))"
                        )
                    }
                }
            } else {
                Text("等待数据中…")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    /// 一列数字卡片：17pt semibold 数字（等宽数字）+ 标签 + 次行说明，三等分宽度。
    /// token 列带 help 提示（完整数值），其余列不带
    private func statColumn(value: String, label: String, sub: String, helpText: String? = nil) -> some View {
        let column = VStack(alignment: .leading, spacing: 2) {
            Text(value)
                .font(.system(size: 17, weight: .semibold))
                .monospacedDigit()
                .lineLimit(1)
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            if !sub.isEmpty {
                Text(sub)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        return Group {
            if let helpText {
                column.help(helpText)
            } else {
                column
            }
        }
    }

    // MARK: - 在途任务

    /// 在途任务：区块标题带计数；每行 40pt——provider 胶囊（accentSoft 底 accent 字）
    /// + 会话名（13pt 截断）+ 状态（等待人工 = warn 色）+ 已运行时长；行悬停高亮，
    /// 点击直达会话页（语义不变）。空列表显示空态（24pt 剪影 + 文案）。
    private var tasksSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !appState.apiUnauthorized {
                Text("在途任务 · \(appState.tasks.count)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
            if appState.apiUnauthorized {
                degradedCopy
            } else if appState.tasks.isEmpty {
                emptyTasks
            } else {
                VStack(spacing: 2) {
                    ForEach(appState.tasks) { task in
                        TaskRow(task: task, now: Date()) {
                            guard let url = appState.consoleURL(sessionID: task.sessionId) else { return }
                            NSWorkspace.shared.open(url)
                        }
                    }
                }
            }
        }
    }

    /// 空态：24pt 剪影（secondary 色 30% 透明）+ 文案
    private var emptyTasks: some View {
        VStack(spacing: 6) {
            MenuBarMark.plainLabelImage()
                .resizable()
                .frame(width: 24, height: 24)
                .foregroundStyle(.secondary.opacity(0.3))
            Text("当前没有在途任务")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 10)
    }

    /// 只观察模式凭证不匹配时的降级文案（§4.7：不弹错误框）
    private var degradedCopy: some View {
        Text("无法读取外部实例数据（凭证不匹配），可在设置窗口核对凭证")
            .font(.caption)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - 托管操作（紧凑三等分按钮）

    /// 托管操作：bordered 紧凑按钮三等分占位，按现有状态规则显隐——
    /// 只观察模式下整行不显示（不托管外部实例）；错误状态只给「启动」用于重试
    private var actionSection: some View {
        HStack(spacing: 8) {
            actionSlot(title: "启动 podium", shown: appState.canStart) {
                appState.supervisor.start()
            }
            actionSlot(title: "停止", shown: appState.canStop) {
                appState.supervisor.stop()
            }
            actionSlot(title: "重启", shown: appState.canStop) {
                appState.supervisor.restart()
            }
        }
    }

    /// 一个操作位：显示的按钮为 bordered 紧凑样式，隐藏时占位保持三等分
    private func actionSlot(title: String, shown: Bool, action: @escaping () -> Void) -> some View {
        Group {
            if shown {
                Button(title, action: action)
                    .buttonStyle(.bordered)
                    .controlSize(.small)
            }
        }
        .frame(maxWidth: .infinity)
    }

    // MARK: - 底部工具条

    /// 底部两行：开机自启小号开关 + 设置入口；数据目录 / 日志目录 / 退出为 caption 文字按钮
    private var bottomSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Toggle("开机时自动启动", isOn: Binding(
                    get: { appState.launchAtLogin },
                    set: { appState.setLaunchAtLogin($0) }
                ))
                .controlSize(.small)
                Spacer()
                Button("设置…") {
                    appState.openSettings()
                }
                .buttonStyle(.plain)
                .foregroundStyle(Palette.accent)
            }
            if let error = appState.launchAtLoginError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(Palette.err)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 16) {
                directoryButton("数据目录", directory: StandPaths.dataDirectory)
                directoryButton("日志目录", directory: logDirectory)
                Spacer()
                // 退出：走统一清理链（先停 podium 再退出），与信号处理共用
                Button("退出 Conductor") {
                    NSApplication.shared.terminate(nil)
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
            }
        }
    }

    /// podium 的日志目录（数据目录下的 logs/，与 podium 架构文档的日志布局一致）
    private var logDirectory: URL {
        StandPaths.dataDirectory.appendingPathComponent("logs")
    }

    /// 打开目录的 caption 文字按钮：目录不存在时先创建（podium 从未启动过时 logs/ 尚未生成）
    @ViewBuilder
    private func directoryButton(_ title: String, directory: URL) -> some View {
        Button(title) {
            try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            NSWorkspace.shared.open(directory)
        }
        .buttonStyle(.plain)
        .font(.caption)
        .foregroundStyle(Palette.accent)
    }

    // MARK: - 文案格式化

    /// 应用版本号（.app 的 CFBundleShortVersionString，与 build-app.sh 写入值同源）
    private static var appVersion: String? {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
    }

    /// 7 天任务环比：prev 为 0（delta 为 null）时不显示；升 = ↑，降 = ↓
    private static func deltaText(_ window: StatsSnapshot.TurnWindow) -> String {
        guard let delta = window.deltaPct else { return "" }
        let arrow = delta >= 0 ? "↑" : "↓"
        return "\(arrow)\(String(format: "%.1f", abs(delta)))%"
    }

    /// 大数缩写：1,420,000 → 1.4M、820,000 → 820k；完整数值放 help 提示
    private static func abbreviated(_ value: Int) -> String {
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

    /// 千分位完整数值（help 提示用）
    private static func grouped(_ value: Int) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        return formatter.string(from: NSNumber(value: value)) ?? "\(value)"
    }
}

/// 在途任务行：provider 胶囊 + 会话名 + 状态与时长，悬停高亮
private struct TaskRow: View {
    let task: ActiveTask
    /// 渲染当下的时间（已运行时长从 active_turn.created_at 起算）
    let now: Date
    let open: () -> Void

    @State private var hovered = false

    var body: some View {
        Button(action: open) {
            HStack(spacing: 8) {
                Text(task.provider)
                    .font(.caption2)
                    .fontWeight(.medium)
                    .foregroundStyle(Palette.accent)
                    .lineLimit(1)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(Capsule().fill(Palette.accentSoft))
                    .frame(maxWidth: 92)
                Text(task.title)
                    .font(.system(size: 13))
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 8)
                HStack(spacing: 4) {
                    if task.waitingHuman {
                        Image(systemName: "pause.fill")
                    }
                    Text("\(task.status) \(Self.elapsedText(task.elapsed(now: now)))")
                        .monospacedDigit()
                }
                .font(.caption)
                .foregroundStyle(task.waitingHuman ? Palette.warn : Color.secondary)
            }
            .padding(.horizontal, 8)
            .frame(height: 40)
            .background(hoverBackground)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering in
            hovered = hovering
            // 行可点击直达会话页，悬停时给手型光标
            if hovering {
                NSCursor.pointingHand.set()
            } else {
                NSCursor.arrow.set()
            }
        }
    }

    private var hoverBackground: Color {
        hovered ? Color.primary.opacity(0.05) : Color.clear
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
    // 预览的中间路径放仓库的 .opencode/tmp（规范要求的临时文件位置）：
    // 按本文件在源码树里的位置向上推到仓库根，预览只在开发环境跑，源树必然存在
    let repoRoot = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent() // Views
        .deletingLastPathComponent() // Stand
        .deletingLastPathComponent() // Sources
        .deletingLastPathComponent() // stand
        .deletingLastPathComponent() // 仓库根
    let previewDir = repoRoot.appendingPathComponent(".opencode/tmp/stand-preview")

    PanelView()
        .environmentObject(StandAppState(
            settingsStore: SettingsStore(fileURL: previewDir.appendingPathComponent("stand.json")),
            supervisor: Supervisor(
                settingsProvider: { .default },
                podiumExecutable: nil,
                batonExecutable: nil,
                dataDirectory: previewDir
            ),
            poller: StatusPoller(settingsProvider: { .default }),
            notifier: Notifier()
        ))
}
