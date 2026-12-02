import Foundation


public struct StandSettings: Codable, Equatable {

    public var host: String

    public var port: Int

    public var authUser: String?

    public var authPassword: String?

    public var apiToken: String?

    public var autoStartPodium: Bool

    public var notifyWaitingHuman: Bool

    public var llmBaseUrl: String?

    public var llmApiKey: String?

    public var llmModel: String?

    public var remoteEnabled: Bool

    public var conductorUrl: String?


    public var loginItemUserDisabled: Bool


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
        remoteEnabled: Bool = false,
        conductorUrl: String? = nil,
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
        self.remoteEnabled = remoteEnabled
        self.conductorUrl = conductorUrl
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
        case remoteEnabled = "remote_enabled"
        case conductorUrl = "conductor_url"
        case loginItemUserDisabled = "login_item_user_disabled"
        case loginItemWasEnabled = "login_item_was_enabled"
    }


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
        remoteEnabled = try container.decodeIfPresent(Bool.self, forKey: .remoteEnabled) ?? defaults.remoteEnabled
        conductorUrl = try container.decodeIfPresent(String.self, forKey: .conductorUrl)
        loginItemUserDisabled = try container.decodeIfPresent(Bool.self, forKey: .loginItemUserDisabled) ?? defaults.loginItemUserDisabled
        loginItemWasEnabled = try container.decodeIfPresent(Bool.self, forKey: .loginItemWasEnabled)
    }


    public var isValid: Bool {
        !host.isEmpty && (1...65535).contains(port)
    }
}



public struct SettingsStore {
    public let fileURL: URL

    public init(fileURL: URL) {
        self.fileURL = fileURL
    }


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


    public func save(_ settings: StandSettings) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        var data = try encoder.encode(settings)
        data.append(0x0A)

        let directory = fileURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let tempURL = directory.appendingPathComponent(".\(fileURL.lastPathComponent).tmp-\(ProcessInfo.processInfo.processIdentifier)")
        try data.write(to: tempURL, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tempURL.path)
        if FileManager.default.fileExists(atPath: fileURL.path) {
            _ = try FileManager.default.replaceItemAt(fileURL, withItemAt: tempURL)
        } else {


            try FileManager.default.moveItem(at: tempURL, to: fileURL)
        }
    }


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
