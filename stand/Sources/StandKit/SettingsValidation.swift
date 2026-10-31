import Foundation

/// 设置窗口的行内校验结果：每个分组一条错误说明（nil = 通过）。
public struct SettingsValidationResult: Equatable {
    /// 监听地址的问题（空地址）
    public var host: String?
    /// 端口的问题（超出 1–65535）
    public var port: String?
    /// 凭证的问题（Basic 用户名与密码没有成对填写）
    public var credentials: String?

    public init() {}

    /// 全部通过
    public var isValid: Bool { host == nil && port == nil && credentials == nil }

    /// 第一条错误说明，表单下方统一展示用
    public var firstMessage: String? { host ?? port ?? credentials }
}

/// 设置窗口保存后的处理动作（§4.13 按运行状态分别处理）。
public enum SettingsApplyAction: Equatable {
    /// 只改了行为开关：保存即生效，不重启
    case saveOnly(message: String)
    /// 托管运行中（或正在启动）：按新配置重启；重启前先查在途任务数，大于 0 时要用户确认
    case restartManaged
    /// 已停止：只保存，不自动启动
    case keepStopped(message: String)
    /// 只观察 / 错误状态：对新的 host / port 重新执行端口判定，不自动启动
    case reassess
    /// 崩溃退避等待中：取消排队的重启，立即按新配置重启
    case restartNow(message: String)
}

/// 设置窗口的校验与保存决策（设计文档 §4.13），纯逻辑便于单元测试。
public enum SettingsValidation {

    /// 回环地址判定：localhost、127.x.x.x、::1。
    /// 只做地址形态判断，是否允许监听不由它决定（§3.10：非回环地址不再强制凭证）。
    public static func isLoopback(_ host: String) -> Bool {
        let normalized = host.lowercased()
        return normalized == "localhost" || normalized == "::1" || normalized.hasPrefix("127.")
    }

    /// 是否已配置任一可用凭证：Basic 用户名与密码成对算有效，或 API Token 非空。
    public static func hasCredentials(_ settings: StandSettings) -> Bool {
        let basicComplete = (settings.authUser?.isEmpty == false)
            && (settings.authPassword?.isEmpty == false)
        let tokenSet = settings.apiToken?.isEmpty == false
        return basicComplete || tokenSet
    }

    /// 行内校验（§4.13 表单字段与校验表）：阻断性错误只剩端口范围与 Basic 成对两类
    /// （§3.10：非回环地址不再强制凭证，改为设置窗口里的不阻断提示行）。
    public static func validate(_ settings: StandSettings) -> SettingsValidationResult {
        var result = SettingsValidationResult()
        if settings.host.isEmpty {
            result.host = "Host must not be empty"
        }
        if !(1...65535).contains(settings.port) {
            result.port = "Port must be 1–65535"
        }
        let userSet = settings.authUser?.isEmpty == false
        let passwordSet = settings.authPassword?.isEmpty == false
        if userSet != passwordSet {
            result.credentials = "Username and password must be set together"
        }
        return result
    }

    /// 非回环地址 + 未配置任一凭证时的提示行文案（§3.10 告知不阻断）：
    /// 让用户知道局域网内谁都能访问这个 podium（含 /ws/terminal 无鉴权命令执行），
    /// 但允许照样保存生效；配置任一凭证（Basic 成对或 API Token）后提示行消失。
    /// 文案用将来时（Will listen）：表单编辑未保存时 podium 还在听旧地址，
    /// 提示的是「应用后将要」生效的暴露面。返回 nil = 不需要提示（host 为空、回环地址或已配置凭证）。
    public static func unauthenticatedExposureMessage(for settings: StandSettings) -> String? {
        guard !settings.host.isEmpty,
              !isLoopback(settings.host),
              !hasCredentials(settings) else { return nil }
        return "Will listen on \(settings.host) without credentials — everyone on the network can access this podium, including the terminal channel"
    }

    /// 重启生效字段（host / port / 三类凭证）是否有变化（§4.13 字段分层）：
    /// 这些字段改变 podium 子进程的注入环境，必须重启才能生效；
    /// 行为开关（auto_start_podium / notify_waiting_human）只影响 stand 自身，
    /// 保存即生效，不重启。
    public static func restartRelevantChanged(_ old: StandSettings, _ new: StandSettings) -> Bool {
        old.host != new.host
            || old.port != new.port
            || old.authUser != new.authUser
            || old.authPassword != new.authPassword
            || old.apiToken != new.apiToken
    }

    /// 保存后的处理决策（§4.13 按运行状态分别处理表）：按「字段是否有重启生效的变更」
    /// 与当前托管状态决定下一步动作。窗口只负责执行动作本身，决策在这里便于测试。
    public static func decideApply(
        old: StandSettings,
        new: StandSettings,
        state: SupervisorState
    ) -> SettingsApplyAction {
        guard restartRelevantChanged(old, new) else {
            return .saveOnly(message: "Saved")
        }
        switch state {
        case .running, .starting:
            return .restartManaged
        case .stopped:
            return .keepStopped(message: "Saved — podium is stopped")
        case .observing, .error:
            return .reassess
        case .restartPending:
            return .restartNow(message: "Saved — restarting with new settings…")
        }
    }
}
