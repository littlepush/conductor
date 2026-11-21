import Foundation

/// The three-step "test and save" flow from the design (§3.1). All three
/// steps must pass before a connection record is written:
///
/// 1. `GET /api/health` — proves the address is reachable and answers with
///    the expected podium protocol (the endpoint never authenticates, so a
///    pass here says nothing about credentials).
/// 2. `GET /api/opened-sessions` with the chosen credentials — 401 is
///    reported as a credential problem.
/// 3. `WS /ws/client` with the same header — subscribes to the server scope
///    and waits for `sub_ack`, then closes the test connection.
///
/// Each step is bounded by `stepTimeout` (5 seconds in production). The
/// factories are injectable so tests can drive REST through a mock
/// protocol and the WebSocket through a scripted transport.
struct ConnectionTester: Sendable {
    var stepTimeout: TimeInterval
    var makeRESTClient: @Sendable (URL, PodiumCredential) -> PodiumClient
    var makeTransport: @Sendable (URL, PodiumCredential, TimeInterval) -> any WebSocketTransport

    /// The production wiring: shared URLSession and real WebSocket task.
    static func standard(stepTimeout: TimeInterval = 5) -> ConnectionTester {
        ConnectionTester(
            stepTimeout: stepTimeout,
            makeRESTClient: { url, auth in
                PodiumClient(baseURL: url, auth: auth, timeout: stepTimeout)
            },
            makeTransport: { url, auth, timeout in
                URLSessionWebSocketTransport(baseURL: url, auth: auth, timeout: timeout)
            }
        )
    }

    /// Runs all three steps in order. The connection form calls the step
    /// methods individually so its progress labels track reality.
    /// - Throws: `PodiumAPIError` describing the first failing step.
    func run(baseURLString: String, auth: PodiumCredential) async throws {
        guard let baseURL = URL(string: baseURLString), baseURL.host != nil else {
            throw PodiumAPIError.invalidAddress("The server address is not usable.")
        }
        try await checkHealth(baseURL: baseURL)
        try await checkCredentials(baseURL: baseURL, auth: auth)
        try await checkWebSocket(baseURL: baseURL, auth: auth)
    }

    /// Step 1: reachability + protocol field. No credentials on purpose.
    /// Throws `decoding` when the answer is not a podium health response.
    func checkHealth(baseURL: URL) async throws {
        let noAuth = PodiumCredential(authKind: .none)
        let health: HealthResponse = try await makeRESTClient(baseURL, noAuth).get("/api/health")
        guard health.status == "ok" else {
            throw PodiumAPIError.decoding("The health check answered with status \(health.status).")
        }
        guard health.protocolValue == HealthResponse.expectedProtocol else {
            throw PodiumAPIError.decoding(
                "The server speaks protocol \(health.protocolValue); this client speaks protocol \(HealthResponse.expectedProtocol)."
            )
        }
    }

    /// Step 2: credentials. 401 surfaces as `.unauthorized`.
    func checkCredentials(baseURL: URL, auth: PodiumCredential) async throws {
        let _: OpenedSessionsResponse = try await makeRESTClient(baseURL, auth).get("/api/opened-sessions")
    }

    /// Step 3: the real-time channel with the same header. The connection
    /// is always closed, on success and on failure.
    func checkWebSocket(baseURL: URL, auth: PodiumCredential) async throws {
        let transport = makeTransport(baseURL, auth, stepTimeout)
        let socket = PodiumWebSocket(transport: transport)
        do {
            try await socket.connectAndSubscribeServerScope(timeout: stepTimeout)
        } catch {
            transport.close()
            throw error
        }
        transport.close()
    }
}
