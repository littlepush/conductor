import Foundation

/// Minimal podium WebSocket session used by the connection test: connect,
/// subscribe to the server scope and wait for the `sub_ack` confirmation
/// (api.md §7). Later phases extend this into the long-lived session
/// subscription on top of the same transport seam.
struct PodiumWebSocket: Sendable {
    let transport: any WebSocketTransport

    /// Connects, sends the server-scope subscribe frame and waits for the
    /// matching `sub_ack`. Frames arriving before the ack (such as `hello`)
    /// are tolerated; an `error` frame aborts with a WebSocket failure. A
    /// failed wait always closes the connection: without the ack the
    /// session is useless. The whole step is bounded by `timeout` seconds,
    /// matching the design's per-step time limit.
    func connectAndSubscribeServerScope(timeout: TimeInterval) async throws {
        transport.connect()
        do {
            try await transport.send(WSFrame.encodeSubscribeServerScope())
            let clock = ContinuousClock()
            let deadline = clock.now + Duration.seconds(timeout)
            while true {
                let text = try await receiveText(deadline: deadline, clock: clock)
                switch WSFrame.decode(text) {
                case .subAck:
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

    /// Receives one message but never later than `deadline`.
    private func receiveText(deadline: ContinuousClock.Instant, clock: ContinuousClock) async throws -> String {
        let remaining = clock.now.duration(to: deadline)
        guard remaining > .zero else {
            throw PodiumAPIError.timeout
        }
        return try await withThrowingTaskGroup(of: String.self) { group in
            let transport = self.transport
            group.addTask { try await transport.receive() }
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
