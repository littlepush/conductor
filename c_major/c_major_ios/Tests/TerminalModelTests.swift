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
}
