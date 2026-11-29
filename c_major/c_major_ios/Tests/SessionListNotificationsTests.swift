import XCTest
@testable import c_major_ios

/// The server-scope notification rules (design §5): `sessions_changed`
/// re-reads the session list under the current search,
/// `opened_sessions_changed` re-reads the opened list, a server-scope
/// `session_title` renames the row in place, and a reconnect re-reads both
/// lists once the subscription confirms again.
@MainActor
final class SessionListNotificationsTests: XCTestCase {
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

    // MARK: - Helpers

    /// Thread-safe per-path request counter the scripted handlers consult
    /// (all frame handling runs serially on the main actor, so a count
    /// read inside the handler identifies which pass the request belongs
    /// to).
    private final class RequestCounts: @unchecked Sendable {
        private let lock = NSLock()
        private var counts: [String: Int] = [:]

        func record(_ path: String) {
            lock.lock()
            defer { lock.unlock() }
            counts[path, default: 0] += 1
        }

        func count(_ path: String) -> Int {
            lock.lock()
            defer { lock.unlock() }
            return counts[path] ?? 0
        }
    }

    private func json(_ request: URLRequest, _ body: String) -> (HTTPURLResponse, Data) {
        let response = HTTPURLResponse(
            url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": "application/json"]
        )!
        return (response, Data(body.utf8))
    }

    private func sessionJSON(id: String, title: String) -> String {
        """
        {"session_id": "\(id)", "title": "\(title)", "default_provider": null,
         "default_workdir": null, "created_at": "2026-11-01T10:00:00.000Z",
         "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
         "last_turn_status": null, "last_turn_created_at": null}
        """
    }

    private func makeModel(transport: ReplayingWebSocketTransport) -> SessionListModel {
        SessionListModel(
            server: server, credential: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession(),
            transportFactory: { transport }
        )
    }

    private func waitUntil(
        timeout: TimeInterval = 5,
        _ condition: @escaping @MainActor () -> Bool
    ) async throws {
        let start = Date()
        while !condition() {
            if Date().timeIntervalSince(start) > timeout {
                XCTFail("condition not met within \(timeout)s")
                return
            }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
    }

    private static let hello = #"{"frame":"hello","version":"p","protocol":1}"#
    private static let serverAck = #"{"frame":"sub_ack","sub_id":"s1","scope":{"server":true}}"#

    /// Handler serving the session list, the opened list and session
    /// details. When `updatedSessions` is set, the session list content
    /// changes after its first read, so the notification-driven re-read
    /// observes the change another client made. `openedReads` carries one
    /// payload per opened-list read (capped at the last).
    private func installHandler(
        counts: RequestCounts,
        sessionReads: [[String]],
        openedReads: [String]
    ) {
        MockURLProtocol.handler = { [weak self] request in
            guard let self else {
                return (HTTPURLResponse(), Data())
            }
            let path = request.url?.path ?? ""
            counts.record(path)
            if path == "/api/sessions" {
                let readIndex = min(counts.count(path) - 1, sessionReads.count - 1)
                let items = sessionReads[max(readIndex, 0)].joined(separator: ",")
                let total = sessionReads[max(readIndex, 0)].count
                return self.json(request, #"{"items": [\#(items)], "total": \#(total)}"#)
            }
            if path == "/api/opened-sessions" {
                if request.httpMethod == "POST" {
                    return self.json(request, #"{"session_id": "cs_1", "opened_at": "2026-11-01T10:00:00.000Z"}"#)
                }
                let readIndex = min(counts.count(path) - 1, openedReads.count - 1)
                return self.json(request, openedReads[max(readIndex, 0)])
            }
            if path.hasPrefix("/api/sessions/") {
                // Session detail for an opened session outside the pages.
                let sessionID = path.split(separator: "/").last.map(String.init) ?? ""
                return self.json(request, self.sessionJSON(id: sessionID, title: "Detail"))
            }
            return self.json(request, #"{"error":{"code":"not_found","message":"no route"}}"#)
        }
    }

    // MARK: - Tests

    func testImmediateLoadIsNotRepeatedByFirstSubscription() async throws {
        let counts = RequestCounts()
        installHandler(
            counts: counts,
            sessionReads: [[sessionJSON(id: "cs_1", title: "First")]],
            openedReads: [#"{"items": [], "total": 0}"#]
        )
        let transport = ReplayingWebSocketTransport(scripts: [[Self.hello, Self.serverAck]])
        let model = makeModel(transport: transport)
        model.start(loadImmediately: true)
        try await waitUntil {
            model.connected && model.rows.count == 1 && !model.isLoading
        }
        XCTAssertEqual(counts.count("/api/sessions"), 1)
        XCTAssertEqual(counts.count("/api/opened-sessions"), 1)
        model.stop()
    }

    func testSessionsChangedRefetchesSessionListOnly() async throws {
        let counts = RequestCounts()
        installHandler(
            counts: counts,
            sessionReads: [
                [sessionJSON(id: "cs_1", title: "First")],
                [sessionJSON(id: "cs_1", title: "First"), sessionJSON(id: "cs_new", title: "Created elsewhere")],
            ],
            openedReads: [#"{"items": [], "total": 0}"#]
        )
        let transport = ReplayingWebSocketTransport(scripts: [[
            Self.hello,
            Self.serverAck,
            #"{"frame":"sessions_changed","action":"created","session_id":"cs_new"}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.rows.count == 2 }

        XCTAssertEqual(counts.count("/api/sessions"), 2, "the notification re-reads the session list")
        XCTAssertEqual(counts.count("/api/opened-sessions"), 1, "the opened list is not part of this notification")
        XCTAssertEqual(model.rows.map { $0.session.sessionID }, ["cs_1", "cs_new"])
        model.stop()
    }

    func testOpenedSessionsChangedRefetchesOpenedListOnly() async throws {
        let counts = RequestCounts()
        installHandler(
            counts: counts,
            sessionReads: [[
                sessionJSON(id: "cs_1", title: "First"),
                sessionJSON(id: "cs_2", title: "Second"),
            ]],
            openedReads: [
                #"{"items": [], "total": 0}"#,
                #"{"items": [{"session_id": "cs_1", "opened_at": "2026-11-01T12:00:00.000Z"}], "total": 1}"#,
            ]
        )
        let transport = ReplayingWebSocketTransport(scripts: [[
            Self.hello,
            Self.serverAck,
            #"{"frame":"opened_sessions_changed","action":"registered","session_id":"cs_1","opened_at":"2026-11-01T12:00:00.000Z"}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil {
            model.rows.first?.session.sessionID == "cs_1" && model.rows.first?.openedAt != nil
        }

        XCTAssertEqual(counts.count("/api/opened-sessions"), 2, "the notification re-reads the opened list")
        XCTAssertEqual(counts.count("/api/sessions"), 1, "the session list is not part of this notification")
        XCTAssertEqual(model.rows.map { $0.session.sessionID }, ["cs_1", "cs_2"], "the opened session leads")
        model.stop()
    }

    func testOpenedStatusChangesWhileListRemainsVisible() async throws {
        let counts = RequestCounts()
        let completed = sessionJSON(id: "cs_1", title: "Work")
            .replacingOccurrences(of: "\"last_turn_status\": null", with: "\"last_turn_status\": \"completed\"")
        let running = completed.replacingOccurrences(
            of: "\"last_turn_status\": \"completed\"",
            with: "\"last_turn_status\": \"running\""
        )
        installHandler(
            counts: counts,
            sessionReads: [[completed]],
            openedReads: [
                "{\"items\": [{\"session_id\": \"cs_1\", \"opened_at\": \"2026-11-01T12:00:00.000Z\", \"session\": \(completed)}], \"total\": 1}",
                "{\"items\": [{\"session_id\": \"cs_1\", \"opened_at\": \"2026-11-01T12:00:00.000Z\", \"session\": \(running)}], \"total\": 1}",
            ]
        )
        let transport = ReplayingWebSocketTransport(scripts: [[Self.hello, Self.serverAck]])
        let model = SessionListModel(
            server: server, credential: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession(),
            transportFactory: { transport }, statusRefreshInterval: .milliseconds(200)
        )
        model.start()
        try await waitUntil { model.rows.first?.session.lastTurnStatus == "completed" }
        try await waitUntil { model.rows.first?.session.lastTurnStatus == "running" }
        XCTAssertGreaterThanOrEqual(counts.count("/api/opened-sessions"), 2)
        model.stop()
    }

    func testSessionTitleFrameRenamesRowInPlace() async throws {
        let counts = RequestCounts()
        installHandler(
            counts: counts,
            sessionReads: [[
                sessionJSON(id: "cs_1", title: "First"),
                sessionJSON(id: "cs_2", title: "Second"),
            ]],
            openedReads: [#"{"items": [], "total": 0}"#]
        )
        let transport = ReplayingWebSocketTransport(scripts: [[
            Self.hello,
            Self.serverAck,
            #"{"frame":"session_title","session_id":"cs_1","title":"Renamed elsewhere","source":"user"}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil {
            model.rows.first(where: { $0.session.sessionID == "cs_1" })?.session.title == "Renamed elsewhere"
        }

        XCTAssertEqual(counts.count("/api/sessions"), 1, "a rename never refetches the lists")
        XCTAssertEqual(counts.count("/api/opened-sessions"), 1)
        XCTAssertEqual(
            model.rows.map { $0.session.sessionID },
            ["cs_1", "cs_2"],
            "the row keeps its position"
        )
        model.stop()
    }

    func testReconnectRefetchesBothLists() async throws {
        let counts = RequestCounts()
        installHandler(
            counts: counts,
            sessionReads: [[sessionJSON(id: "cs_1", title: "First")]],
            openedReads: [#"{"items": [], "total": 0}"#]
        )
        let transport = ReplayingWebSocketTransport(scripts: [
            [Self.hello, Self.serverAck, ""],  // the connection drops
            [Self.hello, Self.serverAck],
        ])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil(timeout: 15) {
            counts.count("/api/sessions") >= 2 && counts.count("/api/opened-sessions") >= 2
        }
        XCTAssertTrue(model.connected, "the reconnect re-established the subscription")
        XCTAssertEqual(counts.count("/api/sessions"), 2)
        XCTAssertEqual(counts.count("/api/opened-sessions"), 2)
        model.stop()
    }
}
