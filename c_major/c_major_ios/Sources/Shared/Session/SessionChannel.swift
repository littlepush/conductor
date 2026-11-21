import Foundation

/// One event from the session's WebSocket channel, in arrival order.
enum SessionChannelEvent: Sendable {
    /// The subscription was confirmed (`sub_ack` with this session's scope).
    /// History loading starts here; frames already delivered before this
    /// point sit in the stream buffer and are consumed right after the
    /// history merge (api.md §7: subscribe first, then load).
    case subscribed
    case frame(SessionFrame)
    /// The server sent an `error` frame (for example `slow_consumer`
    /// before closing the link).
    case serverError(code: String, message: String)
    /// The connection dropped. The channel retries with a backoff; the
    /// consumer keeps its state and drafts untouched.
    case disconnected
}

/// What to subscribe to (api.md §7: session scope, turn scope or the
/// server scope — one per subscribe frame).
enum WSScopeTarget: Equatable, Sendable {
    case session(String)
    case server
}

/// Long-lived subscription for one scope (api.md §7). The channel owns
/// connect → subscribe → frame delivery and reconnects with a fixed
/// backoff until stopped. Credentials travel in the request header, never
/// in the URL (design §4.2).
///
/// The consumer reads an `AsyncStream`; the stream buffers frames while the
/// consumer is busy loading history, which implements the design's "frames
/// arriving during the subscription are held until the history is merged".
final class SessionChannel: @unchecked Sendable {
    private let server: ServerConnection
    private let credential: PodiumCredential
    private let target: WSScopeTarget
    private let transportFactory: @Sendable () -> any WebSocketTransport
    private let clock: ContinuousClock

    private let streamLock = NSLock()
    private var continuation: AsyncStream<SessionChannelEvent>.Continuation?
    private var loopTask: Task<Void, Never>?
    private var currentTransport: (any WebSocketTransport)?

    /// Backoff between reconnect attempts, in seconds (capped).
    static let backoffSteps: [UInt64] = [1, 2, 4, 8, 15]
    /// Time limit for the handshake (connect + subscribe + `sub_ack`).
    static let handshakeTimeout: TimeInterval = 10

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        target: WSScopeTarget,
        transportFactory: @escaping @Sendable () -> any WebSocketTransport,
        clock: ContinuousClock = ContinuousClock()
    ) {
        self.server = server
        self.credential = credential
        self.target = target
        self.transportFactory = transportFactory
        self.clock = clock
    }

    /// Production wiring: `URLSessionWebSocketTask` built from a full
    /// request with the shared authentication header.
    convenience init(server: ServerConnection, credential: PodiumCredential, target: WSScopeTarget) {
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        self.init(
            server: server,
            credential: credential,
            target: target,
            transportFactory: {
                URLSessionWebSocketTransport(baseURL: base, auth: credential, timeout: 30)
            }
        )
    }

    var baseURL: URL? { URL(string: server.baseURL) }
    var auth: PodiumCredential { credential }

    /// Starts the connection loop and returns the event stream. The stream
    /// is single-consumer: one console owns one channel, so a second call
    /// asserts in debug builds and returns the finished stream otherwise.
    func events() -> AsyncStream<SessionChannelEvent> {
        streamLock.lock()
        precondition(continuation == nil, "SessionChannel.events() must be called once.")
        let (stream, newContinuation) = AsyncStream<SessionChannelEvent>.makeStream(
            bufferingPolicy: .unbounded
        )
        continuation = newContinuation
        streamLock.unlock()
        let task = Task { [weak self] in
            await self?.runLoop(into: newContinuation)
            newContinuation.finish()
        }
        streamLock.lock()
        loopTask = task
        streamLock.unlock()
        return stream
    }

    /// Stops the loop and closes the connection. Safe to call twice.
    func stop() {
        streamLock.lock()
        let transport = currentTransport
        currentTransport = nil
        let task = loopTask
        loopTask = nil
        let continuation = self.continuation
        self.continuation = nil
        streamLock.unlock()
        task?.cancel()
        transport?.close()
        continuation?.finish()
    }

    deinit {
        stop()
    }

    /// The connect / subscribe / receive loop with reconnect backoff.
    private func runLoop(into continuation: AsyncStream<SessionChannelEvent>.Continuation) async {
        var attempt = 0
        while !Task.isCancelled {
            let transport = transportFactory()
            streamLock.lock()
            currentTransport = transport
            streamLock.unlock()
            transport.connect()
            do {
                try await subscribe(transport: transport)
                continuation.yield(.subscribed)
                attempt = 0
                try await receiveLoop(transport: transport, into: continuation)
            } catch {
                if Task.isCancelled || error is CancellationError {
                    break
                }
            }
            streamLock.lock()
            if currentTransport === transport {
                currentTransport = nil
            }
            streamLock.unlock()
            transport.close()
            if Task.isCancelled {
                break
            }
            continuation.yield(.disconnected)
            let delay = Self.backoffSteps[min(attempt, Self.backoffSteps.count - 1)]
            attempt += 1
            do {
                try await Task.sleep(until: clock.now + Duration.seconds(Int64(delay)), clock: clock)
            } catch {
                break
            }
        }
    }

    /// Sends the scope subscribe and waits for the matching `sub_ack`,
    /// bounded by the handshake time limit.
    private func subscribe(transport: any WebSocketTransport) async throws {
        let deadline = clock.now + Duration.seconds(Int64(Self.handshakeTimeout))
        try await boundedSend(transport: transport, deadline: deadline)
        while true {
            let text = try await boundedReceive(transport: transport, deadline: deadline)
            switch WSFrame.decode(text) {
            case .subAck(_, let scope):
                let expected: WSSubscriptionScope
                switch target {
                case .session(let id): expected = .session(id)
                case .server: expected = .server
                }
                guard scope == expected else {
                    throw PodiumAPIError.transport(
                        "The server did not confirm the required subscription."
                    )
                }
                return
            case .error(_, let message):
                throw PodiumAPIError.transport("The server refused the subscription: \(message)")
            default:
                // hello and anything else before the ack: keep waiting.
                continue
            }
        }
    }

    /// Frame reception until the connection drops.
    private func receiveLoop(
        transport: any WebSocketTransport,
        into continuation: AsyncStream<SessionChannelEvent>.Continuation
    ) async throws {
        while !Task.isCancelled {
            let text = try await transport.receive()
            // Handshake frames first; anything else goes to the session
            // decoder. Unknown-but-valid frames decode as .unrecognized and
            // are ignored rather than failing the link.
            switch WSFrame.decode(text) {
            case .pong, .hello, .subAck:
                continue
            case .error(let code, let message):
                continuation.yield(.serverError(code: code, message: message))
                continue
            case .other, nil:
                if let frame = SessionFrame.decode(text) {
                    continuation.yield(.frame(frame))
                }
                continue
            }
        }
    }

    // MARK: - Bounded operations

    private func boundedSend(
        transport: any WebSocketTransport,
        deadline: ContinuousClock.Instant
    ) async throws {
        let target = self.target
        try await withTimeout(deadline: deadline) {
            try await transport.send(Self.encodeSubscribe(target: target))
        }
    }

    private func boundedReceive(
        transport: any WebSocketTransport,
        deadline: ContinuousClock.Instant
    ) async throws -> String {
        try await withTimeout(deadline: deadline) {
            try await transport.receive()
        }
    }

    /// Races one operation against the deadline.
    private func withTimeout<T: Sendable>(
        deadline: ContinuousClock.Instant,
        _ operation: @escaping @Sendable () async throws -> T
    ) async throws -> T {
        guard clock.now.duration(to: deadline) > .zero else {
            throw PodiumAPIError.timeout
        }
        return try await withThrowingTaskGroup(of: T.self) { group in
            group.addTask { try await operation() }
            group.addTask {
                try await Task.sleep(until: deadline, tolerance: .milliseconds(20), clock: ContinuousClock())
                throw PodiumAPIError.timeout
            }
            defer { group.cancelAll() }
            guard let first = try await group.next() else {
                throw PodiumAPIError.timeout
            }
            return first
        }
    }

    /// `C→S {"frame":"subscribe", …}` (api.md §7): session id or the
    /// server scope.
    static func encodeSubscribe(target: WSScopeTarget) -> String {
        let object: [String: Any]
        switch target {
        case .session(let sessionID):
            object = ["frame": "subscribe", "session_id": sessionID]
        case .server:
            object = ["frame": "subscribe", "scope": "server"]
        }
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]) else {
            return ""
        }
        return String(decoding: data, as: UTF8.self)
    }
}
