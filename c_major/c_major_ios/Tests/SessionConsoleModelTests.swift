import XCTest
@testable import c_major_ios

/// The console orchestration: subscribe first, then load; frames that
/// arrive during the load are buffered and merged afterwards; reconnects
/// refill missed events by `after_seq` without clearing what is shown.
@MainActor
final class SessionConsoleModelTests: XCTestCase {
    private let sessionID = "cs_1"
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

    /// REST handler covering the history endpoints with a tiny session:
    /// one completed turn (messages + jobs + snapshot) and one running turn.
    private func installHistoryHandler(eventsPage: String = "[]") {
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ status: Int, _ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            switch path {
            case "/api/sessions/cs_1/turns":
                return json(200, """
                {"items": [
                  {"turn_id": "tn_done", "session_id": "cs_1", "provider": "opencode", "agent": null,
                   "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
                   "stop_reason": null, "error_code": null, "error_message": null,
                   "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null,
                   "usage": null, "response": "done", "resumed_from": null, "wait_kind": null,
                   "waiting_request": null, "steps_total": 1}
                ], "total": 1}
                """)
            case "/api/sessions/cs_1/messages":
                return json(200, """
                {"items": [
                  {"id": 1, "turn_id": "tn_done", "session_id": "cs_1", "message_id": "m1",
                   "role": "user", "subagent": null, "origin": "podium",
                   "content": [{"type": "text", "text": "hi"}], "text": "hi",
                   "synthetic_message_id": false, "started_at": "2026-11-01T10:00:01.000Z",
                   "ended_at": null, "job_id": null, "request_id": null}
                ], "total": 1}
                """)
            case "/api/sessions/cs_1/turns/tn_done/jobs":
                return json(200, #"{"items": [], "total": 0}"#)
            case "/api/sessions/cs_1/turns/tn_done/snapshot":
                return json(200, #"{"tool_calls": [], "usage": [], "human_requests": []}"#)
            case "/api/sessions/cs_1/queue":
                return json(200, #"{"items": [], "total": 0}"#)
            case "/api/sessions/cs_1":
                return json(200, """
                {"session_id": "cs_1", "title": "Test session", "default_provider": "opencode",
                 "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z",
                 "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
                 "last_turn_status": "completed", "last_turn_created_at": null, "queued_count": 0}
                """)
            case "/api/opened-sessions":
                if request.httpMethod == "POST" {
                    return json(200, #"{"session_id": "cs_1", "opened_at": "2026-11-01T10:00:00.000Z"}"#)
                }
                return json(200, #"{"items": [], "total": 0}"#)
            default:
                return json(404, #"{"error":{"code":"not_found","message":"no route"}}"#)
            }
        }
        _ = eventsPage
    }

    private func makeModel(transport: ReplayingWebSocketTransport) -> SessionConsoleModel {
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!, auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        let channel = SessionChannel(
            server: server, credential: PodiumCredential(authKind: .none), target: .session(sessionID),
            transportFactory: { transport }
        )
        return SessionConsoleModel(
            server: server, sessionID: sessionID,
            repository: SessionRepository(client: client), channel: channel
        )
    }

    /// Polls a main-actor condition with a deadline, so tests wait for the
    /// async load loop instead of sleeping fixed amounts.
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

    func testSubscribeThenLoadMergesBufferedFramesWithoutDuplicates() async throws {
        installHistoryHandler()
        // The first connection replays: handshake, then a turn frame that
        // arrives *during* the REST load (buffered), then it stays live.
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
            #"{"frame":"turn","turn_id":"tn_done","turn":{"turn_id":"tn_done","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"completed","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:00:00.000Z","started_at":null,"finished_at":null,"usage":null,"response":"done","resumed_from":null,"wait_kind":null,"waiting_request":null,"steps_total":1}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.phase == .live }
        try await waitUntil { model.state.turns["tn_done"] != nil }

        // The buffered frame carried the same turn the REST load brought:
        // exactly one copy survives the merge.
        let entry = try XCTUnwrap(model.state.turns["tn_done"])
        XCTAssertEqual(model.state.order, ["tn_done"])
        XCTAssertEqual(entry.messages.count, 1)
        XCTAssertEqual(model.state.title, "Test session")
        XCTAssertEqual(transport.sent.first, SessionChannel.encodeSubscribe(target: .session("cs_1")), "subscribe went out before anything else")
        model.stop()
    }

    func testLiveChunkFramesStreamAfterLoad() async throws {
        installHistoryHandler()
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
            // Loaded turn arrives as frames after the REST responses.
            #"{"frame":"turn","turn_id":"tn_done","turn":{"turn_id":"tn_done","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"completed","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:00:00.000Z","started_at":null,"finished_at":null,"usage":null,"response":"done","resumed_from":null,"wait_kind":null,"waiting_request":null,"steps_total":1}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.phase == .live }
        try await waitUntil { model.state.turns["tn_done"] != nil }
        XCTAssertEqual(model.state.turns["tn_done"]?.messages.first?.text, "hi")
        model.stop()
    }

    func testReconnectRefillsEventsWithoutClearingState() async throws {
        installHistoryHandler()
        let runningTurnFrame = #"{"frame":"turn","turn_id":"tn_run","turn":{"turn_id":"tn_run","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"running","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:05:00.000Z","started_at":null,"finished_at":null,"usage":null,"response":null,"resumed_from":null,"wait_kind":null,"waiting_request":null,"steps_total":1}}"#

        // Script 1: handshake, then the drop (empty entry).
        // Script 2: handshake again for the reconnect.
        let transport = ReplayingWebSocketTransport(scripts: [
            [
                #"{"frame":"hello","version":"p","protocol":1}"#,
                #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
                runningTurnFrame,
                "", // drop
            ],
            [
                #"{"frame":"hello","version":"p","protocol":1}"#,
                #"{"frame":"sub_ack","sub_id":"s2","scope":{"session_id":"cs_1"}}"#,
            ],
        ])
        // The running turn's events: initial replay page (after_seq=0) with
        // seq 1, and after the reconnect the refill page carries the missed
        // seq 2 event.
        var eventsRequested: [String] = []
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions/cs_1/turns/tn_run/events" {
                eventsRequested.append(request.url?.query ?? "")
                let query = request.url?.query ?? ""
                if query.contains("after_seq=0") {
                    let response = HTTPURLResponse(
                        url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                        headerFields: ["Content-Type": "application/json"]
                    )!
                    // REST items wrap the baton envelope under `payload`; the
                    // body rides in payload.data (api.md §5).
                    return (response, Data(#"{"items": [{"seq": 1, "event_id": "e1", "turn_id": "tn_run", "session_id": "cs_1", "event": "tool_call", "ts": "t", "job_id": "jb_1", "step_id": null, "payload": {"event_id": "e1", "event": "tool_call", "ts": "t", "subagent": null, "data": {"tool_call_id": "t1", "name": "Read", "status": "pending", "action": "read"}}}]}"#.utf8))
                }
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": [{"seq": 2, "event_id": "e2", "turn_id": "tn_run", "session_id": "cs_1", "event": "tool_call", "ts": "t", "job_id": "jb_1", "step_id": null, "payload": {"event_id": "e2", "event": "tool_call", "ts": "t", "subagent": null, "data": {"tool_call_id": "t1", "name": "Read", "status": "success", "action": "read"}}}]}"#.utf8))
            }
            // The turns list must include the running turn so the refill
            // loop sees it (merge keeps one copy).
            if request.url?.path == "/api/sessions/cs_1/turns" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": [{"turn_id": "tn_run", "session_id": "cs_1", "provider": "opencode", "agent": null, "thought_level": null, "model": null, "workdir": "/tmp", "status": "running", "stop_reason": null, "error_code": null, "error_message": null, "created_at": "2026-11-01T10:05:00.000Z", "started_at": null, "finished_at": null, "usage": null, "response": null, "resumed_from": null, "wait_kind": null, "waiting_request": null, "steps_total": 1}], "total": 1}"#.utf8))
            }
            // The running turn's job list (empty; the load aborts without it).
            if request.url?.path == "/api/sessions/cs_1/turns/tn_run/jobs" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": [], "total": 0}"#.utf8))
            }
            if let fallback {
                return try fallback(request)
            }
            throw URLError(.unsupportedURL)
        }

        let model = makeModel(transport: transport)
        model.start()
        // First load: the running turn replayed its events from zero.
        try await waitUntil { model.state.turns["tn_run"]?.toolCalls.first?.toolCallID == "t1" }
        XCTAssertEqual(model.state.turns["tn_run"]?.toolCalls.first?.status, "pending")

        // Drop + reconnect: the refill page brings seq 2, the tool call
        // record is replaced in place — nothing is cleared, nothing doubled.
        try await waitUntil(timeout: 10) { model.state.turns["tn_run"]?.toolCalls.first?.status == "success" }
        XCTAssertEqual(model.state.turns["tn_run"]?.toolCalls.count, 1)
        XCTAssertEqual(model.phase, .live)
        XCTAssertTrue(eventsRequested.contains("after_seq=0&limit=500"))
        XCTAssertTrue(eventsRequested.contains("after_seq=1&limit=500"), "the reconnect refilled from the per-turn cursor")
        model.stop()
    }

    func testNetworkErrorDuringLoadKeepsPartialStateAndAllowsRetry() async throws {
        // History endpoints fail; the console surfaces an error but the
        // frames keep flowing and nothing gets cleared.
        MockURLProtocol.handler = { request in
            throw URLError(.cannotConnectToHost)
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
            #"{"frame":"turn","turn_id":"tn_live","turn":{"turn_id":"tn_live","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"running","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:05:00.000Z","started_at":null,"finished_at":null,"usage":null,"response":null,"resumed_from":null,"wait_kind":null,"waiting_request":null,"steps_total":1}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.loadError != nil }
        // The buffered frame applied even though the REST load failed.
        try await waitUntil { model.state.turns["tn_live"] != nil }
        XCTAssertEqual(model.phase, .live)
        model.stop()
    }

    func testStopTurnSendsCancelAndSurfaces409Quietly() async throws {
        installHistoryHandler()
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions/cs_1/turns/tn_done/cancel" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 409, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"error":{"code":"turn_not_cancellable","message":"not in flight"}}"#.utf8))
            }
            if let fallback {
                return try fallback(request)
            }
            throw URLError(.unsupportedURL)
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.state.turns["tn_done"] != nil }
        await model.stopTurn()
        XCTAssertNil(model.actionError, "a finished turn cannot be cancelled — not an error")
        // A real cancel returns 202 and the state waits for the frame.
        model.stop()
    }

    func testSubmitHumanAnswerFailureReturnsFalseAndUnlocks() async throws {
        installHistoryHandler()
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions/cs_1/turns/tn_done/human-input" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 409, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"error":{"code":"not_waiting","message":"already handled"}}"#.utf8))
            }
            if let fallback {
                return try fallback(request)
            }
            throw URLError(.unsupportedURL)
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.state.turns["tn_done"] != nil }
        let success = await model.submitHumanAnswer(.text("late answer"), turnID: "tn_done")
        XCTAssertFalse(success, "a rejected submission reports failure so the UI keeps the sheet open")
        XCTAssertTrue(model.busyActions.isEmpty, "the answering lock releases after the failure")
        model.stop()
    }

    /// A turn created while offline: the reconnect must treat it as new and
    /// load its jobs — the review found the known-check always passed
    /// because the fresh list had already been written into the state.
    func testReconnectLoadsJobsForTurnsCreatedWhileOffline() async throws {
        installHistoryHandler()
        let runningTurnFrame = #"{"frame":"turn","turn_id":"tn_run","turn":{"turn_id":"tn_run","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"running","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:05:00.000Z","started_at":null,"finished_at":null,"usage":null,"response":null,"resumed_from":null,"wait_kind":null,"waiting_request":null,"steps_total":1}}"#
        var turnsCallCount = 0
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            if path == "/api/sessions/cs_1/turns" {
                turnsCallCount += 1
                // Second fetch happens on the reconnect: a new turn exists.
                let includesNew = turnsCallCount >= 2
                let newTurn = """
                ,{"turn_id": "tn_new", "session_id": "cs_1", "provider": "opencode", "agent": null, "thought_level": null, "model": null, "workdir": "/tmp", "status": "running", "stop_reason": null, "error_code": null, "error_message": null, "created_at": "2026-11-01T10:08:00.000Z", "started_at": null, "finished_at": null, "usage": null, "response": null, "resumed_from": null, "wait_kind": null, "waiting_request": null, "steps_total": 1}
                """
                let items = "[{\"turn_id\": \"tn_run\", \"session_id\": \"cs_1\", \"provider\": \"opencode\", \"agent\": null, \"thought_level\": null, \"model\": null, \"workdir\": \"/tmp\", \"status\": \"running\", \"stop_reason\": null, \"error_code\": null, \"error_message\": null, \"created_at\": \"2026-11-01T10:05:00.000Z\", \"started_at\": null, \"finished_at\": null, \"usage\": null, \"response\": null, \"resumed_from\": null, \"wait_kind\": null, \"waiting_request\": null, \"steps_total\": 1}\(includesNew ? newTurn : "")]"
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data("{\"items\": \(items), \"total\": \(includesNew ? 2 : 1)}".utf8))
            }
            if path == "/api/sessions/cs_1/turns/tn_new/jobs" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": [{"job_id": "jb_new", "turn_id": "tn_new", "session_id": "cs_1", "kind": "step", "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null, "status": "waiting_human", "error_code": null, "error_message": null, "created_at": "2026-11-01T10:08:00.000Z", "started_at": null, "finished_at": null, "wait_kind": "declared", "waiting_request": {"kind": "input", "title": "Notes?", "description": "", "options": []}, "step_type": "human"}], "total": 1}"#.utf8))
            }
            if path == "/api/sessions/cs_1/turns/tn_new/events" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": []}"#.utf8))
            }
            if let fallback {
                return try fallback(request)
            }
            throw URLError(.unsupportedURL)
        }
        let transport = ReplayingWebSocketTransport(scripts: [
            [
                #"{"frame":"hello","version":"p","protocol":1}"#,
                #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
                runningTurnFrame,
                "", // drop
            ],
            [
                #"{"frame":"hello","version":"p","protocol":1}"#,
                #"{"frame":"sub_ack","sub_id":"s2","scope":{"session_id":"cs_1"}}"#,
            ],
        ])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.state.turns["tn_run"] != nil }
        // Reconnect happens after the drop; tn_new appears with its jobs.
        try await waitUntil(timeout: 10) { model.state.turns["tn_new"]?.jobs.isEmpty == false }
        let newEntry = try XCTUnwrap(model.state.turns["tn_new"])
        XCTAssertEqual(newEntry.jobs.first?.jobID, "jb_new")
        XCTAssertEqual(newEntry.turn.waitKind, "declared", "the waiting state of the offline-created turn is present")
        model.stop()
    }

    func testWaitingKeyChangesForADeclaredWaitWithoutRequestID() async throws {
        // Declared text waits carry no request_id, so the old observation
        // key (the request id) never changed and the composer never
        // re-synced. The key must fold the turn and the wait kind in.
        installHistoryHandler()
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions/cs_1/turns" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": [{"turn_id": "tn_new", "session_id": "cs_1", "provider": "opencode", "agent": null, "thought_level": null, "model": null, "workdir": "/tmp", "status": "running", "stop_reason": null, "error_code": null, "error_message": null, "created_at": "2026-11-01T10:08:00.000Z", "started_at": null, "finished_at": null, "usage": null, "response": null, "resumed_from": null, "wait_kind": null, "waiting_request": null, "steps_total": 1}], "total": 1}"#.utf8))
            }
            if request.url?.path == "/api/sessions/cs_1/turns/tn_new/jobs" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": [{"job_id": "jb_new", "turn_id": "tn_new", "session_id": "cs_1", "kind": "step", "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null, "status": "waiting_human", "error_code": null, "error_message": null, "created_at": "2026-11-01T10:08:00.000Z", "started_at": null, "finished_at": null, "wait_kind": "declared", "waiting_request": {"kind": "input", "title": "Notes?", "description": "", "options": []}, "step_type": "human"}], "total": 1}"#.utf8))
            }
            if request.url?.path == "/api/sessions/cs_1/turns/tn_new/events" {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"items": []}"#.utf8))
            }
            if let fallback {
                return try fallback(request)
            }
            throw URLError(.unsupportedURL)
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        XCTAssertEqual(model.waitingKey, "", "no wait before the load — the key is empty")
        try await waitUntil(timeout: 10) { model.state.turns["tn_new"]?.jobs.isEmpty == false }
        XCTAssertEqual(model.waitingKey, "tn_new/declared//", "the declared wait without a request_id still changes the key")
        model.stop()
    }
}
