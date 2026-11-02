import Foundation

/// GET /api/stats 应答（api.md §14）里菜单统计行与等待人工判定用到的指标。
/// 没用到的组（jobs / daily_turns / provider_share / outcomes）不解析，
/// podium 多返回字段不影响解码。stand 固定带 daily_days=7 请求，
/// turns / tokens 就是 7 天窗口的口径（菜单行文案「in 7 days」由此而来）。
public struct StatsSnapshot: Decodable, Equatable {
    /// 7 天任务数与环比（prev_count 为 0 时 delta_pct 如实为 null）
    public struct TurnWindow: Decodable, Equatable {
        public let count: Int
        public let deltaPct: Double?

        enum CodingKeys: String, CodingKey {
            case count
            case deltaPct = "delta_pct"
        }
    }

    /// 30 天 token 用量；available=false 表示窗口内没有 token 数据
    public struct Tokens: Decodable, Equatable {
        public let input: Int
        public let output: Int
        public let total: Int
        public let available: Bool
    }

    /// 会话现状：总数 / 有在途 turn / 等待人工输入（waiting 是 active 的子集）
    public struct Sessions: Decodable, Equatable {
        public let total: Int
        public let active: Int
        public let waiting: Int
    }

    public let turns: TurnWindow
    /// 窗口 token 用量；菜单第二行统计「Tokens in 7 days」消费这里
    /// （stand 固定 daily_days=7 请求，窗口即 7 天）
    public let tokens: Tokens
    public let sessions: Sessions

    enum CodingKeys: String, CodingKey {
        case turns
        case tokens
        case sessions
    }
}

/// turn 详情（api.md §4.2b）：只取等待人工判定需要的字段。
/// 等待期间 turn 保持 running，wait_kind 非空即有 job 处于 waiting_human（§4.2f）。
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

/// 会话列表项（api.md §4.3）：只取在途任务展示与直达链接需要的字段。
/// title 缺省（空或 null）时显示 session_id 前 8 位。
public struct SessionListItem: Decodable, Equatable {
    public let sessionId: String
    public let title: String?
    public let defaultProvider: String?
    /// 在途 turn 快照；无在途为 null
    public let activeTurn: ActiveTurnSnapshot?

    enum CodingKeys: String, CodingKey {
        case sessionId = "session_id"
        case title
        case defaultProvider = "default_provider"
        case activeTurn = "active_turn"
    }
}

/// 在途 turn 快照（api.md §4.3，与 turn 详情同形态；只取需要的列）
public struct ActiveTurnSnapshot: Decodable, Equatable {
    public let turnId: String
    /// pending / running
    public let status: String
    public let provider: String?
    /// turn 创建时间，已运行时长从这里起算
    public let createdAt: String
    /// 非空表示有 job 处于 waiting_human（declared 人工确认 / agent 提问）
    public let waitKind: String?

    enum CodingKeys: String, CodingKey {
        case turnId = "turn_id"
        case status
        case provider
        case createdAt = "created_at"
        case waitKind = "wait_kind"
    }
}

/// 一条在途任务（由 SessionListItem 推导；等待人工通知取明细用）
public struct ActiveTask: Equatable, Identifiable {
    /// 用会话 id 做行 id：每会话至多一条在途 turn（api.md §4.3）
    public var id: String { sessionId }
    public let sessionId: String
    /// 在途 turn 的 id：列表快照不带 wait_kind，等待人工状态要再查 turn 详情（§4.2f）
    public let turnId: String
    /// 会话名；缺省取 session_id 前 8 位
    public let title: String
    public let provider: String
    /// 在途 turn 状态：pending / running
    public let status: String
    /// 已运行时长从 active_turn.created_at 起算
    public let startedAt: Date
    /// 是否有 job 等待人工输入（决定行内标记与通知直达）；
    /// 由 turn 详情的 wait_kind 判定（列表快照不含该字段）
    public let waitingHuman: Bool

    /// 已运行时长（秒）
    public func elapsed(now: Date) -> TimeInterval {
        max(0, now.timeIntervalSince(startedAt))
    }

    /// 换写派生字段（等待人工标记经 turn 详情补全后用）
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

/// 从会话列表过滤并推导在途任务（active_turn 非空即在途）。
/// provider 取在途 turn 自己的上报值，缺失回退到会话的 default_provider。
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

/// 「等待人工输入」通知去抖：只在 waiting 从 0 变为大于 0 的上升沿提醒一次，
/// 避免任务持续等待期间每 30 秒重复轰炸（设计方案 §4.8）。
public struct WaitingHumanTracker: Equatable {
    /// 上一次轮询到的等待会话数
    public private(set) var lastWaitingCount: Int = 0

    public init() {}

    /// 喂入新的等待会话数；返回 true 表示本次是上升沿，应发通知。
    public mutating func update(waitingCount: Int) -> Bool {
        let risingEdge = lastWaitingCount == 0 && waitingCount > 0
        lastWaitingCount = waitingCount
        return risingEdge
    }

    /// 清空记忆（podium 重启后重新计数）
    public mutating func reset() {
        lastWaitingCount = 0
    }
}

/// podium HTTP 客户端：/api/stats 与 /api/sessions 两个只读端点的轮询取数。
/// 同步阻塞返回（信号量），调用方在后台队列使用；取数失败按错误类型区分，
/// 401 单独上报——只观察模式下凭证不匹配要降级展示而不是报错弹窗。
public struct PodiumClient {
    public enum Error: Swift.Error, Equatable {
        /// 连不上或超时（podium 没起来 / 端口被占）
        case unreachable
        /// 401：凭证缺失或不匹配
        case unauthorized
        /// 应答 200 但 JSON 形态不符
        case badResponse
    }

    /// 一次 HTTP GET 的实现，测试时注入假实现避免真实网络；
    /// 返回 (状态码, 响应体)，网络失败返回 nil
    public var fetch: (URL, [String: String]) -> (status: Int, data: Data)?

    public init(fetch: @escaping (URL, [String: String]) -> (status: Int, data: Data)? = PodiumClient.defaultFetch) {
        self.fetch = fetch
    }

    /// 按凭证构造 Authorization 头：Basic 与 API Token 任一配置即携带
    /// （podium §1.1 任一通过即放行）；都没配置返回 nil，请求不带头。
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

    /// GET /api/stats?daily_days=7：取菜单统计与等待判定要的组（api.md §14）；
    /// stand 要的是固定 7 天口径，显式带 daily_days=7
    public func fetchStats(host: String, port: Int, settings: StandSettings) -> Result<StatsSnapshot, Error> {
        guard let url = Self.apiURL(host: host, port: port, path: "/api/stats", query: "daily_days=7") else {
            return .failure(.unreachable)
        }
        return Self.decoded(from: get(url, settings: settings)) { data in
            try JSONDecoder().decode(StatsSnapshot.self, from: data)
        }
    }

    /// GET /api/sessions：取会话列表。limit 用接口上限 1000（api.md §1.3），
    /// 防止在途会话排在默认 50 名开外被漏报（设计方案 §4.7）。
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

    /// GET /api/sessions/{sid}/turns/{tid}：turn 详情（api.md §4.2b）。
    /// 会话列表的 active_turn 快照不含 wait_kind，等待人工状态以详情为准（§4.2f）。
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

    // MARK: - 内部

    /// {items, total} 分页信封（api.md §1.3）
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

    /// 拼 API URL：通配监听地址映射到回环地址，IPv6 加方括号，可带一个查询参数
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

    /// 默认 GET 实现：URLSession 同步等待，5 秒超时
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
}

/// Web 控制台 URL 构建（设计方案 §4.7 第 2 项规则表）：
/// - 无凭证 / 仅 Basic：直接 /web/（Basic 由浏览器弹原生密码框处理）；
/// - 配置了 api_token：token 以 ?token= 放在 # 之前（musical §4.12 启动引导消费），
///   直达会话时为 …?token=…#/session/<sid>；
/// - 0.0.0.0 / :: 换成回环地址访问自己（浏览器打不开通配地址）。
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

/// ISO 8601 时间串解析：podium 的 created_at 带微秒与 +00:00 时区偏移，
/// 系统的 .iso8601 策略吃不带偏移的变体，这里两种都试。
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
