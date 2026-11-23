import XCTest
@testable import c_major_ios

final class PodiumWebSocketTests: XCTestCase {
    func testSubscribeSendsServerScopeFrameAndSucceedsOnAck() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"podium/0.1.0","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"sub_1","scope":{"server":true}}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        try await socket.connectAndSubscribeServerScope(timeout: 2)

        XCTAssertEqual(transport.connectCount, 1)
        XCTAssertEqual(transport.closeCount, 0, "the ack does not close the connection; the caller does")
        XCTAssertEqual(transport.sent.count, 1)
        let sentObject = try JSONSerialization.jsonObject(with: Data(transport.sent[0].utf8)) as? [String: Any]
        XCTAssertEqual(sentObject?["frame"] as? String, "subscribe")
        XCTAssertEqual(sentObject?["scope"] as? String, "server")
    }

    func testSubscribeKeepsWaitingThroughHello() async throws {
        // Extra non-ack frames between hello and the ack must not end the wait.
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"podium/0.1.0","protocol":1}"#,
            #"{"frame":"pong"}"#,
            #"{"frame":"sessions_changed","action":"created","session_id":"cs_x"}"#,
            #"{"frame":"sub_ack","sub_id":"sub_2","scope":{"server":true}}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        try await socket.connectAndSubscribeServerScope(timeout: 2)
        XCTAssertEqual(transport.sent.count, 1)
    }

    func testAckWithWrongScopeFailsTheWait() async {
        // A session-scope ack does not prove the required server-scope
        // subscription happened, so the step must fail.
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"sub_ack","sub_id":"sub_3","scope":{"session_id":"cs_x"}}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        do {
            try await socket.connectAndSubscribeServerScope(timeout: 2)
            XCTFail("expected a wrong-scope ack to fail the wait")
        } catch let error as PodiumAPIError {
            guard case .transport(let message) = error else {
                return XCTFail("expected transport, got \(error)")
            }
            XCTAssertTrue(message.contains("scope"), message)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
        XCTAssertEqual(transport.closeCount, 1)
    }

    func testAckWithoutScopeFailsTheWait() async {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"sub_ack","sub_id":"sub_4"}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        do {
            try await socket.connectAndSubscribeServerScope(timeout: 2)
            XCTFail("expected a scope-less ack to fail the wait")
        } catch let error as PodiumAPIError {
            guard case .transport = error else {
                return XCTFail("expected transport, got \(error)")
            }
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
        XCTAssertEqual(transport.closeCount, 1)
    }

    func testAckWithServerFalseFailsTheWait() async {
        // {"server": false} must not pass as a server-scope confirmation.
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"sub_ack","sub_id":"sub_5","scope":{"server":false}}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        do {
            try await socket.connectAndSubscribeServerScope(timeout: 2)
            XCTFail("expected a server:false ack to fail the wait")
        } catch let error as PodiumAPIError {
            guard case .transport = error else {
                return XCTFail("expected transport, got \(error)")
            }
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
        XCTAssertEqual(transport.closeCount, 1)
    }

    /// A transport whose send never completes, used to prove the step's
    /// deadline covers the send.
    final class HangingSendTransport: WebSocketTransport, @unchecked Sendable {
        private(set) var closeCount = 0
        private let lock = NSLock()

        func connect() {}
        func send(_ text: String) async throws {
            try await Task.sleep(nanoseconds: 60_000_000_000)
            throw PodiumAPIError.timeout
        }
        func receive() async throws -> String {
            try await Task.sleep(nanoseconds: 60_000_000_000)
            throw PodiumAPIError.timeout
        }
        func close() {
            lock.lock()
            closeCount += 1
            lock.unlock()
        }
    }

    func testHangingSendIsBoundedByTheStepDeadline() async {
        let transport = HangingSendTransport()
        let socket = PodiumWebSocket(transport: transport)
        do {
            try await socket.connectAndSubscribeServerScope(timeout: 0.3)
            XCTFail("expected a timeout while the send hangs")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .timeout)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
        XCTAssertEqual(transport.closeCount, 1, "a failed send closes the connection")
    }

    func testErrorFrameFailsTheWait() async {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"error","code":"protocol_error","message":"bad subscribe"}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        do {
            try await socket.connectAndSubscribeServerScope(timeout: 2)
            XCTFail("expected an error frame to fail the wait")
        } catch let error as PodiumAPIError {
            guard case .transport(let message) = error else {
                return XCTFail("expected transport, got \(error)")
            }
            XCTAssertTrue(message.contains("bad subscribe"))
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
        XCTAssertEqual(transport.closeCount, 1, "a failed wait closes the connection")
    }

    func testMissingAckTimesOut() async {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"podium/0.1.0","protocol":1}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        do {
            try await socket.connectAndSubscribeServerScope(timeout: 0.3)
            XCTFail("expected a timeout")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .timeout)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
        XCTAssertEqual(transport.closeCount, 1)
    }

    func testPingWaitsForPong() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"pong"}"#,
        ])
        let socket = PodiumWebSocket(transport: transport)
        try await socket.ping(timeout: 2)
    }

    /// Real-transport integration: the URLSession WebSocket client talks to
    /// a local RFC 6455 server speaking the podium handshake. This validates
    /// scheme conversion (http→ws), the full handshake round trip, the
    /// header-carried credential and the ack handling outside mocks.
    func testRealTransportAgainstLocalServer() async throws {
        let server = try LocalWebSocketServer()
        let port = try server.start()
        defer { server.stop() }

        let auth = PodiumCredential(authKind: .basic, username: "alice", credential: "secret")
        let transport = URLSessionWebSocketTransport(
            baseURL: URL(string: "http://127.0.0.1:\(port)")!,
            auth: auth,
            timeout: 5
        )
        let socket = PodiumWebSocket(transport: transport)
        try await socket.connectAndSubscribeServerScope(timeout: 5)
        transport.close()

        XCTAssertEqual(server.subscribeCount, 1, "the server must have received the subscribe frame")
        let expectedHeader = "Basic " + Data("alice:secret".utf8).base64EncodedString()
        XCTAssertEqual(
            server.authorizationHeader(ofHandshake: 0),
            expectedHeader,
            "credentials travel in the WebSocket handshake header, never in the URL"
        )
    }
}

/// The terminal rides the same transport rules (design §4.2): ws scheme
/// mapping, the Authorization header and the `/ws/terminal` path.
final class TerminalWebSocketRequestTests: XCTestCase {
    func testTerminalRequestUsesTerminalPathAndHeader() {
        let base = URL(string: "http://127.0.0.1:4099")!
        let auth = PodiumCredential(authKind: .basic, username: "alice", credential: "secret")
        let request = PodiumWebSocketRequest.make(baseURL: base, auth: auth, timeout: 30, path: "/ws/terminal")
        XCTAssertEqual(request.url?.scheme, "ws")
        XCTAssertEqual(request.url?.path, "/ws/terminal")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Basic YWxpY2U6c2VjcmV0")
    }

    func testClientRequestDefaultsToClientPath() {
        let base = URL(string: "https://podium.example")!
        let auth = PodiumCredential(authKind: .none)
        let request = PodiumWebSocketRequest.make(baseURL: base, auth: auth, timeout: 10)
        XCTAssertEqual(request.url?.scheme, "wss")
        XCTAssertEqual(request.url?.path, "/ws/client")
        XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
    }

    /// The reserved relay base (`kind=conductor`, #288 `app_base_url`) keeps
    /// its `/p/{service_id}` prefix on the WebSocket request too: the
    /// endpoint path is appended after the prefix, and the account token
    /// rides the handshake header (design §3, §6.1, §6.3).
    func testRelayPrefixIsKeptOnTheWebSocketRequest() {
        let base = URL(string: "https://relay.example.com/p/abc123")!
        let auth = PodiumCredential(authKind: .accountToken, credential: "acc")
        let request = PodiumWebSocketRequest.make(baseURL: base, auth: auth, timeout: 10)
        XCTAssertEqual(request.url?.scheme, "wss")
        XCTAssertEqual(request.url?.path, "/p/abc123/ws/client")
        XCTAssertNil(request.url?.query)
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer acc")
    }
}

/// A conductor service base carries the `/p/{service_id}` prefix; the
/// WebSocket request must keep it on `/ws/client` and `/ws/terminal`
/// (design §8: the prefixed base is the only remote difference).
final class PrefixedBaseWebSocketRequestTests: XCTestCase {
    func testClientRequestKeepsTheServicePrefix() {
        let base = URL(string: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001")!
        let auth = PodiumCredential(authKind: .token, credential: "account-token")
        let request = PodiumWebSocketRequest.make(baseURL: base, auth: auth, timeout: 10)
        XCTAssertEqual(request.url?.scheme, "wss")
        XCTAssertEqual(request.url?.host, "conductor.example.com")
        XCTAssertEqual(request.url?.path, "/p/5ef50000-0000-4000-8000-000000000001/ws/client")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer account-token")
        XCTAssertEqual(request.url?.query, nil, "credentials never travel in the query")
    }

    func testTerminalRequestKeepsTheServicePrefix() {
        let base = URL(string: "http://conductor.example.com/p/abc-uuid")!
        let request = PodiumWebSocketRequest.make(
            baseURL: base, auth: PodiumCredential(authKind: .none), timeout: 30, path: "/ws/terminal"
        )
        XCTAssertEqual(request.url?.scheme, "ws")
        XCTAssertEqual(request.url?.path, "/p/abc-uuid/ws/terminal")
    }
}
