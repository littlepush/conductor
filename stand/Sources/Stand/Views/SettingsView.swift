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
    @Published var llmBaseUrl: String = ""
    @Published var llmApiKey: String = ""
    @Published var llmModel: String = ""
    /// conductor 远程配置（api.md 账号状态本机接口）：地址 + 启用开关。
    /// 真实来源是 podium 本身（PUT /api/conductor/remote），stand 只做表单；
    /// 基准值来自 GET /api/conductor/account，podium 不在线时保持禁用。
    @Published var conductorUrl: String = ""
    @Published var remoteEnabled: Bool = false
    @Published private(set) var remoteAvailable: Bool = false
    private(set) var remoteBaseline: (enabled: Bool, url: String) = (false, "")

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
        llmBaseUrl = settings.llmBaseUrl ?? ""
        llmApiKey = settings.llmApiKey ?? ""
        llmModel = settings.llmModel ?? ""
        // 远程配置回到 podium 上报的基准值
        conductorUrl = remoteBaseline.url
        remoteEnabled = remoteBaseline.enabled
    }

    /// 用最新的账号快照刷新远程区块的基准值（podium 的值才是权威）。
    /// 用户正在编辑时（有未应用的改动）不覆盖输入内容。
    func reloadRemote(with account: ConductorAccountSnapshot) {
        remoteAvailable = true
        let url = account.conductorUrl ?? ""
        let hadChanges = hasRemoteChanges
        remoteBaseline = (enabled: account.remoteEnabled, url: url)
        if !hadChanges {
            conductorUrl = url
            remoteEnabled = account.remoteEnabled
        }
    }

    /// 远程配置相对 podium 基准是否有改动
    var hasRemoteChanges: Bool {
        remoteAvailable
            && (remoteEnabled != remoteBaseline.enabled
                || conductorUrl.trimmingCharacters(in: .whitespaces) != remoteBaseline.url)
    }

    /// 远程配置已写回 podium 后调用：基准值对齐到刚保存的内容
    func markRemoteSaved(enabled: Bool, url: String) {
        remoteBaseline = (enabled: enabled, url: url.trimmingCharacters(in: .whitespaces))
    }

    /// podium 取不到账号状态（离线 / 401）：远程区块回到禁用态，
    /// 不再以过期的基准值支撑编辑（状态快照失效即视为不可配置）
    func markRemoteUnavailable() {
        remoteAvailable = false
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
            notifyWaitingHuman: notifyWaitingHuman,
            llmBaseUrl: llmBaseUrl.isEmpty ? nil : llmBaseUrl,
            llmApiKey: llmApiKey.isEmpty ? nil : llmApiKey,
            llmModel: llmModel.isEmpty ? nil : llmModel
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
/// 视觉用 Palette 令牌（UI 迭代计划 §4.5）：区块标题 caption secondary、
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
    /// 远程配置的 PUT 在途（podium 校验需要一次回包）；在途期间 Apply 置灰，
    /// 防止同一份改动重复提交，结果回包后再恢复 / 对齐基准值
    @State private var awaitingRemoteSave = false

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

    /// stand.json 全部字段：服务（host / port）、凭证（Basic 成对 + API Token）、
    /// 行为开关、LLM 会话标题（URL / Key / Model）。
    /// 密码与 token 用安全输入框，不回显明文。
    /// 区块标题：caption secondary（UI 迭代计划 §4.5）
    ///
    /// 高度语义（2026-11-06 设置窗口超高回归）：窗口高度按屏幕可用高度收敛
    /// （SettingsWindowMetrics），表单内容超过窗口时在这里的滚动区内滚动，
    /// 校验文案与按钮行在滚动区外、始终可见可点；Form 的 fixedSize 保留
    /// 「按内容真实高度撑开窗口」的原行为——屏幕装得下时窗口正好装下全部表单，
    /// 不出现滚动条。
    private var formFields: some View {
        ScrollView {
            Form {
                Section {
                    TextField("Host", text: $form.host)
                    TextField("Port", text: $form.port)
                } header: {
                    sectionHeader("Service")
                } footer: {
                    // 非回环地址 + 无凭证的暴露风险告知（§3.10）：只提示不阻断，
                    // 「应用」照常可用；配置任一凭证后这行消失
                    if let message = exposureWarning {
                        Text(message)
                    }
                }
                Section {
                    TextField("Basic Auth Username", text: $form.authUser)
                    SecureField("Basic Auth Password", text: $form.authPassword)
                    SecureField("API Token", text: $form.apiToken)
                } header: {
                    sectionHeader("Credentials")
                }
                Section {
                    TextField("Endpoint URL", text: $form.llmBaseUrl)
                    SecureField("API Key", text: $form.llmApiKey)
                    TextField("Model", text: $form.llmModel)
                } header: {
                    sectionHeader("Session Title LLM")
                } footer: {
                    // 语义：podium 给每个新建会话用这个端点生成简短标题；留空 = 保持
                    // 首条消息截断的标题。配置写进 podium 的 llm.json，podium 每次
                    // 创建会话时重新读取，所以保存即对下一个新会话生效、不需要重启。
                    Text("Generates short titles for newly created sessions; leave empty to keep truncated first-prompt titles. Applies to the next session without restarting podium.")
                }
                Section {
                    Toggle("Start podium when Conductor launches", isOn: $form.autoStartPodium)
                    Toggle("Notify when a turn waits for input", isOn: $form.notifyWaitingHuman)
                } header: {
                    sectionHeader("Behavior")
                }
                conductorSection
            }
            .formStyle(.grouped)
            .fixedSize(horizontal: false, vertical: true)
        }
        .onReceive(appState.$conductorAccount) { account in
            if let account {
                form.reloadRemote(with: account)
            } else {
                // 取不到快照（podium 离线 / 401）：远程区块回到禁用态，
                // 不用过期的基准值支撑编辑
                form.markRemoteUnavailable()
            }
        }
    }

    /// conductor 远程区块（§8）：启用远程连接是独立设置项，默认关闭；
    /// 登录成功不自动启用。地址与开关经 PUT /api/conductor/remote 写回 podium，
    /// podium 不在线时整个区块禁用并说明原因。
    @ViewBuilder
    private var conductorSection: some View {
        Section {
            TextField("Conductor URL (https)", text: $form.conductorUrl)
                .disabled(!form.remoteAvailable)
            Toggle("Connect to Conductor (remote access)", isOn: $form.remoteEnabled)
                .disabled(!form.remoteAvailable)
        } header: {
            sectionHeader("Conductor Remote Access")
        } footer: {
            if !form.remoteAvailable {
                Text("podium is not reachable; start it first to edit the remote settings.")
            } else {
                Text("Remote access lets the conductor site and the iOS app reach this podium with the same account. Signing in alone does not enable the connection.")
            }
        }
    }

    /// 非回环地址 + 未配置任一凭证时的提示行文案（§3.10，纯函数在 StandKit 便于测试）；
    /// nil = 不需要提示（回环地址或已配置凭证）
    private var exposureWarning: String? {
        SettingsValidation.unauthenticatedExposureMessage(for: form.current)
    }

    /// 区块标题：caption secondary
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
            Button("Revert") {
                form.reload()
                resultMessage = nil
                awaitingReassess = false
                awaitingRestart = false
            }
            .disabled(awaitingRemoteSave || (!form.hasChanges && !form.hasRemoteChanges))
            Spacer()
            Button("Apply") {
                apply()
            }
            // 主按钮用 accent 强调色（Palette 令牌）
            .tint(Palette.accent)
            .keyboardShortcut(.defaultAction)
            .disabled(
                awaitingRemoteSave || (!form.hasChanges && !form.hasRemoteChanges) || !form.isValid
            )
        }
    }

    // MARK: - 应用（§4.13 保存语义）

    /// 应用：写入 stand.json（保持 0600 权限）→ 按字段分层与运行状态决定后续动作。
    /// 远程配置有改动时另走 PUT /api/conductor/remote（podium 侧校验、立即生效、不重启）。
    private func apply() {
        // 重新进入应用：清掉上一轮的结果跟踪，避免上一轮等待中的过期状态迁移覆盖结果区
        awaitingReassess = false
        awaitingRestart = false

        let newSettings = form.current
        let oldSettings = form.baseline
        do {
            try appState.settingsStore.save(newSettings)
        } catch {
            resultMessage = "Save failed: \(error.localizedDescription)"
            return
        }
        // 保存成功：基准值对齐到当前表单，「应用」按钮随之失效
        form.markSaved()

        // 远程配置：podium 校验 HTTPS 地址并立即接通 / 断开隧道；失败回显原因。
        // 基准值只在 PUT 成功后对齐——podium 拒绝时表单保持「有改动」，
        // Apply 仍然可点，用户能修正后重试（§4.13 的保存语义对 podium 同样成立）。
        if form.hasRemoteChanges {
            let enabled = form.remoteEnabled
            let url = form.conductorUrl.trimmingCharacters(in: .whitespaces)
            awaitingRemoteSave = true
            appState.applyConductorRemoteSettings(remoteEnabled: enabled, conductorUrl: url) { error in
                self.awaitingRemoteSave = false
                if let error {
                    self.resultMessage = "Remote settings rejected: \(error)"
                } else {
                    self.form.markRemoteSaved(enabled: enabled, url: url)
                    if self.resultMessage == nil || self.resultMessage?.isEmpty == true {
                        self.resultMessage = "Remote settings saved"
                    }
                }
            }
        }

        // LLM 标题配置：LLM 字段有变时同步重写 podium 的 llm.json（podium 每次
        // 创建会话时重新读取，保存即对下一个新会话生效，不重启；字段全空 = 删除
        // 文件关闭生成）。写失败不阻断本次应用：stand.json 已保存，只把原因回显。
        var llmWriteError: String?
        if SettingsValidation.llmConfigChanged(oldSettings, newSettings) {
            do {
                try appState.llmConfigFile.write(
                    baseURL: newSettings.llmBaseUrl,
                    apiKey: newSettings.llmApiKey,
                    model: newSettings.llmModel
                )
            } catch {
                llmWriteError = error.localizedDescription
            }
        }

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
            resultMessage = "Saved — checking port…"
            awaitingReassess = true
            appState.supervisor.reassessAfterSettingsChange()
        case .restartNow(let message):
            resultMessage = message
            awaitingRestart = true
            appState.supervisor.restart()
        case .restartManaged:
            resultMessage = "Saved — checking active turns…"
            appState.fetchActiveSessionCount(oldSettings: oldSettings) { activeCount in
                if activeCount > 0 {
                    confirmInterrupt(activeCount: activeCount)
                } else {
                    restartManaged()
                }
            }
        }
        // llm.json 写失败时把原因追加进回显（同步分支已设置过 resultMessage）
        if let llmWriteError {
            resultMessage = (resultMessage.map { $0 + " — " } ?? "Saved — ")
                + "llm.json update failed: \(llmWriteError)"
        }
    }

    /// 托管运行中：没有（或用户不在意）在途任务时直接按新配置重启
    private func restartManaged() {
        resultMessage = "Saved — restarting with new settings…"
        awaitingRestart = true
        appState.supervisor.restart()
    }

    /// 有在途任务时先弹中断确认；取消则不重启，配置已保存、下次重启时生效
    private func confirmInterrupt(activeCount: Int) {
        let alert = NSAlert()
        alert.messageText = "Restart podium"
        alert.informativeText = "\(activeCount) active turn(s) will be interrupted. Apply anyway?"
        alert.addButton(withTitle: "Apply")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn {
            restartManaged()
        } else {
            resultMessage = "Saved — restart cancelled; changes take effect on the next restart"
        }
    }

    /// 已停止状态下保存了被占用的端口：仅提示不阻止（§4.13——用户可能打算稍后腾出端口，
    /// 强行阻止反而无法保存）
    private func hintIfPortOccupied(settings: StandSettings) {
        guard settings.isValid else { return }
        DispatchQueue.global().async {
            guard case .foreign = HealthProber().probe(settings.host, settings.port) else { return }
            DispatchQueue.main.async {
                self.resultMessage = "Saved — note: port \(settings.port) appears to be in use"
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
                resultMessage = "Saved — detected external podium \(version); continuing to observe"
                awaitingReassess = false
            case .error(let message):
                resultMessage = "Saved — \(message)"
                awaitingReassess = false
            case .stopped:
                resultMessage = "Saved — port is free; start podium from the Operator submenu"
                awaitingReassess = false
            default:
                awaitingReassess = false
            }
        }
        if awaitingRestart {
            switch state {
            case .running:
                resultMessage = "Restarted — running"
                awaitingRestart = false
            case .observing(let version):
                resultMessage = "Saved — detected external podium \(version); continuing to observe"
                awaitingRestart = false
            case .error(let message):
                resultMessage = "Saved — \(message)"
                awaitingRestart = false
            case .stopped, .starting:
                break // 重启过程的中间状态，继续等最终结果
            default:
                awaitingRestart = false
            }
        }
    }
}
