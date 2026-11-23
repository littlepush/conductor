import XCTest
@testable import c_major_ios

/// Covers the three-step test flow and the request-building rules for the
/// WebSocket channel.
final class ConnectionTesterTests: XCTestCase {
    override func setUp() async throws {
        MockURLProtocol.reset()
    }

    private static let healthBody = #"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#
    private static let openedBody = #"{"items": [], "total": 0}"#

    private func makeTester(transportFactory: ((URL, PodiumCredential, TimeInterval) -> any WebSocketTransport)? = nil) -> ConnectionTester {
        ConnectionTester(
            stepTimeout: 2,
            makeRESTClient: { url, auth in
                PodiumClient(baseURL: url, auth: auth, timeout: 2, session: MockURLProtocol.makeSession())
            },
            makeTransport: transportFactory ?? { _, _, _ in
                ScriptedWebSocketTransport(incoming: [
                    #"{"frame":"hello","version":"podium/0.1.0","protocol":1}"#,
                    #"{"frame":"sub_ack","sub_id":"sub_x","scope":{"server":true}}"#,
                ])
            }
        )
    }

    private let auth = PodiumCredential(authKind: .token, credential: "tok")

    /// A scripted JSON answer for one path.
    private func jsonAnswer(path: String, status: Int, body: String) -> (URLRequest) throws -> (HTTPURLResponse, Data) {
        return { request in
            guard request.url?.path == path else {
                throw URLError(.unsupportedURL)
            }
            let response = HTTPURLResponse(
                url: request.url!,
                statusCode: status,
                httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(body.utf8))
        }
    }

    func testSuccessfulRunProbesHealthWithoutCredentialsThenWithCredentials() async throws {
        MockURLProtocol.handler = { request in
            switch request.url?.path {
            case "/api/health":
                return try Self.jsonAnswerForHealth(request)
            case "/api/opened-sessions":
                return try Self.jsonAnswerForOpened(request)
            default:
                throw URLError(.unsupportedURL)
            }
        }
        try await makeTester().run(baseURLString: "http://192.168.1.5:4099", auth: auth)

        XCTAssertEqual(MockURLProtocol.recordedRequests.count, 2)
        XCTAssertNil(
            MockURLProtocol.recordedRequests[0].value(forHTTPHeaderField: "Authorization"),
            "step 1 runs without credentials"
        )
        XCTAssertEqual(
            MockURLProtocol.recordedRequests[1].value(forHTTPHeaderField: "Authorization"),
            "Bearer tok",
            "step 2 carries the chosen credentials"
        )
    }

    func testUnreachableAddressFailsTheFirstStep() async {
        MockURLProtocol.handler = { _ in throw URLError(.cannotConnectToHost) }
        do {
            try await makeTester().run(baseURLString: "http://192.168.1.5:4099", auth: auth)
            XCTFail("expected an unreachable failure")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .unreachable)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
        XCTAssertEqual(MockURLProtocol.recordedRequests.count, 1, "the flow stops at the failed step")
    }

    func testWrongProtocolFailsTheFirstStep() async {
        MockURLProtocol.handler = Self.jsonAnswerForHealthOverride(
            body: #"{"status": "ok", "version": "9.9.9", "protocol": 99, "baton_version": "9"}"#
        )
        do {
            try await makeTester().run(baseURLString: "http://192.168.1.5:4099", auth: auth)
            XCTFail("expected a protocol failure")
        } catch let error as PodiumAPIError {
            guard case .decoding(let message) = error else {
                return XCTFail("expected decoding, got \(error)")
            }
            XCTAssertTrue(message.contains("protocol"), message)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
    }

    func testBadCredentialsFailTheSecondStep() async {
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/health" {
                return try Self.jsonAnswerForHealth(request)
            }
            return try Self.jsonAnswerForOpened(request, status: 401, body: #"{"error": {"code": "unauthorized", "message": "no"}}"#)
        }
        do {
            try await makeTester().run(baseURLString: "http://192.168.1.5:4099", auth: auth)
            XCTFail("expected unauthorized")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .unauthorized)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
    }

    func testMissingWebSocketAckFailsTheThirdStep() async {
        // Both REST steps must pass so the failure really comes from the
        // WebSocket step.
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/health" {
                return try Self.jsonAnswerForHealth(request)
            }
            return try Self.jsonAnswerForOpened(request)
        }
        let failingTester = makeTester(transportFactory: { _, _, _ in
            ScriptedWebSocketTransport(incoming: [
                #"{"frame":"hello","version":"podium/0.1.0","protocol":1}"#,
            ])
        })
        do {
            try await failingTester.run(baseURLString: "http://192.168.1.5:4099", auth: auth)
            XCTFail("expected a WebSocket failure")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .timeout, "no sub_ack within the limit is a timeout of step 3")
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
    }

    func testUnusableBaseURLFailsImmediately() async {
        do {
            try await makeTester().run(baseURLString: "http://", auth: auth)
            XCTFail("expected an invalid address failure")
        } catch let error as PodiumAPIError {
            guard case .invalidAddress = error else {
                return XCTFail("expected invalidAddress, got \(error)")
            }
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
    }

    func testWebSocketRequestBuilding() throws {
        let plain = PodiumWebSocketRequest.make(
            baseURL: URL(string: "http://192.168.1.5:4099")!,
            auth: PodiumCredential(authKind: .none),
            timeout: 5
        )
        XCTAssertEqual(plain.url?.scheme, "ws")
        XCTAssertEqual(plain.url?.path, "/ws/client")
        XCTAssertEqual(plain.url?.port, 4099)
        XCTAssertNil(plain.value(forHTTPHeaderField: "Authorization"))

        let basic = PodiumWebSocketRequest.make(
            baseURL: URL(string: "https://podium.example.com")!,
            auth: PodiumCredential(authKind: .basic, username: "alice", credential: "secret"),
            timeout: 5
        )
        XCTAssertEqual(basic.url?.scheme, "wss", "https maps to wss")
        XCTAssertNil(basic.url?.query, "credentials never travel in the query string")
        let expected = "Basic " + Data("alice:secret".utf8).base64EncodedString()
        XCTAssertEqual(basic.value(forHTTPHeaderField: "Authorization"), expected)
    }

    /// A path prefix on the base (the reserved relay `/p/{service_id}` form)
    /// stays in front of the endpoint path on the WebSocket request too.
    func testWebSocketRequestBuildingKeepsTheBasePathPrefix() throws {
        let request = PodiumWebSocketRequest.make(
            baseURL: URL(string: "https://relay.example.com/p/abc123")!,
            auth: PodiumCredential(authKind: .accountToken, credential: "acc"),
            timeout: 5
        )
        XCTAssertEqual(request.url?.scheme, "wss")
        XCTAssertEqual(request.url?.path, "/p/abc123/ws/client")
        XCTAssertEqual(request.url?.host, "relay.example.com")
        XCTAssertNil(request.url?.query)
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer acc")
    }

    /// The whole three-step run reaches the relay-prefixed paths: the probe
    /// answers only when both REST steps land on `/p/{id}/api/…`.
    func testRunKeepsTheBasePathPrefixOnBothRestSteps() async throws {
        MockURLProtocol.handler = { request in
            switch request.url?.path {
            case "/p/abc123/api/health":
                return Self.respond(to: request, status: 200, body: Self.healthBody)
            case "/p/abc123/api/opened-sessions":
                return Self.respond(to: request, status: 200, body: Self.openedBody)
            default:
                throw URLError(.unsupportedURL)
            }
        }
        try await makeTester().run(
            baseURLString: "https://relay.example.com/p/abc123", auth: auth
        )
        XCTAssertEqual(MockURLProtocol.recordedRequests.count, 2)
        XCTAssertEqual(MockURLProtocol.recordedRequests[0].url?.path, "/p/abc123/api/health")
        XCTAssertEqual(MockURLProtocol.recordedRequests[1].url?.path, "/p/abc123/api/opened-sessions")
    }

    // MARK: - Response scripting helpers

    private static func respond(to request: URLRequest, status: Int, body: String) -> (HTTPURLResponse, Data) {
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": "application/json"]
        )!
        return (response, Data(body.utf8))
    }

    private static func jsonAnswerForHealth(_ request: URLRequest) throws -> (HTTPURLResponse, Data) {
        guard request.url?.path == "/api/health" else { throw URLError(.unsupportedURL) }
        return respond(to: request, status: 200, body: healthBody)
    }

    private static func jsonAnswerForOpened(
        _ request: URLRequest,
        status: Int = 200,
        body: String = openedBody
    ) throws -> (HTTPURLResponse, Data) {
        guard request.url?.path == "/api/opened-sessions" else { throw URLError(.unsupportedURL) }
        return respond(to: request, status: status, body: body)
    }

    private static func jsonAnswerForHealthOverride(body: String) -> (URLRequest) throws -> (HTTPURLResponse, Data) {
        return { request in
            guard request.url?.path == "/api/health" else { throw URLError(.unsupportedURL) }
            return respond(to: request, status: 200, body: body)
        }
    }
}
