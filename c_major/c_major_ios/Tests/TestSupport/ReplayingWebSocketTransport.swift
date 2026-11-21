import Foundation
@testable import c_major_ios

/// WebSocket transport for channel-orchestration tests: each `connect()`
/// starts a new "connection" that replays the next script from `scripts`,
/// then hangs (the way an idle live connection would). An empty string in
/// a script makes the next `receive()` throw, simulating a connection drop
/// so the channel's reconnect path runs.
final class ReplayingWebSocketTransport: WebSocketTransport, @unchecked Sendable {
    /// One script per connection attempt: incoming frames in order. An
    /// empty entry means "the connection drops here".
    private let scripts: [[String]]
    private let lock = NSLock()
    private var scriptIndex = 0
    private var frameIndex = 0
    private var sentFrames: [String] = []
    private var closed = false

    private(set) var connectCount = 0
    private(set) var closeCount = 0

    /// Frames every connection sent, in order.
    var sent: [String] {
        lock.lock()
        defer { lock.unlock() }
        return sentFrames
    }

    init(scripts: [[String]]) {
        self.scripts = scripts
    }

    func connect() {
        lock.lock()
        connectCount += 1
        frameIndex = 0
        closed = false
        lock.unlock()
    }

    func send(_ text: String) async throws {
        lock.lock()
        sentFrames.append(text)
        lock.unlock()
    }

    func receive() async throws -> String {
        let frame: String? = lock.withLock {
            guard !closed else { return nil }
            let script = scripts[min(scriptIndex, scripts.count - 1)]
            guard frameIndex < script.count else { return nil }
            let value = script[frameIndex]
            frameIndex += 1
            return value
        }
        guard let frame else {
            // Script exhausted: hang like an idle live connection. Tests
            // bound the wait with their own deadline, which cancels this.
            try await Task.sleep(nanoseconds: 60_000_000_000)
            throw URLError(.cancelled)
        }
        if frame.isEmpty {
            throw URLError(.networkConnectionLost)
        }
        return frame
    }

    func close() {
        lock.lock()
        closeCount += 1
        closed = true
        // The next connection replays the next script (capped at the last).
        scriptIndex = min(scriptIndex + 1, scripts.count - 1)
        lock.unlock()
    }
}

extension NSLock {
    fileprivate func withLock<T>(_ body: () -> T) -> T {
        lock()
        defer { unlock() }
        return body()
    }
}
