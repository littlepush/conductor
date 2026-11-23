import XCTest
@testable import c_major_ios

final class PodiumClientTests: XCTestCase {
    override func setUp() async throws {
        MockURLProtocol.reset()
    }

    private func makeClient(auth: PodiumCredential) -> PodiumClient {
        PodiumClient(
            baseURL: URL(string: "http://192.168.1.5:4099")!,
            auth: auth,
            timeout: 5,
            session: MockURLProtocol.makeSession()
        )
    }

    func testAuthorizationHeaders() {
        XCTAssertEqual(
            PodiumCredential(authKind: .none).authorizationHeader,
            nil,
            "no authentication sends no header"
        )
        XCTAssertEqual(
            PodiumCredential(authKind: .token, credential: "tok").authorizationHeader,
            "Bearer tok"
        )
        XCTAssertEqual(
            PodiumCredential(authKind: .accountToken, credential: "acc").authorizationHeader,
            "Bearer acc",
            "the reserved account token sends the same Bearer header shape"
        )
        let expectedBasic = "Basic " + Data("alice:secret".utf8).base64EncodedString()
        XCTAssertEqual(
            PodiumCredential(authKind: .basic, username: "alice", credential: "secret").authorizationHeader,
            expectedBasic
        )
    }

    func testGetSendsPathAndAuthHeader() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/opened-sessions",
            status: 200,
            body: #"{"items": [], "total": 0}"#
        )
        let client = makeClient(auth: PodiumCredential(authKind: .token, credential: "tok"))
        let response: OpenedSessionsResponse = try await client.get("/api/opened-sessions")

        XCTAssertEqual(response.total, 0)
        XCTAssertEqual(MockURLProtocol.recordedRequests.count, 1)
        let sent = MockURLProtocol.recordedRequests[0]
        XCTAssertEqual(sent.url?.path, "/api/opened-sessions")
        XCTAssertEqual(sent.url?.host, "192.168.1.5")
        XCTAssertEqual(sent.url?.port, 4099)
        XCTAssertEqual(sent.value(forHTTPHeaderField: "Authorization"), "Bearer tok")
        XCTAssertEqual(sent.value(forHTTPHeaderField: "Accept"), "application/json")
    }

    func testGetWithoutAuthSendsNoAuthHeader() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/health",
            status: 200,
            body: #"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#
        )
        let client = makeClient(auth: PodiumCredential(authKind: .none))
        let health: HealthResponse = try await client.get("/api/health")
        XCTAssertEqual(health.status, "ok")
        XCTAssertEqual(health.protocolValue, 1)
        XCTAssertNil(
            MockURLProtocol.recordedRequests[0].value(forHTTPHeaderField: "Authorization"),
            "the health probe carries no credentials"
        )
    }

    func testUnauthorizedIsMapped() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/opened-sessions",
            status: 401,
            body: #"{"error": {"code": "unauthorized", "message": "bad credentials"}}"#
        )
        let client = makeClient(auth: PodiumCredential(authKind: .token, credential: "wrong"))
        do {
            let _: OpenedSessionsResponse = try await client.get("/api/opened-sessions")
            XCTFail("expected unauthorized")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .unauthorized)
        }
    }

    func testDocumentedErrorBodyIsMappedWithCodeAndMessage() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/opened-sessions",
            status: 503,
            body: #"{"error": {"code": "server_shutting_down", "message": "try again soon"}}"#
        )
        let client = makeClient(auth: PodiumCredential(authKind: .none))
        do {
            let _: OpenedSessionsResponse = try await client.get("/api/opened-sessions")
            XCTFail("expected an api error")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .api(code: "server_shutting_down", message: "try again soon", details: nil))
        }
    }

    func testUndecodableSuccessBodyIsMapped() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/health",
            status: 200,
            body: "<html>not a podium</html>"
        )
        let client = makeClient(auth: PodiumCredential(authKind: .none))
        do {
            let _: HealthResponse = try await client.get("/api/health")
            XCTFail("expected a decoding error")
        } catch let error as PodiumAPIError {
            guard case .decoding = error else {
                return XCTFail("expected decoding, got \(error)")
            }
        }
    }

    func testTransportErrorsMapToExplainedCases() async throws {
        MockURLProtocol.handler = { _ in throw URLError(.timedOut) }
        let client = makeClient(auth: PodiumCredential(authKind: .none))
        do {
            let _: HealthResponse = try await client.get("/api/health")
            XCTFail("expected timeout")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .timeout)
        }

        MockURLProtocol.handler = { _ in throw URLError(.cannotConnectToHost) }
        do {
            let _: HealthResponse = try await client.get("/api/health")
            XCTFail("expected unreachable")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .unreachable)
        }

        MockURLProtocol.handler = { _ in throw URLError(.serverCertificateUntrusted) }
        do {
            let _: HealthResponse = try await client.get("/api/health")
            XCTFail("expected certificate")
        } catch let error as PodiumAPIError {
            XCTAssertEqual(error, .certificate)
        }
    }

    /// A path prefix on the base (the reserved relay `/p/{service_id}` form)
    /// is kept on every request: the API path is appended after it, never
    /// replacing it (design §3, §6.1).
    func testBasePathPrefixIsKeptOnRequests() async throws {
        let client = PodiumClient(
            baseURL: URL(string: "https://relay.example.com/p/abc123")!,
            auth: PodiumCredential(authKind: .accountToken, credential: "acc"),
            timeout: 5,
            session: MockURLProtocol.makeSession()
        )
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if request.url?.path == "/p/abc123/api/opened-sessions" {
                return (response, Data(#"{"items": [], "total": 0}"#.utf8))
            }
            return (response, Data(#"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#.utf8))
        }

        let health: HealthResponse = try await client.get("/api/health")
        XCTAssertEqual(health.status, "ok")
        let opened: OpenedSessionsResponse = try await client.get(
            "/api/opened-sessions", query: ["limit": "50"]
        )
        XCTAssertEqual(opened.total, 0)

        XCTAssertEqual(MockURLProtocol.recordedRequests.count, 2)
        let healthRequest = MockURLProtocol.recordedRequests[0]
        XCTAssertEqual(healthRequest.url?.path, "/p/abc123/api/health")
        XCTAssertEqual(healthRequest.url?.host, "relay.example.com")
        XCTAssertEqual(
            healthRequest.value(forHTTPHeaderField: "Authorization"), "Bearer acc"
        )
        let openedRequest = MockURLProtocol.recordedRequests[1]
        XCTAssertEqual(openedRequest.url?.path, "/p/abc123/api/opened-sessions")
        XCTAssertEqual(openedRequest.url?.query, "limit=50")
    }
}
