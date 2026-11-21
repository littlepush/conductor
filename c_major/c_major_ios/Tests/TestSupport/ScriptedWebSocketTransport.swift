import Foundation
@testable import c_major_ios

/// In-memory WebSocket transport for orchestration tests: replays a script
/// of incoming frames, records everything the session sends, and hangs when
/// the script runs out (so the caller's deadline is what ends the wait).
final class ScriptedWebSocketTransport: WebSocketTransport, @unchecked Sendable {
    private let incoming: [String]
    private let lock = NSLock()
    private var sentFrames: [String] = []
    private var receiveIndex = 0
    private(set) var connectCount = 0
    private(set) var closeCount = 0

    init(incoming: [String]) {
        self.incoming = incoming
    }

    /// Frames the session sent, in order.
    var sent: [String] {
        lock.lock()
        defer { lock.unlock() }
        return sentFrames
    }

    func connect() {
        lock.lock()
        connectCount += 1
        lock.unlock()
    }

    /// Records one sent frame synchronously, so no NSLock call happens
    /// inside an async context.
    private func recordSent(_ text: String) {
        lock.lock()
        sentFrames.append(text)
        lock.unlock()
    }

    func send(_ text: String) async throws {
        recordSent(text)
    }

    /// Pops the next scripted frame index synchronously, so no NSLock call
    /// happens inside an async context.
    private func nextScriptIndex() -> Int? {
        lock.lock()
        defer { lock.unlock() }
        guard receiveIndex < incoming.count else { return nil }
        let value = receiveIndex
        receiveIndex += 1
        return value
    }

    func receive() async throws -> String {
        guard let index = nextScriptIndex() else {
            // Script exhausted: block effectively forever. Tests bound the
            // wait with their own deadline, which cancels this task.
            try await Task.sleep(nanoseconds: 60_000_000_000)
            throw PodiumAPIError.timeout
        }
        return incoming[index]
    }

    func close() {
        lock.lock()
        closeCount += 1
        lock.unlock()
    }
}
