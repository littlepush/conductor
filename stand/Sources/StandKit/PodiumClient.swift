import Foundation





public struct StatsSnapshot: Decodable, Equatable {

    public struct TurnWindow: Decodable, Equatable {
        public let count: Int
        public let deltaPct: Double?

        enum CodingKeys: String, CodingKey {
            case count
            case deltaPct = "delta_pct"
        }
    }


    public struct Tokens: Decodable, Equatable {
        public let input: Int
        public let output: Int
        public let total: Int
        public let available: Bool
    }


    public struct Sessions: Decodable, Equatable {
        public let total: Int
        public let active: Int
        public let waiting: Int
    }

    public let turns: TurnWindow


    public let tokens: Tokens
    public let sessions: Sessions

    enum CodingKeys: String, CodingKey {
        case turns
        case tokens
        case sessions
    }
}



public struct TurnDetail: Decodable, Equatable {
    public let turnId: String
    public let status: String
    public let waitKind: String?

    enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case status
        case waitKind = "wait_kind"
    }
}



public struct SessionListItem: Decodable, Equatable {
    public let sessionId: String
    public let title: String?
    public let defaultProvider: String?

    public let activeTurn: ActiveTurnSnapshot?

    enum CodingKeys: String, CodingKey {
        case sessionId = "session_id"
        case title
        case defaultProvider = "default_provider"
        case activeTurn = "active_turn"
    }
}


public struct ActiveTurnSnapshot: Decodable, Equatable {
    public let turnId: String
    /// pending / running
    public let status: String
    public let provider: String?

    public let createdAt: String

    public let waitKind: String?

    enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case status
        case provider
        case createdAt = "created_at"
        case waitKind = "wait_kind"
    }
}


public struct ActiveTask: Equatable, Identifiable {

    public var id: String { sessionId }
    public let sessionId: String

    public let turnId: String

    public let title: String
    public let provider: String

    public let status: String

    public let startedAt: Date


    public let waitingHuman: Bool


    public func elapsed(now: Date) -> TimeInterval {
        max(0, now.timeIntervalSince(startedAt))
    }


    public func withWaitingHuman(_ waiting: Bool) -> ActiveTask {
        ActiveTask(
            sessionId: sessionId,
            turnId: turnId,
            title: title,
            provider: provider,
            status: status,
            startedAt: startedAt,
            waitingHuman: waiting
        )
    }
}



public func makeActiveTasks(_ items: [SessionListItem], now: Date = Date()) -> [ActiveTask] {
    items.compactMap { item in
        guard let turn = item.activeTurn,
              let startedAt = ISO8601.parse(turn.createdAt) else {
            return nil
        }
        let fallbackTitle = String(item.sessionId.prefix(8))
        return ActiveTask(
            sessionId: item.sessionId,
            turnId: turn.turnId,
            title: (item.title?.isEmpty == false) ? item.title! : fallbackTitle,
            provider: turn.provider ?? item.defaultProvider ?? "—",
            status: turn.status,
            startedAt: startedAt,
            waitingHuman: turn.waitKind != nil
        )
    }
}



public struct WaitingHumanTracker: Equatable {

    public private(set) var lastWaitingCount: Int = 0

    public init() {}


    public mutating func update(waitingCount: Int) -> Bool {
        let risingEdge = lastWaitingCount == 0 && waitingCount > 0
        lastWaitingCount = waitingCount
        return risingEdge
    }


    public mutating func reset() {
        lastWaitingCount = 0
    }
}



public enum ConductorAccountStatus: String, Decodable, Equatable {
    case signedOut = "signed_out"
    case signingIn = "signing_in"
    case signedIn = "signed_in"
    case expired
}



public enum ConductorConnectionStatus: String, Decodable, Equatable {
    case disabled
    case loginRequired = "login_required"
    case disconnected
    case connected
}



public struct ConductorAccountSnapshot: Decodable, Equatable {
    public let remoteEnabled: Bool
    public let conductorUrl: String?
    public let accountEmail: String?
    public let serviceId: String?
    public let accountStatus: ConductorAccountStatus
    public let connectionStatus: ConductorConnectionStatus

    enum CodingKeys: String, CodingKey {
        case remoteEnabled = "remote_enabled"
        case conductorUrl = "conductor_url"
        case accountEmail = "account_email"
        case serviceId = "service_id"
        case accountStatus = "account_status"
        case connectionStatus = "connection_status"
    }
}



public struct LoginStart: Decodable, Equatable {
    public let verificationUrl: String
    public let userCode: String
    public let expiresAt: String

    public init(verificationUrl: String, userCode: String, expiresAt: String) {
        self.verificationUrl = verificationUrl
        self.userCode = userCode
        self.expiresAt = expiresAt
    }

    enum CodingKeys: String, CodingKey {
        case verificationUrl = "verification_url"
        case userCode = "user_code"
        case expiresAt = "expires_at"
    }
}




public struct PodiumClient {
    public enum Error: Swift.Error, Equatable {

        case unreachable

        case unauthorized

        case badResponse
    }



    public enum CommandError: Swift.Error, Equatable {
        case unreachable
        case unauthorized

        case denied(String)
    }



    public var fetch: (URL, [String: String]) -> (status: Int, data: Data)?



    public var send: (String, URL, [String: String], Data?) -> (status: Int, data: Data)?

    public init(
        fetch: @escaping (URL, [String: String]) -> (status: Int, data: Data)? = PodiumClient.defaultFetch,
        send: @escaping (String, URL, [String: String], Data?) -> (status: Int, data: Data)? = PodiumClient.defaultSend
    ) {
        self.fetch = fetch
        self.send = send
    }



    public static func authorizationHeader(settings: StandSettings) -> String? {
        if let token = settings.apiToken, !token.isEmpty {
            return "Bearer \(token)"
        }
        if let user = settings.authUser, let password = settings.authPassword,
           !user.isEmpty, !password.isEmpty {
            return "Basic \(Data("\(user):\(password)".utf8).base64EncodedString())"
        }
        return nil
    }



    public func fetchStats(host: String, port: Int, settings: StandSettings) -> Result<StatsSnapshot, Error> {
        guard let url = Self.apiURL(host: host, port: port, path: "/api/stats", query: "daily_days=7") else {
            return .failure(.unreachable)
        }
        return Self.decoded(from: get(url, settings: settings)) { data in
            try JSONDecoder().decode(StatsSnapshot.self, from: data)
        }
    }



    public func fetchSessions(
        host: String,
        port: Int,
        settings: StandSettings,
        limit: Int = 1000
    ) -> Result<[SessionListItem], PodiumClient.Error> {
        guard let url = Self.apiURL(host: host, port: port, path: "/api/sessions", query: "limit=\(limit)") else {
            return .failure(.unreachable)
        }
        return Self.decoded(from: get(url, settings: settings)) { data in
            let paged = try JSONDecoder().decode(Paged<SessionListItem>.self, from: data)
            return paged.items
        }
    }



    public func fetchTurnDetail(
        host: String,
        port: Int,
        settings: StandSettings,
        sessionID: String,
        turnID: String
    ) -> Result<TurnDetail, PodiumClient.Error> {
        guard let url = Self.apiURL(
            host: host,
            port: port,
            path: "/api/sessions/\(sessionID)/turns/\(turnID)"
        ) else {
            return .failure(.unreachable)
        }
        return Self.decoded(from: get(url, settings: settings)) { data in
            try JSONDecoder().decode(TurnDetail.self, from: data)
        }
    }




    public func fetchAccount(
        host: String,
        port: Int,
        settings: StandSettings
    ) -> Result<ConductorAccountSnapshot, PodiumClient.Error> {
        guard let url = Self.apiURL(host: host, port: port, path: "/api/conductor/account") else {
            return .failure(.unreachable)
        }
        return Self.decoded(from: get(url, settings: settings)) { data in
            try JSONDecoder().decode(ConductorAccountSnapshot.self, from: data)
        }
    }



    public func applyRemoteSettings(
        host: String,
        port: Int,
        settings: StandSettings,
        remoteEnabled: Bool,
        conductorUrl: String,
        deviceName: String? = nil,
        completeSettings: StandSettings? = nil
    ) -> Result<ConductorAccountSnapshot, PodiumClient.CommandError> {
        guard let url = Self.apiURL(host: host, port: port, path: "/api/conductor/remote") else {
            return .failure(.unreachable)
        }
        var payload: [String: Any] = ["remote_enabled": remoteEnabled, "conductor_url": conductorUrl]
        if let deviceName {
            payload["device_name"] = deviceName
        }
        if let completeSettings,
           let configurationData = try? JSONEncoder().encode(completeSettings),
           let configuration = try? JSONSerialization.jsonObject(with: configurationData) {
            payload["configuration"] = configuration
        } else if completeSettings != nil {
            return .failure(.unreachable)
        }
        guard let body = try? JSONSerialization.data(withJSONObject: payload) else {
            return .failure(.unreachable)
        }
        return Self.decodedCommand(from: mutate("PUT", url, settings: settings, body: body)) { data in
            try JSONDecoder().decode(ConductorAccountSnapshot.self, from: data)
        }
    }


    public func startLogin(
        host: String,
        port: Int,
        settings: StandSettings,
        deviceName: String,
        siteURL: String? = nil
    ) -> Result<LoginStart, PodiumClient.CommandError> {
        guard let url = Self.apiURL(host: host, port: port, path: "/api/conductor/account/login") else {
            return .failure(.unreachable)
        }
        var payload = ["device_name": deviceName]
        if let siteURL, !siteURL.isEmpty {
            payload["site_url"] = siteURL
        }
        guard let body = try? JSONSerialization.data(withJSONObject: payload) else {
            return .failure(.unreachable)
        }
        return Self.decodedCommand(from: mutate("POST", url, settings: settings, body: body)) { data in
            try JSONDecoder().decode(LoginStart.self, from: data)
        }
    }


    public func signOut(
        host: String,
        port: Int,
        settings: StandSettings
    ) -> Result<Void, PodiumClient.CommandError> {
        guard let url = Self.apiURL(host: host, port: port, path: "/api/conductor/account") else {
            return .failure(.unreachable)
        }
        switch mutate("DELETE", url, settings: settings, body: nil) {
        case nil:
            return .failure(.unreachable)
        case (let status, let data)?:
            switch status {
            case 204:
                return .success(())
            case 401:
                return .failure(.unauthorized)
            default:
                return .failure(.denied(Self.message(from: data, status: status)))
            }
        }
    }


    static func message(from data: Data?, status: Int) -> String {
        if let data,
           let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let error = object["error"] as? [String: Any],
           let message = error["message"] as? String, !message.isEmpty {
            return message
        }
        return "podium answered \(status)"
    }


    private func mutate(
        _ method: String,
        _ url: URL,
        settings: StandSettings,
        body: Data?
    ) -> (status: Int, data: Data)? {
        var headers: [String: String] = [:]
        if let authorization = Self.authorizationHeader(settings: settings) {
            headers["Authorization"] = authorization
        }
        if body != nil {
            headers["Content-Type"] = "application/json"
        }
        return send(method, url, headers, body)
    }




    private struct Paged<T: Decodable>: Decodable {
        let items: [T]
    }

    private func get(_ url: URL, settings: StandSettings) -> Result<Data, PodiumClient.Error> {
        var headers: [String: String] = [:]
        if let authorization = Self.authorizationHeader(settings: settings) {
            headers["Authorization"] = authorization
        }
        guard let (status, data) = fetch(url, headers) else {
            return .failure(.unreachable)
        }
        switch status {
        case 200:
            return .success(data)
        case 401:
            return .failure(.unauthorized)
        default:
            return .failure(.badResponse)
        }
    }

    private static func decoded<T>(
        from result: Result<Data, PodiumClient.Error>,
        _ decode: (Data) throws -> T
    ) -> Result<T, PodiumClient.Error> {
        switch result {
        case .failure(let error):
            return .failure(error)
        case .success(let data):
            guard let value = try? decode(data) else {
                return .failure(.badResponse)
            }
            return .success(value)
        }
    }


    private static func decodedCommand<T>(
        from response: (status: Int, data: Data)?,
        _ decode: (Data) throws -> T
    ) -> Result<T, PodiumClient.CommandError> {
        guard let (status, data) = response else {
            return .failure(.unreachable)
        }
        switch status {
        case 200...299:
            guard let value = try? decode(data) else {
                return .failure(.denied("podium answered \(status) with an unreadable body"))
            }
            return .success(value)
        case 401:
            return .failure(.unauthorized)
        default:
            return .failure(.denied(message(from: data, status: status)))
        }
    }


    public static func apiURL(host: String, port: Int, path: String, query: String? = nil) -> URL? {
        var components = URLComponents()
        components.scheme = "http"
        let dialHost = DialHost.dial(host)
        components.host = dialHost.contains(":") ? "[\(dialHost)]" : dialHost
        components.port = port
        components.path = path
        components.query = query
        return components.url
    }


    public static func defaultFetch(_ url: URL, _ headers: [String: String]) -> (status: Int, data: Data)? {
        var request = URLRequest(url: url)
        request.timeoutInterval = 5
        for (key, value) in headers {
            request.setValue(value, forHTTPHeaderField: key)
        }
        let done = DispatchSemaphore(value: 0)
        var outcome: (status: Int, data: Data)?
        URLSession.shared.dataTask(with: request) { data, response, _ in
            defer { done.signal() }
            guard let data, let http = response as? HTTPURLResponse else { return }
            outcome = (http.statusCode, data)
        }.resume()
        _ = done.wait(timeout: .now() + 6)
        return outcome
    }


    public static func defaultSend(
        _ method: String,
        _ url: URL,
        _ headers: [String: String],
        _ body: Data?
    ) -> (status: Int, data: Data)? {
        var request = URLRequest(url: url)
        request.timeoutInterval = 8
        request.httpMethod = method
        request.httpBody = body
        for (key, value) in headers {
            request.setValue(value, forHTTPHeaderField: key)
        }
        let done = DispatchSemaphore(value: 0)
        var outcome: (status: Int, data: Data)?
        URLSession.shared.dataTask(with: request) { data, response, _ in
            defer { done.signal() }
            guard let http = response as? HTTPURLResponse else { return }
            outcome = (http.statusCode, data ?? Data())
        }.resume()
        _ = done.wait(timeout: .now() + 9)
        return outcome
    }
}






public enum WebConsoleURL {
    public static func make(
        host: String,
        port: Int,
        settings: StandSettings,
        sessionID: String? = nil
    ) -> URL? {
        let accessHost = DialHost.dial(host)
        var components = URLComponents()
        components.scheme = "http"
        components.host = accessHost.contains(":") ? "[\(accessHost)]" : accessHost
        components.port = port
        components.path = "/web/"
        if let token = settings.apiToken, !token.isEmpty {
            components.queryItems = [URLQueryItem(name: "token", value: token)]
        }
        guard var url = components.url else { return nil }
        if let sessionID {
            url = URL(string: url.absoluteString + "#/session/\(sessionID)") ?? url
        }
        return url
    }
}



public enum ISO8601 {
    public static func parse(_ string: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = formatter.date(from: string) {
            return date
        }
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: string)
    }
}
