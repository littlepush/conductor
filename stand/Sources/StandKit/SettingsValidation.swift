import Foundation


public struct SettingsValidationResult: Equatable {

    public var host: String?

    public var port: String?

    public var credentials: String?

    public var llm: String?

    public var remote: String?

    public init() {}


    public var isValid: Bool {
        host == nil && port == nil && credentials == nil && llm == nil && remote == nil
    }


    public var firstMessage: String? { host ?? port ?? credentials ?? llm ?? remote }
}


public enum SettingsApplyAction: Equatable {

    case saveOnly(message: String)

    case restartManaged

    case keepStopped(message: String)

    case reassess

    case restartNow(message: String)
}


public enum SettingsValidation {



    public static func isLoopback(_ host: String) -> Bool {
        let normalized = host.lowercased()
        return normalized == "localhost" || normalized == "::1" || normalized.hasPrefix("127.")
    }


    public static func hasCredentials(_ settings: StandSettings) -> Bool {
        let basicComplete = (settings.authUser?.isEmpty == false)
            && (settings.authPassword?.isEmpty == false)
        let tokenSet = settings.apiToken?.isEmpty == false
        return basicComplete || tokenSet
    }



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
        result.llm = llmValidationMessage(settings)
        result.remote = remoteValidationMessage(settings)
        return result
    }

    public static func remoteValidationMessage(_ settings: StandSettings) -> String? {
        let text = settings.conductorUrl?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if text.isEmpty {
            return settings.remoteEnabled == true
                ? "Conductor URL is required for remote access"
                : nil
        }
        guard let components = URLComponents(string: text),
              components.scheme?.lowercased() == "https",
              components.host?.isEmpty == false,
              components.user == nil,
              components.password == nil,
              components.query == nil,
              components.fragment == nil,
              components.path.isEmpty || components.path == "/" else {
            return "Conductor URL must be an HTTPS address without a path, query, or user information"
        }
        return nil
    }




    public static func llmValidationMessage(_ settings: StandSettings) -> String? {
        let baseSet = settings.llmBaseUrl?.isEmpty == false
        let modelSet = settings.llmModel?.isEmpty == false
        let keySet = settings.llmApiKey?.isEmpty == false
        guard baseSet || modelSet || keySet else { return nil }
        guard baseSet, modelSet else {
            return "LLM endpoint URL and model must be set together (leave all three empty to disable)"
        }
        let trimmed = settings.llmBaseUrl?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !trimmed.lowercased().hasPrefix("http://") && !trimmed.lowercased().hasPrefix("https://") {
            return "LLM endpoint URL must start with http:// or https://"
        }
        return nil
    }






    public static func unauthenticatedExposureMessage(for settings: StandSettings) -> String? {
        guard !settings.host.isEmpty,
              !isLoopback(settings.host),
              !hasCredentials(settings) else { return nil }
        return "Will listen on \(settings.host) without credentials — everyone on the network can access this podium, including the terminal channel"
    }








    public static func restartRelevantChanged(_ old: StandSettings, _ new: StandSettings) -> Bool {
        old.host != new.host
            || old.port != new.port
            || old.authUser != new.authUser
            || old.authPassword != new.authPassword
            || old.apiToken != new.apiToken
    }


    public static func llmConfigChanged(_ old: StandSettings, _ new: StandSettings) -> Bool {
        old.llmBaseUrl != new.llmBaseUrl
            || old.llmApiKey != new.llmApiKey
            || old.llmModel != new.llmModel
    }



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
