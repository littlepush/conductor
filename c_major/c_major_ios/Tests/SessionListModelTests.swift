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

    func testReloadPublishesSessionPageBeforeOpenedListFinishes() async throws {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if request.url?.path == "/api/opened-sessions" {
                Thread.sleep(forTimeInterval: 1)
                return (response, Data(#"{"items": [], "total": 0}"#.utf8))
            }
            return (response, Data("""
            {"items": [{"session_id": "cs_1", "title": "Ready", "default_provider": null,
              "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
              "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
              "last_turn_status": null, "last_turn_created_at": null}], "total": 1}
            """.utf8))
        }
        let model = makeModel()
        let loading = Task { await model.reload() }
        let start = Date()
        while model.rows.isEmpty, Date().timeIntervalSince(start) < 0.8 {
            try await Task.sleep(nanoseconds: 50_000_000)
        }

        XCTAssertTrue(model.isLoading)
        XCTAssertEqual(model.rows.map(\.session.title), ["Ready"])

        await loading.value
        XCTAssertFalse(model.isLoading)
        XCTAssertEqual(model.rows.map(\.session.title), ["Ready"])
    }

    func testOpenedStatusSurvivesWhenSessionPageArrivesLater() async {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            let status = request.url?.path == "/api/sessions" ? "completed" : "running"
            if request.url?.path == "/api/sessions" {
                Thread.sleep(forTimeInterval: 0.5)
            }
            let session = """
            {"session_id":"cs_1","title":"Current","default_provider":null,
             "default_workdir":null,"created_at":"2026-11-01T10:00:00.000Z",
             "updated_at":"2026-11-01T10:00:00.000Z","active_turn":null,
             "last_turn_status":"\(status)","last_turn_created_at":null}
            """
            let body = request.url?.path == "/api/sessions"
                ? "{\"items\":[\(session)],\"total\":1}"
                : "{\"items\":[{\"session_id\":\"cs_1\",\"opened_at\":\"2026-11-01T12:00:00.000Z\",\"session\":\(session)}],\"total\":1}"
            return (response, Data(body.utf8))
        }
        let model = makeModel()
        await model.reload()
        XCTAssertEqual(model.rows.count, 1)
        XCTAssertEqual(model.rows[0].session.lastTurnStatus, "running")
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

    func testOpenedSummariesAvoidIndividualDetailRequests() async {
        let detailCount = RequestCounter()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            func session(_ id: String) -> String {
                """
                {"session_id": "\(id)", "title": "\(id)", "default_provider": null,
                 "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
                 "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
                 "last_turn_status": null, "last_turn_created_at": null}
                """
            }
            let body: String
            if path == "/api/sessions" {
                body = #"{"items": [\#(session("cs_page"))], "total": 1}"#
            } else if path == "/api/opened-sessions" {
                XCTAssertTrue(request.url?.query?.contains("include=session") ?? false)
                body = #"{"items": [{"session_id": "cs_open", "opened_at": "2026-11-01T12:00:00.000Z", "session": \#(session("cs_open"))}], "total": 1}"#
            } else {
                detailCount.increment()
                body = #"{"error":{"code":"not_found","message":"no route"}}"#
            }
            return (response, Data(body.utf8))
        }

        let model = makeModel()
        await model.reload()
        XCTAssertEqual(model.rows.map { $0.session.sessionID }, ["cs_open", "cs_page"])
        XCTAssertEqual(detailCount.value, 0)
    }

    func testReloadWaitsForPageBeforeFetchingOpenedDetails() async {
        let detailCount = RequestCounter()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if path == "/api/sessions" {
                Thread.sleep(forTimeInterval: 0.2)
                return (response, Data("""
                {"items": [{"session_id": "cs_1", "title": "Ready", "default_provider": null,
                  "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
                  "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
                  "last_turn_status": null, "last_turn_created_at": null}], "total": 1}
                """.utf8))
            }
            if path == "/api/opened-sessions" {
                return (response, Data(#"{"items": [{"session_id": "cs_1", "opened_at": "2026-11-01T12:00:00.000Z"}], "total": 1}"#.utf8))
            }
            detailCount.increment()
            return (response, Data(#"{"error":{"code":"not_found","message":"no route"}}"#.utf8))
        }

        let model = makeModel()
        await model.reload()
        XCTAssertEqual(model.rows.map(\.session.sessionID), ["cs_1"])
        XCTAssertEqual(detailCount.value, 0)
    }

    /// An older server may omit session summaries. Its opened sessions
    /// outside the first page still appear through detail requests.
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

    /// Review finding (design phase 2): with a search active, the home
    /// shows exactly what the server matched for the query — an opened
    /// session outside the matched pages must not be pulled by detail and
    /// must not appear among the rows.
    func testSearchShowsOnlyMatchedSessionsWithoutOpenedExtras() async throws {
        let detailCount = RequestCounter()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            func sessionJSON(id: String, title: String) -> String {
                """
                {"session_id": "\(id)", "title": "\(title)", "default_provider": null,
                 "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
                 "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
                 "last_turn_status": null, "last_turn_created_at": null}
                """
            }
            if path == "/api/sessions" {
                let searching = request.url?.query?.contains("q=gif") ?? false
                let items = searching
                    ? sessionJSON(id: "cs_match", title: "GIF exporter")
                    : sessionJSON(id: "cs_1", title: "First")
                return json(#"{"items": [\#(items)], "total": 1}"#)
            }
            if path == "/api/opened-sessions" {
                if request.httpMethod == "POST" {
                    return json(#"{"session_id": "cs_1", "opened_at": "2026-11-01T10:00:00.000Z"}"#)
                }
                return json(#"{"items": [{"session_id": "cs_hidden", "opened_at": "2026-11-01T12:00:00.000Z"}], "total": 1}"#)
            }
            if path == "/api/sessions/cs_hidden" {
                detailCount.increment()
                return json(sessionJSON(id: "cs_hidden", title: "Hidden opened session"))
            }
            return json(#"{"error":{"code":"not_found","message":"no route"}}"#)
        }
        let model = makeModel()
        // Without a search the whole opened list shows — cs_hidden is
        // pulled by detail and leads the rows.
        await model.reload()
        XCTAssertEqual(model.rows.map { $0.session.sessionID }, ["cs_hidden", "cs_1"])
        XCTAssertNil(model.loadedQuery)
        let detailCountBeforeSearch = detailCount.value

        // With a search: only the matched session shows, no detail fetch
        // for the opened session outside the matched set.
        model.searchText = "gif"
        XCTAssertNil(model.loadedQuery, "old rows are identifiable while the new query is pending")
        await model.refreshSessions()
        XCTAssertEqual(model.rows.map { $0.session.sessionID }, ["cs_match"], "the search result carries no non-matching opened rows")
        XCTAssertEqual(model.loadedQuery, "gif")
        XCTAssertEqual(detailCount.value, detailCountBeforeSearch, "no detail fetch for opened sessions outside the matched set")
        XCTAssertFalse(model.canLoadMore)

        // Clearing the search brings the pulled opened row back.
        model.searchText = ""
        await model.reload()
        XCTAssertEqual(model.rows.map { $0.session.sessionID }, ["cs_hidden", "cs_1"])
        XCTAssertNil(model.loadedQuery)
    }

    /// Review finding (design phase 2): the load-more availability follows
    /// the paging progress, not the row count — the pulled opened sessions
    /// inflate the rows but never count toward `total`.
    func testLoadMoreAvailabilityTracksPagingProgressNotRowCount() async throws {
        let pageTotal = 100
        let openedTotal = 60
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            func sessionJSON(id: String) -> String {
                """
                {"session_id": "\(id)", "title": "\(id)", "default_provider": null,
                 "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
                 "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
                 "last_turn_status": null, "last_turn_created_at": null}
                """
            }
            if path == "/api/sessions" {
                let items = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
                let limit = items.first { $0.name == "limit" }.flatMap { Int($0.value ?? "") } ?? 50
                let offset = items.first { $0.name == "offset" }.flatMap { Int($0.value ?? "") } ?? 0
                let end = min(offset + limit, pageTotal)
                let entries = (offset..<end).map { sessionJSON(id: "cs_page_\($0)") }.joined(separator: ",")
                return json(#"{"items": [\#(entries)], "total": \#(pageTotal)}"#)
            }
            if path == "/api/opened-sessions" {
                if request.httpMethod == "POST" {
                    return json(#"{"session_id": "cs_page_0", "opened_at": "2026-11-01T10:00:00.000Z"}"#)
                }
                let entries = (0..<openedTotal).map { #"{"session_id": "cs_open_\#($0)", "opened_at": "2026-11-01T12:00:00.000Z"}"# }.joined(separator: ",")
                return json(#"{"items": [\#(entries)], "total": \#(openedTotal)}"#)
            }
            if path.hasPrefix("/api/sessions/cs_open_") {
                let sessionID = path.split(separator: "/").last.map(String.init) ?? ""
                return json(sessionJSON(id: sessionID))
            }
            return json(#"{"error":{"code":"not_found","message":"no route"}}"#)
        }
        let model = makeModel()
        await model.reload()
        // 50 paged rows + 60 pulled opened rows — the row count exceeds
        // total, yet half the pages remain unopened.
        XCTAssertEqual(model.rows.count, 110)
        XCTAssertTrue(model.canLoadMore, "50 of 100 paged sessions loaded — load more stays available")
        await model.loadMore()
        XCTAssertEqual(model.rows.count, 160)
        XCTAssertFalse(model.canLoadMore, "all pages loaded — load more retires")
    }
}

/// Thread-safe counter for request counts read inside mock handlers.
private final class RequestCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    func increment() {
        lock.withLock { count += 1 }
    }
    var value: Int {
        lock.withLock { count }
    }
}

extension NSLock {
    fileprivate func withLock<T>(_ body: () -> T) -> T {
        lock()
        defer { unlock() }
        return body()
    }
}
