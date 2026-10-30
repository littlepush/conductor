import SwiftUI

/// 菜单栏面板。
///
/// P1 阶段全部是静态布局：状态行、打开 Web 控制台（占位）、统计摘要（占位）、
/// 在途任务（占位）、退出。数据接入在 P2/P3 完成。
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
            quitButton
        }
        .padding(16)
        .frame(width: 300)
    }

    /// 状态行：三态图标 + 文字
    private var statusSection: some View {
        HStack(spacing: 8) {
            Image(systemName: appState.status.iconName)
                .foregroundStyle(.secondary)
            Text(appState.status.label)
                .font(.headline)
            Spacer()
        }
    }

    /// 打开 Web 控制台（P1 为占位按钮：podium 尚未内嵌，按钮先置灰）
    private var consoleButton: some View {
        Button("打开 Web 控制台") {
            // P2 接入：按凭证状态构建 URL 并用 NSWorkspace 打开
        }
        .disabled(true)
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

    /// 退出：走 AppKit 终止流程，P1 没有子进程需要清理
    private var quitButton: some View {
        Button("退出 Conductor") {
            NSApplication.shared.terminate(nil)
        }
        .frame(maxWidth: .infinity)
    }
}

#Preview {
    PanelView()
        .environmentObject(StandAppState())
}
