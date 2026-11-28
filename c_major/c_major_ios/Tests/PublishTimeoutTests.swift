import XCTest
@testable import c_major_ios

/// The timeout handling for the write actions (design §5): a timed-out
/// send always ends as "unknown outcome" — the protocol has no field that
/// attributes a turn or queue entry to its creating request, so the client
/// refreshes the timeline and keeps the draft for the user's own check,
/// never re-sending automatically. The stop and answer paths keep their
/// state-based checks (a finished turn needs no cancel, a cleared wait
/// needs no answer). The mock protocol simulates the timeout by failing
/// the request with `URLError.timedOut`, which `PodiumAPIError` maps to
/// `.timeout` — the same shape a real deadline produces.
@MainActor
final class PublishTimeoutTests: XCTestCase {
    private var server: ServerConnection!
    private var directory: URL!
    private var draftStore: DraftStore!
    private let sessionID = "cs_1"

    override func setUpWithError() throws {
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("publish-timeout-\(UUID().uuidString)", isDirectory: true)
        draftStore = DraftStore(directory: directory)
        MockURLProtocol.reset()
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
        super.tearDown()
    }

    /// Thread-safe call counters per path (URLProtocol handlers run off the
    /// main thread).
    private final class CallCounter: @unchecked Sendable {
        private let lock = NSLock()
        private var counts: [String: Int] = [:]
        func next(for path: String) -> Int {
            lock.lock()
            defer { lock.unlock() }
            counts[path, default: 0] += 1
            return counts[path]!
        }
    }

    /// Installs the handler: `bodies` maps a path to the bodies by call
    /// index (the last one repeats); `timingOutPaths` fail POST requests
    /// with `URLError.timedOut` — they never reach the counter, so the GET
    /// sequence on a shared path (the turns list is both the history page
    /// and the resolution read) stays deterministic.
    private func installHandler(
        bodies: [String: [String]],
        timingOutPaths: Set<String> = []
    ) {
        let counter = CallCounter()
        MockURLProtocol.handler = { request in
            func respond(_ status: Int, _ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            let path = request.url?.path ?? ""
            if timingOutPaths.contains(path), request.httpMethod == "POST" {
                throw URLError(.timedOut)
            }
            let scripts = bodies[path] ?? [#"{"error":{"code":"not_found","message":"no route"}}"#]
            let call = counter.next(for: path)
            let index = min(max(call - 1, 0), scripts.count - 1)
            return respond(200, scripts[index])
        }
    }

    /// JSON string literal for one value (`"hello"`), built through
    /// JSONSerialization so the multiline template needs no escape tricks.
    private func jsonString(_ value: String) -> String {
        let data = try! JSONSerialization.data(withJSONObject: [value])
        let arrayLiteral = String(data: data, encoding: .utf8)!
        return String(arrayLiteral.dropFirst().dropLast())
    }

    private func turnJSON(id: String, status: String, waitingRequest: String? = nil) -> String {
        """
        {"turn_id": "\(id)", "session_id": "cs_1", "provider": "opencode", "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "\(status)",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-23T10:00:00.000Z", "started_at": null, "finished_at": null,
         "usage": null, "response": null, "resumed_from": null, "wait_kind": \(waitingRequest == nil ? "null" : jsonString("declared")),
         "waiting_request": \(waitingRequest ?? "null"), "steps_total": 1, "template_name": null}
        """
    }

    private func turnsPage(_ turns: [String]) -> String {
        #"{"items": [\#(turns.joined(separator: ","))], "total": \#(turns.count)}"#
    }

    /// The materialized user prompt of a turn (the origin=podium message
    /// podium writes from the request blocks) — the content the user needs
    /// to see after a timed-out send.
    private func userPromptMessage(turnID: String, text: String) -> String {
        """
        {"id": 1, "turn_id": "\(turnID)", "session_id": "cs_1", "message_id": "p_\(turnID)",
         "role": "user", "subagent": null, "origin": "podium",
         "content": [{"type": "text", "text": "\(text)"}], "text": "\(text)",
         "synthetic_message_id": false, "started_at": "2026-11-23T10:00:01.000Z",
         "ended_at": "2026-11-23T10:00:01.500Z", "job_id": null, "request_id": null}
        """
    }

    private func turnMessagesPage(_ messages: [String]) -> String {
        #"{"items": [\#(messages.joined(separator: ","))], "total": \#(messages.count)}"#
    }

    private func queuePage(_ items: [String]) -> String {
        #"{"items": [\#(items.joined(separator: ","))]}"#
    }

    private func queueItem(id: String, text: String) -> String {
        """
        {"queue_id": "\(id)", "session_id": "cs_1", "created_at": "2026-11-23T10:00:01.000Z",
         "provider": null, "agent": null, "thought_level": null, "model": null, "workdir": "/tmp",
         "prompt": [{"type": "text", "text": "\(text)"}], "conductor_template": null, "preferred": false}
        """
    }

    private func historyBodies(
        turns: [String] = [], queue: [String] = []
    ) -> [String: [String]] {
        [
            "/api/sessions/\(sessionID)/turns": [turnsPage(turns)],
            "/api/sessions/\(sessionID)/messages": [#"{"items": [], "total": 0}"#],
            "/api/sessions/\(sessionID)/queue": [queuePage(queue)],
            "/api/sessions/\(sessionID)": [#"{"session_id": "cs_1", "title": "T", "default_provider": null, "default_workdir": "/tmp", "created_at": "2026-11-23T10:00:00.000Z", "updated_at": "2026-11-23T10:00:00.000Z", "active_turn": null, "last_turn_status": null, "last_turn_created_at": null, "queued_count": 0}"#],
            "/api/opened-sessions": [#"{"session_id": "cs_1", "opened_at": "2026-11-23T10:00:00.000Z"}"#, #"{"items": [], "total": 0}"#],
        ]
    }

    private func makeConsole(
        scripts: [[String]] = [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]]
    ) -> SessionConsoleModel {
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!, auth: PodiumCredential(authKind: .none),
            timeout: 0.3, session: MockURLProtocol.makeSession()
        )
        let transport = ReplayingWebSocketTransport(scripts: scripts)
        let channel = SessionChannel(
            server: server, credential: PodiumCredential(authKind: .none),
            target: .session(sessionID), transportFactory: { transport }
        )
        return SessionConsoleModel(
            server: server, sessionID: sessionID,
            repository: SessionRepository(client: client), channel: channel
        )
    }

    /// Starts the console and waits until the history load finished (the
    /// state then reflects the first scripted pages).
    private func waitUntilLive(_ model: SessionConsoleModel) async throws {
        model.start()
        for _ in 0..<200 {
            if model.phase == .live { return }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTFail("the console never went live")
    }

    // MARK: - Publish

    func testQueuedPublishRefreshesTheQueueWithoutFollowingANewTurn() async throws {
        var bodies = historyBodies()
        bodies["/api/sessions/\(sessionID)/turns"] = [
            turnsPage([]),
            #"{"status":"queued","queue_id":"q_2"}"#,
        ]
        bodies["/api/sessions/\(sessionID)/queue"] = [
            queuePage([]),
            queuePage([queueItem(id: "q_2", text: "queued input")]),
        ]
        installHandler(bodies: bodies)
        let console = makeConsole()
        try await waitUntilLive(console)

        let accepted = await console.publish(
            PublishModels.TurnPublishBody(text: "queued input")
        )

        XCTAssertTrue(accepted)
        XCTAssertEqual(console.state.queue.map(\.queueID), ["q_2"])
        XCTAssertEqual(
            console.timelineFollowRequestID,
            0,
            "an accepted queue item does not create a turn until it is dispatched"
        )
    }

    func testTimedOutSendStaysUnknownEvenWhenATurnAppears() async throws {
        // The protocol has no field that attributes a turn to the request
        // that created it (and stored attachment uris are rewritten
        // server-side), so the client never claims acceptance: the send
        // fails, the timeline is refreshed with what the server shows —
        // including the new turn's actual text, so the user can decide
        // even with the live link down.
        var bodies = historyBodies()
        bodies["/api/sessions/\(sessionID)/turns"] = [
            turnsPage([]),
            turnsPage([turnJSON(id: "tn_new", status: "running")]),
        ]
        bodies["/api/sessions/\(sessionID)/turns/tn_new/messages"] = [
            turnMessagesPage([userPromptMessage(turnID: "tn_new", text: "hello")])
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns"])
        let console = makeConsole()
        try await waitUntilLive(console)
        let accepted = await console.publish(PublishModels.TurnPublishBody(text: "hello"))
        XCTAssertFalse(accepted, "identical content is not proof of acceptance")
        XCTAssertEqual(console.state.turns["tn_new"]?.turn.turnID, "tn_new", "the resolution refreshes the timeline either way")
        XCTAssertEqual(
            console.state.turns["tn_new"]?.messages.first?.text, "hello",
            "the new turn's prompt text is visible for the user's check"
        )
        XCTAssertTrue(console.actionError?.contains("outcome is unknown") ?? false)
        XCTAssertTrue(console.actionError?.contains("draft is kept") ?? false)
    }

    func testTimedOutSendStaysUnknownEvenWhenAQueueEntryAppears() async throws {
        var bodies = historyBodies()
        bodies["/api/sessions/\(sessionID)/queue"] = [
            queuePage([]),
            queuePage([queueItem(id: "q_2", text: "hello queue")]),
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns"])
        let console = makeConsole()
        try await waitUntilLive(console)
        let accepted = await console.publish(PublishModels.TurnPublishBody(text: "hello queue"))
        XCTAssertFalse(accepted, "a queue entry with the same content is not proof either")
        XCTAssertEqual(console.state.queue.first?.queueID, "q_2", "the refreshed queue is visible for the user's check")
        XCTAssertTrue(console.actionError?.contains("outcome is unknown") ?? false)
    }

    func testFailedQueueReadDuringTheTimeoutRefreshKeepsTheShownQueue() async throws {
        // A queue read failing (the network dropped with the timeout) must
        // not blank the queue the user was just looking at (design §3:
        // failures never clear shown content).
        var bodies = historyBodies(queue: [queueItem(id: "q_keep", text: "earlier input")])
        bodies["/api/sessions/\(sessionID)/queue"] = [
            queuePage([queueItem(id: "q_keep", text: "earlier input")]),
            #"{"error":{"code":"unavailable","message":"the read failed"}}"#,
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns"])
        let console = makeConsole()
        try await waitUntilLive(console)
        XCTAssertEqual(console.state.queue.map { $0.queueID }, ["q_keep"])
        let accepted = await console.publish(PublishModels.TurnPublishBody(text: "hello"))
        XCTAssertFalse(accepted)
        XCTAssertEqual(console.state.queue.map { $0.queueID }, ["q_keep"], "the failed refresh leaves the queue untouched")
    }

    func testFailedTurnReadDuringTheTimeoutRefreshKeepsTheShownTurns() async throws {
        var bodies = historyBodies(turns: [turnJSON(id: "tn_old", status: "running")])
        bodies["/api/sessions/\(sessionID)/turns"] = [
            turnsPage([turnJSON(id: "tn_old", status: "running")]),
            #"{"error":{"code":"unavailable","message":"the read failed"}}"#,
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns"])
        let console = makeConsole()
        try await waitUntilLive(console)
        let accepted = await console.publish(PublishModels.TurnPublishBody(text: "hello"))
        XCTAssertFalse(accepted)
        XCTAssertEqual(console.state.order, ["tn_old"], "the failed refresh leaves the turns untouched")
    }

    func testTimedOutSendWithNothingNewKeepsTheDraft() async throws {
        installHandler(
            bodies: historyBodies(turns: [turnJSON(id: "tn_old", status: "running")]),
            timingOutPaths: ["/api/sessions/\(sessionID)/turns"]
        )
        let console = makeConsole()
        try await waitUntilLive(console)
        let accepted = await console.publish(PublishModels.TurnPublishBody(text: "hello"))
        XCTAssertFalse(accepted)
        XCTAssertTrue(console.actionError?.contains("outcome is unknown") ?? false)
        XCTAssertEqual(console.state.order, ["tn_old"])
    }

    func testTimedOutRefreshFillsMessagesForATurnDeliveredWithoutItsPrompt() async throws {
        // The live link delivered a turn frame but dropped before its
        // message arrived: the turn sits in the timeline with no content.
        // The refresh must fill that turn's messages too (not only turns
        // that are brand new), or the user cannot check what was sent.
        var bodies = historyBodies(turns: [turnJSON(id: "tn_live", status: "running")])
        bodies["/api/sessions/\(sessionID)/turns"] = [
            turnsPage([turnJSON(id: "tn_live", status: "running")]),
            turnsPage([turnJSON(id: "tn_live", status: "running")]),
        ]
        // The initial windowed load reads an empty page; the post-timeout
        // refresh reads the page that carries the materialized prompt.
        bodies["/api/sessions/\(sessionID)/turns/tn_live/messages"] = [
            turnMessagesPage([]),
            turnMessagesPage([userPromptMessage(turnID: "tn_live", text: "hello")])
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns"])
        let console = makeConsole()
        try await waitUntilLive(console)
        XCTAssertTrue(console.state.turns["tn_live"]?.messages.isEmpty ?? false, "the turn arrived without its prompt")
        let accepted = await console.publish(PublishModels.TurnPublishBody(text: "hello"))
        XCTAssertFalse(accepted)
        XCTAssertEqual(
            console.state.turns["tn_live"]?.messages.first?.text, "hello",
            "the refresh fills the prompt-less turn's messages for the user's check"
        )
    }

    func testTimedOutRefreshSkipsTurnsThatAlreadyShowMessages() async throws {
        // A turn whose messages are already merged (from the history load)
        // needs no per-turn read — the refresh only fills empty ones.
        var bodies = historyBodies(turns: [turnJSON(id: "tn_old", status: "running")])
        bodies["/api/sessions/\(sessionID)/turns/tn_old/messages"] = [
            turnMessagesPage([userPromptMessage(turnID: "tn_old", text: "earlier text")])
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns"])
        let console = makeConsole()
        try await waitUntilLive(console)
        XCTAssertEqual(console.state.turns["tn_old"]?.messages.first?.text, "earlier text")
        let accepted = await console.publish(PublishModels.TurnPublishBody(text: "hello"))
        XCTAssertFalse(accepted)
        let perTurnReads = MockURLProtocol.recordedRequests.filter {
            $0.url?.path == "/api/sessions/\(sessionID)/turns/tn_old/messages"
        }.count
        XCTAssertEqual(perTurnReads, 1, "only the initial windowed load reads the turn; the refresh does not re-read")
    }

    func testComposerSendKeepsTheDraftWhenTheSendTimesOut() async throws {
        // However the server actually handled the request, the client never
        // clears the draft on a timeout — the user checks the timeline and
        // decides (design §5: failure keeps the draft, never double-send).
        var bodies = historyBodies()
        bodies["/api/sessions/\(sessionID)/turns"] = [
            turnsPage([]),
            turnsPage([turnJSON(id: "tn_new", status: "running")]),
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns"])
        let console = makeConsole()
        try await waitUntilLive(console)
        let composer = ComposerModel(
            server: server, credential: PodiumCredential(authKind: .none),
            sessionKey: sessionID, draftStore: draftStore,
            uploader: AttachmentUploader(), console: console,
            networkSession: MockURLProtocol.makeSession()
        )
        composer.draft.text = "hello"
        await composer.send()
        XCTAssertEqual(composer.draft.text, "hello", "a timed-out send keeps the draft")
        XCTAssertNotNil(console.actionError)
    }

    // MARK: - Stop

    func testTimedOutStopIsQuietWhenTheTurnIsTerminal() async throws {
        // History shows a running turn (the STOP target); after the cancel
        // times out the turn list shows it terminal — nothing to retry.
        var bodies = historyBodies()
        bodies["/api/sessions/\(sessionID)/turns"] = [
            turnsPage([turnJSON(id: "tn_run", status: "running")]),
            turnsPage([turnJSON(id: "tn_run", status: "cancelled")]),
        ]
        installHandler(bodies: bodies, timingOutPaths: ["/api/sessions/\(sessionID)/turns/tn_run/cancel"])
        let console = makeConsole()
        try await waitUntilLive(console)
        await console.stopTurn()
        XCTAssertNil(console.actionError, "a turn that already finished needs no retry")
    }

    func testTimedOutStopExplainsTheUnknownOutcome() async throws {
        installHandler(
            bodies: historyBodies(turns: [turnJSON(id: "tn_run", status: "running")]),
            timingOutPaths: ["/api/sessions/\(sessionID)/turns/tn_run/cancel"]
        )
        let console = makeConsole()
        try await waitUntilLive(console)
        await console.stopTurn()
        XCTAssertTrue(console.actionError?.contains("timed out") ?? false)
    }

    // MARK: - Human answer

    func testTimedOutAnswerCountsAsAcceptedWhenTheWaitCleared() async throws {
        // Resolution read (call 1): the turn no longer waits.
        installHandler(bodies: [
            "/api/sessions/\(sessionID)/turns": [turnsPage([turnJSON(id: "tn_wait", status: "running")])],
        ], timingOutPaths: ["/api/sessions/\(sessionID)/turns/tn_wait/human-input"])
        let console = makeConsole()
        let accepted = await console.submitHumanAnswer(
            .verdict("Approve"), turnID: "tn_wait"
        )
        XCTAssertTrue(accepted, "the wait cleared on the server: the answer landed")
    }

    func testTimedOutAnswerKeepsTheEntriesWhenStillWaiting() async throws {
        let waiting = """
        {"kind": "question", "title": "Q", "description": "", "options": ["Approve"],
         "questions": null, "inputs": null, "phase": null, "request_id": "r1"}
        """
        installHandler(bodies: [
            "/api/sessions/\(sessionID)/turns": [turnsPage([
                turnJSON(id: "tn_wait", status: "running", waitingRequest: waiting),
            ])],
        ], timingOutPaths: ["/api/sessions/\(sessionID)/turns/tn_wait/human-input"])
        let console = makeConsole()
        let accepted = await console.submitHumanAnswer(
            .verdict("Approve"), turnID: "tn_wait"
        )
        XCTAssertFalse(accepted)
        XCTAssertTrue(console.actionError?.contains("entries are kept") ?? false)
    }

    // MARK: - New session creation

    func testTimedOutCreationExplainsTheUnknownOutcomeAndKeepsTheDraft() async throws {
        installHandler(bodies: [:], timingOutPaths: ["/api/sessions"])
        let composer = ComposerModel(
            server: server, credential: PodiumCredential(authKind: .none),
            sessionKey: DraftStore.blankKey, draftStore: draftStore,
            uploader: AttachmentUploader(), console: nil,
            networkSession: MockURLProtocol.makeSession()
        )
        composer.draft.text = "first message"
        composer.draft.workdir = "/tmp"
        composer.draft.provider = "opencode"
        let page = NewSessionModel(
            server: server, credential: PodiumCredential(authKind: .none),
            draftStore: draftStore, composer: composer,
            session: MockURLProtocol.makeSession()
        )
        let created = await page.send()
        XCTAssertNil(created)
        XCTAssertTrue(page.sendError?.contains("unknown") ?? false)
        XCTAssertEqual(
            draftStore.draft(serverID: server.id, sessionKey: DraftStore.blankKey).text,
            "first message", "the draft survives the unknown outcome"
        )
        XCTAssertFalse(page.isSending, "the send lock released so the user can act again")
    }
}
