import Foundation

/// stand.json 里的应用配置。字段名与文件里的键一一对应（snake_case）。
public struct StandSettings: Codable, Equatable {
    /// 监听地址，默认只监听回环地址
    public var host: String
    /// 监听端口
    public var port: Int
    /// Basic 鉴权用户名（可空）
    public var authUser: String?
    /// Basic 鉴权密码（可空）
    public var authPassword: String?
    /// API Token（可空）
    public var apiToken: String?
    /// 应用启动时是否自动拉起 podium
    public var autoStartPodium: Bool
    /// 有任务等待人工输入时是否发系统通知
    public var notifyWaitingHuman: Bool
    /// 自建 LLM 端点地址（给新会话生成简短标题用；空 = 关闭标题生成）
    public var llmBaseUrl: String?
    /// 自建 LLM 端点的 API Key（空 = 端点不需要鉴权）
    public var llmApiKey: String?
    /// 自建 LLM 端点使用的模型名
    public var llmModel: String?
    /// 用户在系统设置里移除登录项后置位（应用检测到「上次生效这次消失」时写入），
    /// 此后应用不再注册开机自启，尊重用户选择
    public var loginItemUserDisabled: Bool
    /// 上次启动结束时登录项是否生效中（nil = 无记忆，老配置升级时无法判断）。
    /// 与 loginItemUserDisabled 一起支撑登录项同步决策，见 LoginItemSync
    public var loginItemWasEnabled: Bool?

    public init(
        host: String = "127.0.0.1",
        port: Int = 4099,
        authUser: String? = nil,
        authPassword: String? = nil,
        apiToken: String? = nil,
        autoStartPodium: Bool = true,
        notifyWaitingHuman: Bool = true,
        llmBaseUrl: String? = nil,
        llmApiKey: String? = nil,
        llmModel: String? = nil,
        loginItemUserDisabled: Bool = false,
        loginItemWasEnabled: Bool? = nil
    ) {
        self.host = host
        self.port = port
        self.authUser = authUser
        self.authPassword = authPassword
        self.apiToken = apiToken
        self.autoStartPodium = autoStartPodium
        self.notifyWaitingHuman = notifyWaitingHuman
        self.llmBaseUrl = llmBaseUrl
        self.llmApiKey = llmApiKey
        self.llmModel = llmModel
        self.loginItemUserDisabled = loginItemUserDisabled
        self.loginItemWasEnabled = loginItemWasEnabled
    }

    enum CodingKeys: String, CodingKey {
        case host, port
        case authUser = "auth_user"
        case authPassword = "auth_password"
        case apiToken = "api_token"
        case autoStartPodium = "auto_start_podium"
        case notifyWaitingHuman = "notify_waiting_human"
        case llmBaseUrl = "llm_base_url"
        case llmApiKey = "llm_api_key"
        case llmModel = "llm_model"
        case loginItemUserDisabled = "login_item_user_disabled"
        case loginItemWasEnabled = "login_item_was_enabled"
    }

    /// 手工编辑的文件可能缺字段：缺了的键用默认值补上，整体损坏才交给上层处理
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let defaults = StandSettings()
        host = try container.decodeIfPresent(String.self, forKey: .host) ?? defaults.host
        port = try container.decodeIfPresent(Int.self, forKey: .port) ?? defaults.port
        authUser = try container.decodeIfPresent(String.self, forKey: .authUser)
        authPassword = try container.decodeIfPresent(String.self, forKey: .authPassword)
        apiToken = try container.decodeIfPresent(String.self, forKey: .apiToken)
        autoStartPodium = try container.decodeIfPresent(Bool.self, forKey: .autoStartPodium) ?? defaults.autoStartPodium
        notifyWaitingHuman = try container.decodeIfPresent(Bool.self, forKey: .notifyWaitingHuman) ?? defaults.notifyWaitingHuman
        llmBaseUrl = try container.decodeIfPresent(String.self, forKey: .llmBaseUrl)
        llmApiKey = try container.decodeIfPresent(String.self, forKey: .llmApiKey)
        llmModel = try container.decodeIfPresent(String.self, forKey: .llmModel)
        loginItemUserDisabled = try container.decodeIfPresent(Bool.self, forKey: .loginItemUserDisabled) ?? defaults.loginItemUserDisabled
        loginItemWasEnabled = try container.decodeIfPresent(Bool.self, forKey: .loginItemWasEnabled)
    }

    /// 端口合法范围 1–65535，host 不能为空
    public var isValid: Bool {
        !host.isEmpty && (1...65535).contains(port)
    }
}

/// stand.json 的读写。文件位于数据目录（$HOME/.conductor/podium/stand.json），
/// 人可以手工编辑，所以读取要容忍缺字段，写权限固定 0600（凭证只存在这里和子进程环境）。
public struct SettingsStore {
    public let fileURL: URL

    public init(fileURL: URL) {
        self.fileURL = fileURL
    }

    /// 读配置：文件不存在返回默认值；JSON 整体损坏时把原文件改名留底再返回默认值。
    public func load() throws -> StandSettings {
        guard let data = try? Data(contentsOf: fileURL) else {
            return .default
        }
        do {
            return try JSONDecoder().decode(StandSettings.self, from: data)
        } catch {
            let backupURL = fileURL.appendingPathExtension("corrupt-\(Self.timestamp())")
            try? FileManager.default.moveItem(at: fileURL, to: backupURL)
            return .default
        }
    }

    /// 写配置：先写同目录临时文件再原子替换，避免中途断电留下半个文件；权限固定 0600。
    public func save(_ settings: StandSettings) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        var data = try encoder.encode(settings)
        data.append(0x0A) // 文件末尾带换行，命令行里查看更顺眼

        let directory = fileURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let tempURL = directory.appendingPathComponent(".\(fileURL.lastPathComponent).tmp-\(ProcessInfo.processInfo.processIdentifier)")
        try data.write(to: tempURL, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tempURL.path)
        if FileManager.default.fileExists(atPath: fileURL.path) {
            _ = try FileManager.default.replaceItemAt(fileURL, withItemAt: tempURL)
        } else {
            // 目标不存在时 replaceItemAt 会抛错，首次保存（全新数据目录）因此静默失败；
            // 目标缺失时直接把临时文件移过去，效果同样是完整替换
            try FileManager.default.moveItem(at: tempURL, to: fileURL)
        }
    }

    /// 文件是否存在（应用首次启动时据此决定是否生成默认配置）
    public var exists: Bool {
        FileManager.default.fileExists(atPath: fileURL.path)
    }

    private static func timestamp() -> String {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        return formatter.string(from: Date())
    }
}

public extension StandSettings {
    static let `default` = StandSettings()
}
