import Foundation

/// Transport seam under the WebSocket session: production talks to
/// `URLSessionWebSocketTask`; tests script messages in memory. The design
/// requires credentials to travel in request headers, which is why the
/// production transport is built from a full `URLRequest` rather than a
/// plain URL (`URLSession.webSocketTask(with: URLRequest)`).
protocol WebSocketTransport: AnyObject, Sendable {
    /// Starts the underlying task. Non-throwing: connection problems
    /// surface on the first send or receive.
    func connect()
    func send(_ text: String) async throws
    /// Waits for and returns the next text message.
    func receive() async throws -> String
    /// Closes the connection with the going-away close code.
    func close()
}

/// Builds a WebSocket request for a normalized server base: `http` maps to
/// `ws`, `https` maps to `wss`, and the shared `Authorization` header is
/// attached (api.md §1.1, design §4.2 — no `?token=` query parameter). A
/// path prefix on the base (relay `/p/{service_id}` form) is preserved: the
/// endpoint path is appended after it. `path` selects the endpoint:
/// `/ws/client` for the session channel, `/ws/terminal` for the terminal
/// (api.md §16). Kept as a pure function so its rules are directly testable.
enum PodiumWebSocketRequest {
    static func make(
        baseURL: URL, auth: PodiumCredential, timeout: TimeInterval, path: String = "/ws/client"
    ) -> URLRequest {
        var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)
        components?.scheme = baseURL.scheme?.lowercased() == "https" ? "wss" : "ws"
        let basePath = components?.path ?? ""
        let base = basePath.hasSuffix("/") ? String(basePath.dropLast()) : basePath
        components?.path = base + path
        components?.query = nil
        var request = URLRequest(url: components?.url ?? baseURL)
        request.timeoutInterval = timeout
        if let header = auth.authorizationHeader {
            request.setValue(header, forHTTPHeaderField: "Authorization")
        }
        return request
    }
}

/// Production transport: `URLSessionWebSocketTask` created from a
/// `URLRequest` carrying the shared `Authorization` header.
final class URLSessionWebSocketTransport: WebSocketTransport, @unchecked Sendable {
    private let request: URLRequest
    private let session: URLSession
    private let lock = NSLock()
    private var task: URLSessionWebSocketTask?

    init(
        baseURL: URL,
        auth: PodiumCredential,
        timeout: TimeInterval,
        path: String = "/ws/client",
        session: URLSession = .shared
    ) {
        self.request = PodiumWebSocketRequest.make(
            baseURL: baseURL, auth: auth, timeout: timeout, path: path
        )
        self.session = session
    }

    func connect() {
        lock.lock()
        defer { lock.unlock() }
        let task = session.webSocketTask(with: request)
        self.task = task
        task.resume()
    }

    func send(_ text: String) async throws {
        let task: URLSessionWebSocketTask? = lock.withLock { self.task }
        guard let task else {
            throw PodiumAPIError.transport("The WebSocket was not connected.")
        }
        do {
            try await task.send(.string(text))
        } catch {
            throw PodiumAPIError.map(error)
        }
    }

    func receive() async throws -> String {
        let task: URLSessionWebSocketTask? = lock.withLock { self.task }
        guard let task else {
            throw PodiumAPIError.transport("The WebSocket was not connected.")
        }
        let message: URLSessionWebSocketTask.Message
        do {
            message = try await task.receive()
        } catch {
            throw PodiumAPIError.map(error)
        }
        switch message {
        case .string(let text):
            return text
        case .data(let data):
            return String(decoding: data, as: UTF8.self)
        @unknown default:
            throw PodiumAPIError.transport("The WebSocket delivered an unknown message kind.")
        }
    }

    func close() {
        let task: URLSessionWebSocketTask? = lock.withLock { self.task }
        task?.cancel(with: .goingAway, reason: nil)
        lock.withLock { self.task = nil }
    }
}

extension NSLock {
    fileprivate func withLock<T>(_ body: () -> T) -> T {
        lock()
        defer { unlock() }
        return body()
    }
}
