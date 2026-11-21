import XCTest
@testable import c_major_ios

/// The terminal session contract (api.md §16): a delivered command clears
/// the error, and a failed send keeps the phase and explains itself so the
/// input stays retryable (review finding: the command must not be lost).
@MainActor
final class TerminalModelTests: XCTestCase {
    /// A transport whose send always fails — a connection dropping exactly
    /// at submit time. `receive` delivers one hello frame, then hangs until
    /// cancelled.
    private final class DroppingTransport: WebSocketTransport, @unchecked Sendable {
        private let lock = NSLock()
        private var helloDelivered = false

        func connect() {}
        func send(_ text: String) async throws {
            throw PodiumAPIError.transport("connection dropped")
        }
        func receive() async throws -> String {
            lock.lock()
            let first = !helloDelivered
            helloDelivered = true
            lock.unlock()
            if first {
                return #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":7}"#
            }
            try await Task.sleep(nanoseconds: 60_000_000_000)
            throw PodiumAPIError.timeout
        }
        func close() {}
    }

    private func waitForLive(_ model: TerminalModel) async {
        for _ in 0..<50 {
            if case .live = model.phase { return }
            try? await Task.sleep(nanoseconds: 20_000_000)
        }
    }

    func testDeliveredSendClearsErrorAndRecordsFrame() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":5}"#,
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        guard case .live(let pid) = model.phase else {
            return XCTFail("The model never reached live; phase is \(model.phase)")
        }
        XCTAssertEqual(pid, 5)

        let delivered = await model.send("ls\n")
        XCTAssertTrue(delivered)
        XCTAssertNil(model.sendError)
        XCTAssertEqual(transport.sent, [#"{"data":"ls\n","frame":"input"}"#])
        model.close()
    }

    func testFailedSendReturnsFalseKeepsLiveAndExplains() async throws {
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) {
            DroppingTransport()
        }
        model.open()
        await waitForLive(model)

        let delivered = await model.send("echo hi\n")
        XCTAssertFalse(delivered)
        XCTAssertNotNil(model.sendError)
        // The session stays usable for reading output; only the delivery
        // failed.
        guard case .live = model.phase else {
            return XCTFail("A failed send must not end the session")
        }
        // A fresh terminal clears the stale failure message.
        model.close()
        model.open()
        XCTAssertNil(model.sendError)
        model.close()
    }

    func testSendWithoutConnectionFailsWithoutThrowing() async {
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) {
            DroppingTransport()
        }
        let delivered = await model.send("ls\n")
        XCTAssertFalse(delivered)
        XCTAssertNotNil(model.sendError)
    }

    private func makeServer() -> ServerConnection {
        ServerConnection(
            id: UUID(), name: "lab", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
    }

    // MARK: - Output truncation counter

    private func outputFrame(_ text: String) -> String {
        let escaped = text
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
        return #"{"frame":"output","data":"\#(escaped)"}"#
    }

    func testTruncationCountsDroppedCharacters() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("abcdefghijklmnopqrst"), // 20 chars — at the limit
            outputFrame("uvwxyz"),               // pushes past the limit
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.outputLimit = 20
        model.open()
        await waitForLive(model)

        // Wait for both chunks to land (the receive loop hops between tasks).
        for _ in 0..<50 {
            if model.output.count >= 10 { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        // Only the tail half stays ("qrstuvwxyz" of the 26-char alphabet);
        // the front drop (16 UTF-16 units) is counted so the output view can
        // keep the reading position stable.
        XCTAssertEqual(model.output, "qrstuvwxyz")
        XCTAssertEqual(model.truncationOffset, 16)
        model.close()
    }

    func testOpenResetsTruncationCounter() async {
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) {
            DroppingTransport()
        }
        model.open()
        model.close()
        // Reopening: a fresh buffer is a reset, not a front-drop, so the
        // counter restarts (the view pins to the tail like a first render).
        model.open()
        XCTAssertEqual(model.truncationOffset, 0)
        XCTAssertEqual(model.output, "")
        model.close()
    }
}

/// The input rule after a delivered command: only the sent part goes.
final class TerminalInputTests: XCTestCase {
    func testClearsExactlyTheSentText() {
        XCTAssertEqual(TerminalInput.remainingAfterSend(current: "ls -la", sent: "ls -la"), "")
    }

    func testKeepsTextTypedWhileSending() {
        // The user appended the next command while the send was in flight.
        XCTAssertEqual(
            TerminalInput.remainingAfterSend(current: "ls -la\ntail -f log", sent: "ls -la"),
            "\ntail -f log"
        )
    }

    func testLeavesARewrittenFieldUntouched() {
        // The user rewrote the field mid-send; the delivered command is no
        // longer its prefix, so nothing is removed.
        XCTAssertEqual(
            TerminalInput.remainingAfterSend(current: "git status", sent: "ls -la"),
            "git status"
        )
    }
}
