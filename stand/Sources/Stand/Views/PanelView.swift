import StandKit
import SwiftUI

/// 菜单栏面板。
///
/// P2 范围：状态行、打开 Web 控制台、启动 / 停止 / 重启操作、退出。
/// 统计摘要与在途任务在 P3 接入，当前为占位区。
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
            quitButton
        }
        .padding(16)
        .frame(width: 320)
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

    /// 打开 Web 控制台
    private var consoleButton: some View {
        Button("打开 Web 控制台") {
            guard let url = appState.consoleURL else { return }
            NSWorkspace.shared.open(url)
        }
        .disabled(!appState.canOpenConsole)
        .frame(maxWidth: .infinity)
    }

    /// 统计摘要（P3 接入 /api/stats，先给静态占位行）
    private var statsSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("统计摘要")
                .font(.subheadline)
                .foregroundStyle(.secondary)
            HStack {
                Text("会话")
                Spacer()
                Text("—")
            }
            HStack {
                Text("7 天任务")
                Spacer()
                Text("—")
            }
            HStack {
                Text("30 天 token")
                Spacer()
                Text("—")
            }
        }
    }

    /// 在途任务（P3 接入 /api/sessions，先给静态空态文案）
    private var tasksSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("在途任务")
                .font(.subheadline)
                .foregroundStyle(.secondary)
            Text("当前没有在途任务")
                .foregroundStyle(.secondary)
        }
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

    /// 退出：走统一清理链（先停 podium 再退出），与信号处理共用
    private var quitButton: some View {
        Button("退出 Conductor") {
            NSApplication.shared.terminate(nil)
        }
        .frame(maxWidth: .infinity)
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
            )
        ))
}
