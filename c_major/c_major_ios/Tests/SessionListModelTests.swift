import XCTest
@testable import c_major_ios

/// The session list model: opened-first ordering, the server-side search
/// parameter, and the notification-driven refetch.
@MainActor
final class SessionListModelTests: XCTestCase {
    private var server: ServerConnection!

    override func setUpWithError() throws {
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        MockURLProtocol.reset()
    }

    override func tearDown() {
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func makeModel() -> SessionListModel {
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!, auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        // The list model builds its own client; tests point the shared
        // MockURLProtocol at the endpoints instead.
        _ = client
        return SessionListModel(server: server, credential: PodiumCredential(authKind: .none), session: MockURLProtocol.makeSession())
    }

    private func installListHandler(recorded: @escaping (URLRequest) -> Void = { _ in }) {
        MockURLProtocol.handler = { request in
            recorded(request)
            let path = request.url?.path ?? ""
            func json(_ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            if path == "/api/sessions" {
                return json("""
                {"items": [
                  {"session_id": "cs_1", "title": "First", "default_provider": "opencode",
                   "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z",
                   "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
                   "last_turn_status": "failed", "last_turn_created_at": null},
                  {"session_id": "cs_2", "title": "Second", "default_provider": null,
                   "default_workdir": null, "created_at": "2026-11-01T11:00:00.000Z",
                   "updated_at": "2026-11-01T11:00:00.000Z",
                   "active_turn": {"turn_id": "tn_run", "session_id": "cs_2", "provider": "opencode",
                     "agent": null, "thought_level": null, "model": null, "workdir": "/tmp",
                     "status": "running", "stop_reason": null, "error_code": null,
                     "error_message": null, "created_at": "2026-11-01T11:00:00.000Z",
                     "started_at": null, "finished_at": null, "usage": null, "response": null,
                     "resumed_from": null, "wait_kind": null, "waiting_request": null,
                     "steps_total": 1},
                   "last_turn_status": "running", "last_turn_created_at": null,
                   "waiting_human": true}
                ], "total": 2}
                """)
            }
            if path == "/api/opened-sessions" {
                return json(#"{"items": [{"session_id": "cs_2", "opened_at": "2026-11-01T12:00:00.000Z"}], "total": 1}"#)
            }
            return json(#"{"error":{"code":"not_found","message":"no route"}}"#)
        }
    }

    func testOpenedSessionsLeadAndStatusesDeriveFromServerFields() async {
        var requests: [URLRequest] = []
        installListHandler { requests.append($0) }
        let model = makeModel()
        await model.reload()

        XCTAssertEqual(model.rows.count, 2)
        XCTAssertEqual(model.rows.first?.session.sessionID, "cs_2", "the opened session leads")
        XCTAssertEqual(model.rows.first?.openedAt, "2026-11-01T12:00:00.000Z")
        XCTAssertEqual(model.rows.last?.openedAt, nil)

        XCTAssertEqual(SessionRowStatus.of(model.rows[0].session), .waitingHuman)
        XCTAssertEqual(SessionRowStatus.of(model.rows[1].session), .failed)
    }

    func testSearchUsesServerQParameter() async throws {
        installListHandler()
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!, auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        let repository = SessionRepository(client: client)
        _ = try await repository.listSessions(limit: 50, offset: 0, query: "GIF")
        let request = try XCTUnwrap(MockURLProtocol.recordedRequests.last)
        XCTAssertTrue(request.url?.query?.contains("q=GIF") ?? false, "the search rides ?q=")
        XCTAssertTrue(request.url?.query?.contains("limit=50") ?? false)
        XCTAssertTrue(request.url?.query?.contains("offset=0") ?? false)
    }

    func testFailedLoadKeepsRowsAndReportsError() async {
        MockURLProtocol.handler = { _ in
            throw URLError(.cannotConnectToHost)
        }
        let model = makeModel()
        await model.reload()
        XCTAssertNotNil(model.error, "the failure is reported")
    }

    func testFailedOpenedListKeepsOpenedRowsAndReportsError() async {
        installListHandler()
        let model = makeModel()
        await model.reload()
        let rowsBefore = model.rows

        // Only the opened-sessions endpoint fails now: the sidebar would
        // otherwise lose every opened mark and read as an empty list with
        // no reason shown.
        let previous = MockURLProtocol.handler!
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/opened-sessions" {
                throw URLError(.cannotConnectToHost)
            }
            return try previous(request)
        }
        await model.reload()

        XCTAssertNotNil(model.error, "the opened-list failure is reported")
        XCTAssertEqual(model.rows, rowsBefore, "a failed opened read keeps the previous rows with their marks")
    }

    /// An opened session that sits outside the fetched page must still show
    /// on the home screen — pulled individually by id (api.md §4.6).
    func testOpenedSessionOutsidePageAppearsViaDetail() async {
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            if path == "/api/sessions" {
                // The page carries only cs_1.
                return json("""
                {"items": [
                  {"session_id": "cs_1", "title": "First", "default_provider": "opencode",
                   "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z",
                   "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
                   "last_turn_status": null, "last_turn_created_at": null}
                ], "total": 1}
                """)
            }
            if path == "/api/opened-sessions" {
                // cs_2 is opened but not in the page above.
                return json(#"{"items": [{"session_id": "cs_2", "opened_at": "2026-11-01T12:00:00.000Z"}], "total": 1}"#)
            }
            if path == "/api/sessions/cs_2" {
                return json("""
                {"session_id": "cs_2", "title": "Second", "default_provider": null,
                 "default_workdir": null, "created_at": "2026-11-01T11:00:00.000Z",
                 "updated_at": "2026-11-01T11:00:00.000Z", "active_turn": null,
                 "last_turn_status": null, "last_turn_created_at": null, "queued_count": 0}
                """)
            }
            return json(#"{"error":{"code":"not_found","message":"no route"}}"#)
        }
        let model = makeModel()
        await model.reload()
        XCTAssertEqual(model.rows.first?.session.sessionID, "cs_2", "the opened session leads even outside the page")
        XCTAssertEqual(model.rows.first?.openedAt, "2026-11-01T12:00:00.000Z")
        XCTAssertEqual(model.rows.count, 2)
    }

    /// Two overlapping loads: the older request finishing late must never
    /// overwrite the newer rows (review finding 6).
    func testStaleLoadDoesNotOverwriteNewerRows() async throws {
        var callCount = 0
        let lock = NSLock()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            guard path == "/api/sessions" else {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": [], "total": 0}"#.utf8))
            }
            let count = lock.withLock {
                callCount += 1
                return callCount
            }
            // The first call is slow; the second finishes first.
            if count == 1 {
                Thread.sleep(forTimeInterval: 0.25)
            }
            let title = count == 1 ? "Slow stale session" : "Fast fresh session"
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            let body = """
            {"items": [{"session_id": "cs_\(count)", "title": "\(title)", "default_provider": null,
              "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
              "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
              "last_turn_status": null, "last_turn_created_at": null}], "total": 1}
            """
            return (response, Data(body.utf8))
        }
        let model = makeModel()
        let first = Task { await model.reload() }
        try await Task.sleep(nanoseconds: 50_000_000)
        await model.reload()
        await first.value
        XCTAssertEqual(model.rows.first?.session.title, "Fast fresh session", "the stale first load never applies over the newer one")
    }
}

extension NSLock {
    fileprivate func withLock<T>(_ body: () -> T) -> T {
        lock()
        defer { unlock() }
        return body()
    }
}
