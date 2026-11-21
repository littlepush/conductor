import Foundation

/// Minimal podium WebSocket session used by the connection test: connect,
/// subscribe to the server scope and wait for the `sub_ack` confirmation
/// (api.md §7). Later phases extend this into the long-lived session
/// subscription on top of the same transport seam.
struct PodiumWebSocket: Sendable {
    let transport: any WebSocketTransport

    /// Connects, sends the server-scope subscribe frame and waits for the
    /// matching `sub_ack`. Frames arriving before the ack (such as `hello`)
    /// are tolerated; an `error` frame aborts with a WebSocket failure. The
    /// ack must confirm the server scope — a different scope means the
    /// required subscription did not happen. A failed wait always closes
    /// the connection: without the ack the session is useless. The deadline
    /// starts before the connect and send, so the whole step ends within
    /// `timeout` seconds, matching the design's per-step time limit.
    func connectAndSubscribeServerScope(timeout: TimeInterval) async throws {
        let clock = ContinuousClock()
        let deadline = clock.now + Duration.seconds(timeout)
        transport.connect()
        do {
            try await bounded(deadline: deadline, clock: clock) {
                try await transport.send(WSFrame.encodeSubscribeServerScope())
            }
            while true {
                let text = try await receiveText(deadline: deadline, clock: clock)
                switch WSFrame.decode(text) {
                case .subAck(_, let scope):
                    guard scope == "server" else {
                        throw PodiumAPIError.transport(
                            "The server confirmed scope “\(scope)” instead of the required server scope."
                        )
                    }
                    return
                case .error(_, let message):
                    throw PodiumAPIError.transport("The server refused the subscription: \(message)")
                default:
                    // hello, undecodable text or any other pre-ack frame:
                    // keep waiting for sub_ack; the deadline bounds the wait.
                    continue
                }
            }
        } catch {
            transport.close()
            throw error
        }
    }

    /// Runs one operation but never later than `deadline` — the same race
    /// the receive path uses, applied to the send so a slow send cannot
    /// push the step past its time limit.
    private func bounded<T: Sendable>(
        deadline: ContinuousClock.Instant,
        clock: ContinuousClock,
        _ operation: @escaping @Sendable () async throws -> T
    ) async throws -> T {
        guard clock.now.duration(to: deadline) > .zero else {
            throw PodiumAPIError.timeout
        }
        return try await withThrowingTaskGroup(of: T.self) { group in
            group.addTask { try await operation() }
            group.addTask {
                try await Task.sleep(until: deadline, tolerance: .milliseconds(20), clock: clock)
                throw PodiumAPIError.timeout
            }
            defer { group.cancelAll() }
            guard let first = try await group.next() else {
                throw PodiumAPIError.timeout
            }
            return first
        }
    }

    /// Receives one message but never later than `deadline`.
    private func receiveText(deadline: ContinuousClock.Instant, clock: ContinuousClock) async throws -> String {
        try await bounded(deadline: deadline, clock: clock) {
            try await transport.receive()
        }
    }

    /// Sends the application-level ping and expects `pong` (used by the
    /// long-lived connection in later phases; kept here so the frame flow
    /// stays in one place).
    func ping(timeout: TimeInterval) async throws {
        try await transport.send(WSFrame.encodePing())
        let clock = ContinuousClock()
        let deadline = clock.now + Duration.seconds(timeout)
        while true {
            let text = try await receiveText(deadline: deadline, clock: clock)
            switch WSFrame.decode(text) {
            case .pong:
                return
            case .error(_, let message):
                throw PodiumAPIError.transport("The server answered the ping with an error: \(message)")
            default:
                continue
            }
        }
    }
}
