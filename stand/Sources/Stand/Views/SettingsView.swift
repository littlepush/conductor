import StandKit
import SwiftUI

/// 设置窗口的表单状态：字段绑定、与基准值比对得到「有改动」、行内校验。
/// 密码与 token 用空串表示「未配置」——清空输入框即删除凭证。
final class SettingsFormModel: ObservableObject {
    @Published var host: String = ""
    @Published var port: String = ""
    @Published var authUser: String = ""
    @Published var authPassword: String = ""
    @Published var apiToken: String = ""
    @Published var autoStartPodium: Bool = true
    @Published var notifyWaitingHuman: Bool = true

    /// 窗口打开时从 stand.json 读入的基准值；hasChanges 拿当前表单与它比
    private(set) var baseline: StandSettings = .default

    private let store: SettingsStore

    init(store: SettingsStore) {
        self.store = store
        reload()
    }

    /// 放弃改动，重读 stand.json 当前值（「还原」按钮与每次打开窗口时调用）
    func reload() {
        let settings = (try? store.load()) ?? .default
        baseline = settings
        host = settings.host
        port = String(settings.port)
        authUser = settings.authUser ?? ""
        authPassword = settings.authPassword ?? ""
        apiToken = settings.apiToken ?? ""
        autoStartPodium = settings.autoStartPodium
        notifyWaitingHuman = settings.notifyWaitingHuman
    }

    /// 当前表单内容（空串凭证归一为 nil）
    var current: StandSettings {
        StandSettings(
            host: host.trimmingCharacters(in: .whitespaces),
            port: Int(port) ?? 0,
            authUser: authUser.isEmpty ? nil : authUser,
            authPassword: authPassword.isEmpty ? nil : authPassword,
            apiToken: apiToken.isEmpty ? nil : apiToken,
            autoStartPodium: autoStartPodium,
            notifyWaitingHuman: notifyWaitingHuman
        )
    }

    /// 表单是否与 stand.json 有出入
    var hasChanges: Bool { current != baseline }

    /// 保存成功后调用：基准值对齐到当前表单，「应用」按钮随之失效
    func markSaved() {
        baseline = current
    }

    /// 行内校验结果
    var validation: SettingsValidationResult { SettingsValidation.validate(current) }

    /// 校验是否全部通过（「应用」按钮可用的必要条件）
    var isValid: Bool { validation.isValid }
}

/// 独立设置窗口（§4.13）：stand.json 全字段可视化编辑 + 行内校验 + 应用 / 还原。
/// 保存后按字段分层与当前运行状态决定后续动作（重启 / 只保存 / 重新判定端口）。
/// 视觉与面板共用 Palette（UI 迭代计划 §4.5）：区块标题 caption secondary、
/// 「应用」accent tint、校验错误 err 色；布局与交互语义不动。
struct SettingsView: View {
    @EnvironmentObject private var appState: StandAppState
    @ObservedObject private var form: SettingsFormModel

    /// 应用结果回显（§4.13：让用户确认变更已生效）
    @State private var resultMessage: String?
    /// 点了应用、正在等重新判定端口的结果
    @State private var awaitingReassess = false
    /// 点了应用、正在等重启完成的结果
    @State private var awaitingRestart = false

    init(form: SettingsFormModel) {
        _form = ObservedObject(wrappedValue: form)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            formFields
            validationMessageArea
            resultArea
            buttonRow
        }
        .padding(20)
        .frame(width: 460)
        .onReceive(appState.supervisor.$state) { state in
            handleOutcome(state)
        }
    }

    /// stand.json 全部字段：服务（host / port）、凭证（Basic 成对 + API Token）、行为开关。
    /// 密码与 token 用安全输入框，不回显明文。
    /// 区块标题样式与面板一致（caption secondary，UI 迭代计划 §4.5）。
    private var formFields: some View {
        Form {
            Section {
                TextField("监听地址", text: $form.host)
                TextField("端口", text: $form.port)
            } header: {
                sectionHeader("服务")
            }
            Section {
                TextField("Basic 用户名", text: $form.authUser)
                SecureField("Basic 密码", text: $form.authPassword)
                SecureField("API Token", text: $form.apiToken)
            } header: {
                sectionHeader("凭证")
            }
            Section {
                Toggle("应用启动时自动拉起 podium", isOn: $form.autoStartPodium)
                Toggle("等待人工输入时发系统通知", isOn: $form.notifyWaitingHuman)
            } header: {
                sectionHeader("行为")
            }
        }
        .formStyle(.grouped)
    }

    /// 区块标题：与面板区块标题同规格（caption secondary）
    private func sectionHeader(_ title: String) -> some View {
        Text(title)
            .font(.caption)
            .foregroundStyle(.secondary)
    }

    /// 行内校验的第一条错误说明；全部通过时不占位置
    private var validationMessageArea: some View {
        Group {
            if let message = form.validation.firstMessage {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "exclamationmark.triangle.fill")
                    Text(message)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .font(.caption)
                .foregroundStyle(Palette.err)
            }
        }
    }

    /// 应用结果回显
    private var resultArea: some View {
        Group {
            if let resultMessage {
                Text(resultMessage)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var buttonRow: some View {
        HStack {
            Button("还原") {
                form.reload()
                resultMessage = nil
                awaitingReassess = false
                awaitingRestart = false
            }
            .disabled(!form.hasChanges)
            Spacer()
            Button("应用") {
                apply()
            }
            // 主按钮用 accent 强调色，与面板「打开 Web 控制台」同令牌
            .tint(Palette.accent)
            .keyboardShortcut(.defaultAction)
            .disabled(!form.hasChanges || !form.isValid)
        }
    }

    // MARK: - 应用（§4.13 保存语义）

    /// 应用：写入 stand.json（保持 0600 权限）→ 按字段分层与运行状态决定后续动作。
    private func apply() {
        // 重新进入应用：清掉上一轮的结果跟踪，避免上一轮等待中的过期状态迁移覆盖结果区
        awaitingReassess = false
        awaitingRestart = false

        let newSettings = form.current
        let oldSettings = form.baseline
        do {
            try appState.settingsStore.save(newSettings)
        } catch {
            resultMessage = "保存失败：\(error.localizedDescription)"
            return
        }
        // 保存成功：基准值对齐到当前表单，「应用」按钮随之失效
        form.markSaved()

        let decision = SettingsValidation.decideApply(
            old: oldSettings,
            new: newSettings,
            state: appState.supervisor.state
        )
        switch decision {
        case .saveOnly(let message):
            resultMessage = message
        case .keepStopped(let message):
            resultMessage = message
            hintIfPortOccupied(settings: newSettings)
        case .reassess:
            resultMessage = "已保存，正在检测端口…"
            awaitingReassess = true
            appState.supervisor.reassessAfterSettingsChange()
        case .restartNow(let message):
            resultMessage = message
            awaitingRestart = true
            appState.supervisor.restart()
        case .restartManaged:
            resultMessage = "已保存，正在确认在途任务…"
            appState.fetchActiveSessionCount(oldSettings: oldSettings) { activeCount in
                if activeCount > 0 {
                    confirmInterrupt(activeCount: activeCount)
                } else {
                    restartManaged()
                }
            }
        }
    }

    /// 托管运行中：没有（或用户不在意）在途任务时直接按新配置重启
    private func restartManaged() {
        resultMessage = "已保存，正在按新配置重启…"
        awaitingRestart = true
        appState.supervisor.restart()
    }

    /// 有在途任务时先弹中断确认；取消则不重启，配置已保存、下次重启时生效
    private func confirmInterrupt(activeCount: Int) {
        let alert = NSAlert()
        alert.messageText = "重启 podium"
        alert.informativeText = "有 \(activeCount) 个在途任务，重启会中断它们，是否继续？"
        alert.addButton(withTitle: "继续重启")
        alert.addButton(withTitle: "取消")
        if alert.runModal() == .alertFirstButtonReturn {
            restartManaged()
        } else {
            resultMessage = "已保存 · 已取消重启，配置将在下次重启 podium 时生效"
        }
    }

    /// 已停止状态下保存了被占用的端口：仅提示不阻止（§4.13——用户可能打算稍后腾出端口，
    /// 强行阻止反而无法保存）
    private func hintIfPortOccupied(settings: StandSettings) {
        guard settings.isValid else { return }
        DispatchQueue.global().async {
            guard case .foreign = HealthProber().probe(settings.host, settings.port) else { return }
            DispatchQueue.main.async {
                self.resultMessage = "已保存 · 注意：端口 \(settings.port) 已被其他进程占用"
            }
        }
    }

    /// 把 Supervisor 的最新状态翻译成应用结果回显。
    /// 只在「等重新判定结果 / 等重启完成」期间更新，平时不动回显；
    /// 出现预期外的状态迁移时复位标志，防止残留标志被后续过期状态覆盖结果区。
    private func handleOutcome(_ state: SupervisorState) {
        if awaitingReassess {
            switch state {
            case .observing(let version):
                resultMessage = "已保存 · 检测到外部 podium \(version)，继续只观察"
                awaitingReassess = false
            case .error(let message):
                resultMessage = "已保存 · \(message)"
                awaitingReassess = false
            case .stopped:
                resultMessage = "已保存 · 端口空闲，可在面板手动启动 podium"
                awaitingReassess = false
            default:
                awaitingReassess = false
            }
        }
        if awaitingRestart {
            switch state {
            case .running:
                resultMessage = "已重启 · 运行中"
                awaitingRestart = false
            case .observing(let version):
                resultMessage = "已保存 · 检测到外部 podium \(version)，继续只观察"
                awaitingRestart = false
            case .error(let message):
                resultMessage = "已保存 · \(message)"
                awaitingRestart = false
            case .stopped, .starting:
                break // 重启过程的中间状态，继续等最终结果
            default:
                awaitingRestart = false
            }
        }
    }
}
