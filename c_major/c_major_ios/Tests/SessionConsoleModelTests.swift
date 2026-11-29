import Combine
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
            case "/api/sessions/cs_1/turns/tn_done/messages":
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
            case let turnPath where turnPath.hasSuffix("/messages"):
                return json(200, #"{"items": [], "total": 0}"#)
            case let turnPath where turnPath.hasSuffix("/jobs"):
                return json(200, #"{"items": [], "total": 0}"#)
            case let turnPath where turnPath.hasSuffix("/events"):
                return json(200, #"{"items": []}"#)
            default:
                return json(404, #"{"error":{"code":"not_found","message":"no route"}}"#)
            }
        }
        _ = eventsPage
    }

    private func makeModel(
        transport: ReplayingWebSocketTransport,
        contentCache: SessionContentCache? = nil
    ) -> SessionConsoleModel {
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
            repository: SessionRepository(client: client), channel: channel,
            contentCache: contentCache
        )
    }

    func testCachedReentryKeepsTimelineAndSkipsCompletedTurnDetails() async throws {
        installHistoryHandler()
        let directory = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("reentry-tests-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let cache = SessionContentCache(directory: directory)
        var state = TimelineState()
        TimelineReducer.upsertTurn(&state, Fixtures.completedTurn(id: "tn_done"))
        state.title = "Cached title"
        cache.save(
            SessionContentCache.Entry(
                schema: SessionContentCache.contentSchemaVersion,
                savedAt: Date(), state: state, seqCursors: [:]
            ),
            serverID: server.id.uuidString, sessionID: sessionID
        )
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport, contentCache: cache)
        model.start()
        XCTAssertEqual(model.state.order, ["tn_done"], "the cached turn appears before the network reply")
        XCTAssertEqual(model.state.title, "Cached title")
        try await waitUntil { model.phase == .live }
        XCTAssertEqual(model.state.order, ["tn_done"])
        XCTAssertFalse(MockURLProtocol.recordedRequests.contains {
            $0.url?.path == "/api/sessions/cs_1/turns/tn_done/messages"
        }, "a completed cached turn must not reload its full history")
        model.stop()
        RecentSessionStateStore.remove(serverID: server.id.uuidString, sessionID: sessionID)
    }

    func testCreatedSessionConsumesOnePendingFollowRequest() {
        TimelineFollowRequestStore.request(
            serverID: server.id, sessionID: sessionID
        )
        let first = makeModel(transport: ReplayingWebSocketTransport(scripts: []))
        let second = makeModel(transport: ReplayingWebSocketTransport(scripts: []))

        XCTAssertEqual(first.timelineFollowRequestID, 1)
        XCTAssertEqual(second.timelineFollowRequestID, 0)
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

    func testLiveFrameIsAppliedWhileHistorySnapshotLoads() async throws {
        installHistoryHandler()
        let original = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions/cs_1/turns/tn_done/snapshot" {
                Thread.sleep(forTimeInterval: 1)
            }
            return try original!(request)
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
            #"{"frame":"session_title","session_id":"cs_1","title":"Live title","source":"user"}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.state.title == "Live title" }
        XCTAssertEqual(model.phase, .loading)
        try await waitUntil { model.phase == .live }
        XCTAssertEqual(model.state.title, "Live title", "a slower detail response cannot replace the live frame")
        model.stop()
    }

    func testReadyTurnAppearsBeforeAnotherTurnFinishesLoading() async throws {
        installHistoryHandler()
        let original = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            if path == "/api/sessions/cs_1/turns" {
                let (response, data) = try original!(request)
                var page = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
                let newest = (page["items"] as! [[String: Any]])[0]
                var older = newest
                older["turn_id"] = "tn_old"
                older["created_at"] = "2026-10-31T10:00:00.000Z"
                page["items"] = [newest, older]
                page["total"] = 2
                return (response, try! JSONSerialization.data(withJSONObject: page))
            }
            if path.hasPrefix("/api/sessions/cs_1/turns/tn_old/") {
                if path.hasSuffix("/snapshot") {
                    Thread.sleep(forTimeInterval: 1)
                }
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                let body = path.hasSuffix("/snapshot")
                    ? #"{"tool_calls": [], "usage": [], "human_requests": []}"#
                    : #"{"items": [], "total": 0}"#
                return (response, Data(body.utf8))
            }
            return try original!(request)
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.state.order == ["tn_done"] }
        XCTAssertEqual(model.phase, .live)
        try await waitUntil { model.state.order == ["tn_old", "tn_done"] }
        model.stop()
    }

    func testRunningTurnAppearsBeforeLaterEventPagesFinish() async throws {
        installHistoryHandler()
        let original = MockURLProtocol.handler
        var laterPageFinished = false
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if path == "/api/sessions/cs_1/turns" {
                let (response, data) = try original!(request)
                var page = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
                var running = (page["items"] as! [[String: Any]])[0]
                running["turn_id"] = "tn_run"
                running["status"] = "running"
                page["items"] = [running]
                return (response, try! JSONSerialization.data(withJSONObject: page))
            }
            if path == "/api/sessions/cs_1/turns/tn_run/events" {
                let query = request.url?.query ?? ""
                func event(_ seq: Int) -> String {
                    """
                    {"seq":\(seq),"event_id":"e\(seq)","turn_id":"tn_run",\
                    "session_id":"cs_1","event":"tool_call","ts":"t","job_id":"jb_1",\
                    "step_id":null,"payload":{"event_id":"e\(seq)","event":"tool_call",\
                    "ts":"t","subagent":null,"data":{"tool_call_id":"t\(seq)",\
                    "name":"Read","status":"pending","action":"read"}}}
                    """
                }
                if query.contains("after_seq=0&limit=100") {
                    let items = (1...100).map(event).joined(separator: ",")
                    return (response, Data("{\"items\":[\(items)]}".utf8))
                }
                Thread.sleep(forTimeInterval: 1)
                laterPageFinished = true
                return (response, Data("{\"items\":[\(event(101))]}".utf8))
            }
            return try original!(request)
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.state.turns["tn_run"]?.toolCalls.count == 100 }
        XCTAssertEqual(model.phase, .live)
        XCTAssertFalse(laterPageFinished, "later event pages must not block the first visible turn")
        try await waitUntil { model.state.turns["tn_run"]?.toolCalls.count == 101 }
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
        var phases: [SessionConsoleModel.Phase] = []
        let phaseSubscription = model.$phase.sink { phases.append($0) }
        model.start()
        // First load: the running turn replayed its events from zero.
        try await waitUntil { model.state.turns["tn_run"]?.toolCalls.first?.toolCallID == "t1" }
        XCTAssertEqual(model.state.turns["tn_run"]?.toolCalls.first?.status, "pending")

        // Drop + reconnect: the refill page brings seq 2, the tool call
        // record is replaced in place — nothing is cleared, nothing doubled.
        try await waitUntil(timeout: 10) { model.state.turns["tn_run"]?.toolCalls.first?.status == "success" }
        XCTAssertEqual(model.state.turns["tn_run"]?.toolCalls.count, 1)
        XCTAssertEqual(model.phase, .live)
        XCTAssertEqual(phases.filter { $0 == .loading }.count, 1,
                       "reconnecting keeps the existing timeline visible")
        XCTAssertTrue(eventsRequested.contains("after_seq=0&limit=100"))
        XCTAssertTrue(eventsRequested.contains("after_seq=1&limit=500"), "the reconnect refilled from the per-turn cursor")
        phaseSubscription.cancel()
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
        XCTAssertEqual(model.phase, .offline)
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

    func testSubmitHumanAnswerRefreshesTheTurnMessages() async throws {
        installHistoryHandler()
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ status: Int, _ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            if path == "/api/sessions/cs_1/turns/tn_done/human-input" {
                return json(200, #"{"job_id":"jb_done","status":"completed"}"#)
            }
            if path == "/api/sessions/cs_1/turns/tn_done" {
                return json(200, """
                {"turn_id":"tn_done","session_id":"cs_1","provider":"opencode",
                 "agent":null,"thought_level":null,"model":null,"workdir":"/tmp",
                 "status":"completed","stop_reason":null,"error_code":null,
                 "error_message":null,"created_at":"2026-11-01T10:00:00.000Z",
                 "started_at":null,"finished_at":"2026-11-01T10:00:02.000Z","usage":null,
                 "response":"done","resumed_from":null,"wait_kind":null,
                 "waiting_request":null,"steps_total":1}
                """)
            }
            if path == "/api/sessions/cs_1/turns/tn_done/messages" {
                return json(200, """
                {"items":[
                  {"id":2,"turn_id":"tn_done","session_id":"cs_1","message_id":"m2",
                   "role":"assistant","subagent":null,"origin":"agent",
                   "content":[{"type":"text","text":"answer accepted"}],
                   "text":"answer accepted","synthetic_message_id":false,
                   "started_at":"2026-11-01T10:00:02.000Z","ended_at":null,
                   "job_id":"jb_done","request_id":null}
                ],"total":1}
                """)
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

        let success = await model.submitHumanAnswer(.text("answer"), turnID: "tn_done")

        XCTAssertTrue(success)
        XCTAssertEqual(model.state.turns["tn_done"]?.messages.last?.text, "answer accepted")
        XCTAssertTrue(model.busyActions.isEmpty)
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

    /// A turn created while offline AND already finished when the reconnect
    /// lands: the snapshot endpoint carries no jobs, so the refill must
    /// pull the new terminal turn's jobs (paged) as well — otherwise its
    /// STEP headers never appear (design phase 2: records are not lost).
    func testReconnectLoadsJobsForTurnsCreatedAndFinishedWhileOffline() async throws {
        installHistoryHandler()
        let offlineTurn = turnJSON(id: "tn_offline", createdAt: "2026-11-01T10:09:00.000Z")
        var turnsCallCount = 0
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            if path == "/api/sessions/cs_1/turns" {
                turnsCallCount += 1
                // Second fetch happens on the reconnect: the offline turn
                // is already terminal then.
                let includesOffline = turnsCallCount >= 2
                let first = self.turnJSON(id: "tn_done", createdAt: "2026-11-01T10:00:00.000Z")
                let items = includesOffline ? "[\(first), \(offlineTurn)]" : "[\(first)]"
                return json("{\"items\": \(items), \"total\": \(includesOffline ? 2 : 1)}")
            }
            if path == "/api/sessions/cs_1/turns/tn_offline/jobs" {
                return json("""
                {"items": [{"job_id": "jb_off", "turn_id": "tn_offline", "session_id": "cs_1", "kind": "step", \
                "step_id": "s1", "seq": 1, "provider": "opencode", "agent": null, "status": "completed", \
                "error_code": null, "error_message": null, "created_at": "2026-11-01T10:09:00.000Z", \
                "started_at": null, "finished_at": null, "wait_kind": null, "waiting_request": null, \
                "step_type": "agent"}], "total": 1}
                """)
            }
            if path == "/api/sessions/cs_1/turns/tn_offline/snapshot" {
                return json(#"{"tool_calls": [], "usage": [], "human_requests": []}"#)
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
                "", // drop
            ],
            [
                #"{"frame":"hello","version":"p","protocol":1}"#,
                #"{"frame":"sub_ack","sub_id":"s2","scope":{"session_id":"cs_1"}}"#,
            ],
        ])
        let model = makeModel(transport: transport)
        model.start()
        try await waitUntil { model.state.turns["tn_done"] != nil }
        try await waitUntil(timeout: 15) { model.state.turns["tn_offline"] != nil }
        try await waitUntil(timeout: 15) { model.state.turns["tn_offline"]?.jobs.isEmpty == false }
        XCTAssertEqual(model.state.turns["tn_offline"]?.jobs.first?.jobID, "jb_off", "the offline terminal turn's STEP header is loaded")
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
        XCTAssertEqual(
            model.waitingKey,
            "tn_new\u{0}jb_new\u{0}declared\u{0}\u{0}",
            "the declared wait without a request_id still changes the key"
        )
        model.stop()
    }

    func testWaitingFallsBackToTheTurnBeforeTheJobArrives() async throws {
        installHistoryHandler()
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
            #"{"frame":"turn","turn_id":"tn_wait","turn":{"turn_id":"tn_wait","session_id":"cs_1","provider":"opencode","agent":null,"thought_level":null,"model":null,"workdir":"/tmp","status":"running","stop_reason":null,"error_code":null,"error_message":null,"created_at":"2026-11-01T10:09:00.000Z","started_at":null,"finished_at":null,"usage":null,"response":null,"resumed_from":null,"wait_kind":"declared","waiting_request":{"kind":"input","title":"Notes?","description":"","options":[],"phase":"input"},"steps_total":1}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()

        try await waitUntil { model.state.turns["tn_wait"] != nil }

        XCTAssertEqual(model.waiting?.turn.turnID, "tn_wait")
        XCTAssertNil(model.waiting?.jobID)
        XCTAssertEqual(model.waiting?.request.title, "Notes?")
        XCTAssertEqual(model.waiting?.turn.waitKind, "declared")
        model.stop()
    }

    // MARK: - History pagination (design phase 2)

    /// Thread-safe record of one paged request's limit/offset.
    private struct PageRequest {
        let path: String
        let limit: Int
        let offset: Int
    }

    private final class PageRequestLog: @unchecked Sendable {
        private let lock = NSLock()
        private var entries: [PageRequest] = []
        func append(_ entry: PageRequest) {
            lock.lock()
            defer { lock.unlock() }
            entries.append(entry)
        }
        func forPath(_ path: String) -> [PageRequest] {
            lock.lock()
            defer { lock.unlock() }
            return entries.filter { $0.path == path }
        }
    }

    /// Parses the limit/offset pair out of a request URL.
    private func paging(of request: URLRequest) -> (limit: Int, offset: Int) {
        let items = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let limit = items.first { $0.name == "limit" }.flatMap { Int($0.value ?? "") } ?? 50
        let offset = items.first { $0.name == "offset" }.flatMap { Int($0.value ?? "") } ?? 0
        return (limit, offset)
    }

    private func turnJSON(id: String, createdAt: String, status: String = "completed") -> String {
        """
        {"turn_id": "\(id)", "session_id": "cs_1", "provider": "opencode", "agent": null, \
        "thought_level": null, "model": null, "workdir": "/tmp", "status": "\(status)", \
        "stop_reason": null, "error_code": null, "error_message": null, \
        "created_at": "\(createdAt)", "started_at": null, "finished_at": null, \
        "usage": null, "response": null, "resumed_from": null, "wait_kind": null, \
        "waiting_request": null, "steps_total": 1}
        """
    }

    private func messageJSON(id: Int) -> String {
        """
        {"id": \(id), "turn_id": "tn_1", "session_id": "cs_1", "message_id": "m\(id)", \
        "role": "assistant", "subagent": null, "origin": "agent", \
        "content": [{"type": "text", "text": "body \(id)"}], "text": "body \(id)", \
        "synthetic_message_id": false, "started_at": "2026-11-01T10:00:00.000Z", \
        "ended_at": null, "job_id": null, "request_id": null}
        """
    }

    private func jobJSON(id: Int) -> String {
        """
        {"job_id": "jb_\(id)", "turn_id": "tn_1", "session_id": "cs_1", "kind": "step", \
        "step_id": "s\(id)", "seq": \(id), "provider": "opencode", "agent": null, \
        "status": "completed", "error_code": null, "error_message": null, \
        "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null, \
        "wait_kind": null, "waiting_request": null, "step_type": null}
        """
    }

    /// Builds a paged `{"items": […], "total": N}` body honoring the
    /// request's limit and offset (the server's api.md §1.3 convention).
    private func pagedBody(request: URLRequest, total: Int, item: (Int) -> String) -> Data {
        let (limit, offset) = paging(of: request)
        let end = min(offset + limit, total)
        let items = (offset..<end).map { item($0 + 1) }.joined(separator: ",")
        return Data(#"{"items": [\#(items)], "total": \#(total)}"#.utf8)
    }

    func testHistoryPagesMessagesBeyondTheOldCap() async throws {
        // 2100 messages in one turn exceed a single page; the per-turn read
        // must page to the end instead of silently stopping.
        let messageTotal = 2100
        let log = PageRequestLog()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ status: Int, _ body: Data) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, body)
            }
            switch path {
            case "/api/sessions/cs_1/turns":
                let (limit, offset) = self.paging(of: request)
                log.append(PageRequest(path: path, limit: limit, offset: offset))
                return json(200, self.pagedBody(request: request, total: 1) { _ in
                    self.turnJSON(id: "tn_1", createdAt: "2026-11-01T10:00:00.000Z")
                })
            case "/api/sessions/cs_1/turns/tn_1/messages":
                let (limit, offset) = self.paging(of: request)
                log.append(PageRequest(path: path, limit: limit, offset: offset))
                return json(200, self.pagedBody(request: request, total: messageTotal) {
                    self.messageJSON(id: $0)
                })
            case "/api/sessions/cs_1/turns/tn_1/jobs":
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/sessions/cs_1/turns/tn_1/snapshot":
                return json(200, Data(#"{"tool_calls": [], "usage": [], "human_requests": []}"#.utf8))
            case "/api/sessions/cs_1/queue":
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/sessions/cs_1":
                return json(200, Data(#"{"session_id": "cs_1", "title": "Long session", "default_provider": "opencode", "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z", "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null, "last_turn_status": "completed", "last_turn_created_at": null, "queued_count": 0}"#.utf8))
            case "/api/opened-sessions":
                if request.httpMethod == "POST" {
                    return json(200, Data(#"{"session_id": "cs_1", "opened_at": "2026-11-01T10:00:00.000Z"}"#.utf8))
                }
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            default:
                return json(404, Data(#"{"error":{"code":"not_found","message":"no route"}}"#.utf8))
            }
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        // The console goes live on the turn page; the per-turn pages keep
        // landing in the background, so wait for the messages themselves.
        try await waitUntil(timeout: 15) {
            model.state.turns["tn_1"]?.messages.count == messageTotal
        }
        let entry = try XCTUnwrap(model.state.turns["tn_1"])
        XCTAssertEqual(entry.messages.count, messageTotal, "every message of the long turn is loaded, none dropped")
        XCTAssertEqual(Set(entry.messages.map { $0.id }).count, messageTotal, "no duplicates across pages")

        let messageRequests = log.forPath("/api/sessions/cs_1/turns/tn_1/messages")
        XCTAssertEqual(messageRequests.map { $0.offset }, Array(stride(from: 0, to: messageTotal, by: 200)))
        XCTAssertTrue(messageRequests.allSatisfy { $0.limit == 200 }, "pages carry the client's page size")
        model.stop()
    }

    func testTurnHistoryLoadsFirstPageThenOlderOnDemand() async throws {
        // The open reads the newest three complete turns; older pages are
        // requested only when the reader pulls down at the top.
        let turnTotal = 11
        let log = PageRequestLog()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ status: Int, _ body: Data) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, body)
            }
            switch path {
            case "/api/sessions/cs_1/turns":
                let (limit, offset) = self.paging(of: request)
                log.append(PageRequest(path: path, limit: limit, offset: offset))
                return json(200, self.pagedBody(request: request, total: turnTotal) { index in
                    self.turnJSON(id: "tn_\(index)", createdAt: "2026-11-01T10:00:00.000Z")
                })
            case let jobsPath where jobsPath.hasSuffix("/jobs"):
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            case let snapshotPath where snapshotPath.hasSuffix("/snapshot"):
                return json(200, Data(#"{"tool_calls": [], "usage": [], "human_requests": []}"#.utf8))
            case let messagePath where messagePath.hasSuffix("/messages"):
                let (limit, offset) = self.paging(of: request)
                log.append(PageRequest(path: messagePath, limit: limit, offset: offset))
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/sessions/cs_1/queue":
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/sessions/cs_1":
                return json(200, Data(#"{"session_id": "cs_1", "title": "Many turns", "default_provider": "opencode", "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z", "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null, "last_turn_status": "completed", "last_turn_created_at": null, "queued_count": 0}"#.utf8))
            case "/api/opened-sessions":
                if request.httpMethod == "POST" {
                    return json(200, Data(#"{"session_id": "cs_1", "opened_at": "2026-11-01T10:00:00.000Z"}"#.utf8))
                }
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            default:
                return json(404, Data(#"{"error":{"code":"not_found","message":"no route"}}"#.utf8))
            }
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        // The open brings exactly one page of the newest turns.
        try await waitUntil(timeout: 20) { model.phase == .live && model.state.turns.count == SessionRepository.turnPageSize }
        XCTAssertEqual(model.state.turns.count, SessionRepository.turnPageSize, "the open reads one newest page")
        XCTAssertEqual(log.forPath("/api/sessions/cs_1/turns").map { $0.offset }, [0], "no further page is read on open")
        for index in 1...SessionRepository.turnPageSize {
            XCTAssertEqual(
                log.forPath("/api/sessions/cs_1/turns/tn_\(index)/messages").count,
                1, "the loading phase includes each turn's messages"
            )
        }

        // Older pages arrive only on demand.
        while model.state.turns.count < turnTotal {
            let before = model.state.turns.count
            await model.loadOlderTurns()
            try await waitUntil(timeout: 10) { model.state.turns.count > before }
        }
        XCTAssertEqual(model.state.order.count, turnTotal, "every turn is in the display order")

        let turnRequests = log.forPath("/api/sessions/cs_1/turns")
        XCTAssertEqual(
            turnRequests.map { $0.offset },
            Array(stride(from: 0, to: turnTotal, by: SessionRepository.turnPageSize)),
            "one page per on-demand call"
        )
        model.stop()
    }

    func testJobHistoryPagesThroughAllJobs() async throws {
        // 450 jobs for one turn span three pages; all of them are loaded.
        let jobTotal = 450
        let log = PageRequestLog()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ status: Int, _ body: Data) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, body)
            }
            switch path {
            case "/api/sessions/cs_1/turns":
                return json(200, Data(self.pagedBody(request: request, total: 1) { _ in
                    self.turnJSON(id: "tn_1", createdAt: "2026-11-01T10:00:00.000Z")
                }))
            case "/api/sessions/cs_1/turns/tn_1/jobs":
                let (limit, offset) = self.paging(of: request)
                log.append(PageRequest(path: path, limit: limit, offset: offset))
                return json(200, self.pagedBody(request: request, total: jobTotal) {
                    self.jobJSON(id: $0)
                })
            case "/api/sessions/cs_1/turns/tn_1/snapshot":
                return json(200, Data(#"{"tool_calls": [], "usage": [], "human_requests": []}"#.utf8))
            case "/api/sessions/cs_1/turns/tn_1/messages":
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/sessions/cs_1/queue":
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/sessions/cs_1":
                return json(200, Data(#"{"session_id": "cs_1", "title": "Many jobs", "default_provider": "opencode", "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z", "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null, "last_turn_status": "completed", "last_turn_created_at": null, "queued_count": 0}"#.utf8))
            case "/api/opened-sessions":
                if request.httpMethod == "POST" {
                    return json(200, Data(#"{"session_id": "cs_1", "opened_at": "2026-11-01T10:00:00.000Z"}"#.utf8))
                }
                return json(200, Data(#"{"items": [], "total": 0}"#.utf8))
            default:
                return json(404, Data(#"{"error":{"code":"not_found","message":"no route"}}"#.utf8))
            }
        }
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let model = makeModel(transport: transport)
        model.start()
        // Issue #314 P3: the console goes live once turns and messages are
        // in; per-turn jobs keep paging afterwards, so wait for the jobs.
        try await waitUntil(timeout: 15) {
            model.state.turns["tn_1"]?.jobs.count == jobTotal
        }
        let entry = try XCTUnwrap(model.state.turns["tn_1"])
        XCTAssertEqual(entry.jobs.count, jobTotal, "jobs are read past the first page")
        XCTAssertEqual(Set(entry.jobs.map { $0.jobID }).count, jobTotal, "no duplicate jobs across pages")

        let jobRequests = log.forPath("/api/sessions/cs_1/turns/tn_1/jobs")
        XCTAssertEqual(jobRequests.map { $0.offset }, [0, 200, 400], "three pages at the client's page size")
        model.stop()
    }
}
