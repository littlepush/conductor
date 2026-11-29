import SwiftUI
import UIKit
import XCTest
@testable import c_major_ios

/// The queue deck's action results (design §3.4, plates 48–53): run shows
/// dispatching → started / failed-with-retry; edit withdraws and refills
/// with the editing chip until the next publish; remove shows the fading
/// toast; the artifacts per turn load once per turn status.
@MainActor
final class QueueDeckModelTests: XCTestCase {
    func testQueueDragChangesVisibleHeightAndStopsAtContent() {
        XCTAssertEqual(QueueDeckLayout.visibleHeight(
            contentHeight: 180, expanded: false, dragDistance: 0
        ), 0)
        XCTAssertEqual(QueueDeckLayout.visibleHeight(
            contentHeight: 180, expanded: false, dragDistance: -40
        ), 40)
        XCTAssertEqual(QueueDeckLayout.visibleHeight(
            contentHeight: 180, expanded: false, dragDistance: -90
        ), 90)
        XCTAssertEqual(QueueDeckLayout.visibleHeight(
            contentHeight: 180, expanded: false, dragDistance: -250
        ), 180)
        XCTAssertEqual(QueueDeckLayout.visibleHeight(
            contentHeight: 180, expanded: true, dragDistance: 40
        ), 140)
        XCTAssertEqual(QueueDeckLayout.visibleHeight(
            contentHeight: 700, expanded: true, dragDistance: 0
        ), QueueDeckLayout.maximumCardsHeight)
    }

    func testExpandedQueueUsesTheSingleCardHeight() {
        let item = QueueItem(
            queueID: "q_1", sessionID: "cs_1",
            createdAt: "2026-11-01T10:00:00.000Z", provider: nil, agent: nil,
            thoughtLevel: nil, model: nil, workdir: "/tmp",
            prompt: [.text("Queued instruction")], conductorTemplate: nil,
            autoChooseEnabled: nil, preferred: false
        )
        let panel = QueueDeckPanel(
            items: [item], busyQueueIDs: [], runStatus: .idle,
            editingPrompt: nil, expanded: .constant(true), onRetry: {},
            onRun: { _ in }, onEdit: { _ in }, onRemove: { _ in }
        )
        .environment(\.skinPalette, SkinPalette(.silver))
        let host = UIHostingController(rootView: panel)
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 320, height: 800))
        window.rootViewController = host
        window.makeKeyAndVisible()
        host.view.layoutIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.1))
        let height = host.sizeThatFits(in: CGSize(width: 320, height: 800)).height
        XCTAssertGreaterThan(height, 100)
        XCTAssertLessThan(height, 300)
        let image = UIGraphicsImageRenderer(bounds: window.bounds).image { context in
            UIColor.white.setFill()
            context.fill(window.bounds)
            host.view.layer.render(in: context.cgContext)
        }
        let attachment = XCTAttachment(image: image)
        attachment.name = "Expanded queue with one card"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    func testLongQueuePromptKeepsCardHeightBounded() {
        func cardHeight(for prompt: String) -> CGFloat {
            let item = QueueItem(
                queueID: "q_1", sessionID: "cs_1",
                createdAt: "2026-11-01T10:00:00.000Z", provider: nil, agent: nil,
                thoughtLevel: nil, model: nil, workdir: "/tmp",
                prompt: [.text(prompt)], conductorTemplate: nil,
                autoChooseEnabled: nil, preferred: false
            )
            let card = QueueCardView(
                item: item, position: 1, busy: false,
                onRun: {}, onEdit: {}, onRemove: {}
            )
            .environment(\.skinPalette, SkinPalette(.silver))
            let host = UIHostingController(rootView: card)
            return host.sizeThatFits(in: CGSize(width: 320, height: 2_000)).height
        }

        let shortHeight = cardHeight(for: "Short instruction")
        let longHeight = cardHeight(for: String(repeating: "Long queued instruction. ", count: 80))
        XCTAssertGreaterThan(shortHeight, 70)
        XCTAssertLessThan(shortHeight, 110)
        XCTAssertGreaterThan(longHeight, shortHeight)
        XCTAssertLessThan(longHeight - shortHeight, 100)
    }

    func testQueuePreviewMarksTruncatedTextAndPreservesShortText() {
        XCTAssertEqual(QueuePromptPreview.text("  short prompt  ", limit: 80), "short prompt")
        XCTAssertEqual(QueuePromptPreview.text("   ", limit: 80), "(attachments only)")
        XCTAssertEqual(
            QueuePromptPreview.text(String(repeating: "x", count: 81), limit: 80),
            String(repeating: "x", count: 80) + "…"
        )
        XCTAssertEqual(QueuePromptPreview.clippedText("short prompt"), "short prompt")
        XCTAssertEqual(
            QueuePromptPreview.clippedText(String(repeating: "x", count: 80) + "…"),
            String(repeating: "x", count: 80)
        )
    }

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

    /// The queue the mock server answers the queue GET with; tests mutate
    /// it to simulate the server-side effect of run/withdraw.
    private nonisolated(unsafe) static var mockQueue: [String] = []

    private func queueJSON() -> String {
        let items = Self.mockQueue.enumerated().map { index, queueID in
            """
            {"queue_id": "\(queueID)", "session_id": "cs_1",
             "created_at": "2026-11-01T10:0\(index):00.000Z", "provider": null, "agent": null,
             "thought_level": null, "model": null, "workdir": "/tmp",
             "prompt": [{"type": "text", "text": "queued text \(index)"}],
             "conductor_template": null, "preferred": \(index == 0)}
            """
        }.joined(separator: ",")
        return #"{"items": [\#(items)], "total": \#(Self.mockQueue.count)}"#
    }

    /// REST handler: history (empty), the queue, run and withdraw routes.
    /// `runSucceeds` decides the run route's status; failing withdraws use
    /// their own handler inline in the tests.
    private func installHandler(runSucceeds: Bool) {
        let queueBody = queueJSON
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let method = request.httpMethod ?? "GET"
            func json(_ status: Int, _ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            switch path {
            case "/api/sessions/cs_1/queue":
                if method == "GET" {
                    return json(200, queueBody())
                }
                return json(404, #"{"error":{"code":"not_found","message":"no route"}}"#)
            case "/api/sessions/cs_1/turns":
                // One active turn, so the artifacts re-check chain sees a
                // turn that can still write.
                return json(200, """
                {"items": [
                  {"turn_id": "tn_a", "session_id": "cs_1", "provider": "opencode", "agent": null,
                   "thought_level": null, "model": null, "workdir": "/tmp", "status": "running",
                   "stop_reason": null, "error_code": null, "error_message": null,
                   "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null,
                   "usage": null, "response": null, "resumed_from": null, "wait_kind": null,
                   "waiting_request": null, "steps_total": 1}
                ], "total": 1}
                """)
            case "/api/sessions/cs_1/messages":
                return json(200, #"{"items": [], "total": 0}"#)
            case "/api/sessions/cs_1/turns/tn_a/jobs":
                return json(200, #"{"items": [], "total": 0}"#)
            case "/api/sessions/cs_1/turns/tn_a/events":
                return json(200, #"{"items": [], "total": 0}"#)
            case "/api/sessions/cs_1":
                return json(200, #"{"session_id": "cs_1", "title": "T", "default_provider": null, "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z", "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null, "last_turn_status": null, "last_turn_created_at": null, "queued_count": 0}"#)
            case "/api/opened-sessions":
                if method == "POST" {
                    return json(200, #"{"session_id": "cs_1", "opened_at": "2026-11-01T10:00:00.000Z"}"#)
                }
                return json(200, #"{"items": [], "total": 0}"#)
            default:
                // The run route (POST …/queue/{id}/run).
                if path.hasPrefix("/api/sessions/cs_1/queue/"), path.hasSuffix("/run") {
                    if runSucceeds {
                        Self.mockQueue.removeFirst(min(1, Self.mockQueue.count))
                        return json(202, #"{"queue_id":"q_1","turn_id":"tn_queue","status":"pending"}"#)
                    }
                    return json(409, #"{"error":{"code":"session_busy","message":"cannot preempt"}}"#)
                }
                // The withdraw route (DELETE …/queue/{id}).
                if path.hasPrefix("/api/sessions/cs_1/queue/"), method == "DELETE" {
                    Self.mockQueue.removeAll()
                    return json(204, "")
                }
                // The artifacts route for the loader tests.
                if path == "/api/sessions/cs_1/turns/tn_a/artifacts" {
                    return json(200, """
                    {"items": [
                      {"turn_id": "tn_a", "session_id": "cs_1", "name": "plan", "job_id": "jb_1",
                       "formatted": true, "format": null, "update_mode": "overwrite",
                       "consume": "always", "version": 1, "content": "# Plan",
                       "created_at": "2026-11-01T10:00:00.000Z", "source_turn_id": null}
                    ], "total": 1}
                    """)
                }
                return json(404, #"{"error":{"code":"not_found","message":"no route"}}"#)
            }
        }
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

    private func makeTransport() -> ReplayingWebSocketTransport {
        // Handshake only; the tests drive REST, the channel stays quiet
        // (an exhausted script hangs like an idle live connection).
        ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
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

    private func startedModel(queueCount: Int) async throws -> SessionConsoleModel {
        installHandler(runSucceeds: true)
        let model = makeModel(transport: makeTransport())
        model.start()
        try await waitUntil { model.phase == .live }
        try await waitUntil { model.state.queue.count == queueCount }
        return model
    }

    // MARK: - Run results

    func testRunQueuedNowReportsStartedAndRefreshesTheList() async throws {
        Self.mockQueue = ["q_1", "q_2"]
        let model = try await startedModel(queueCount: 2)

        let item = try XCTUnwrap(model.state.queue.first)
        await model.runQueuedNow(item)

        guard case .started = model.queueRunStatus else {
            return XCTFail("expected started, got \(model.queueRunStatus)")
        }
        XCTAssertEqual(model.state.queue.count, 1)
        model.stop()
    }

    func testFailedRunOffersRetryWithTheTappedLabel() async throws {
        Self.mockQueue = ["q_1", "q_2"]
        installHandler(runSucceeds: false)
        let model = makeModel(transport: makeTransport())
        model.start()
        try await waitUntil { model.phase == .live }
        try await waitUntil { model.state.queue.count == 2 }

        let item = try XCTUnwrap(model.state.queue.last)
        await model.runQueuedNow(item)

        guard case .failed(let label, let queueID) = model.queueRunStatus else {
            return XCTFail("expected failed, got \(model.queueRunStatus)")
        }
        // The label is the tapped item's position (q2 = the second entry).
        XCTAssertEqual(label, "q2")
        XCTAssertEqual(queueID, "q_2")
        XCTAssertTrue(model.actionError?.contains("cannot preempt") ?? false)
        model.stop()
    }

    func testPreemptingRunDoesNotReportThatTheQueuedTurnStarted() async throws {
        Self.mockQueue = ["q_1"]
        installHandler(runSucceeds: true)
        let fallback = MockURLProtocol.handler
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            if path.hasSuffix("/queue/q_1/run") {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 202, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (
                    response,
                    Data(#"{"queue_id":"q_1","status":"preempting","preempting_turn_id":"tn_a"}"#.utf8)
                )
            }
            return try fallback!(request)
        }
        let model = makeModel(transport: makeTransport())
        model.start()
        try await waitUntil { model.phase == .live && model.state.queue.count == 1 }

        await model.runQueuedNow(try XCTUnwrap(model.state.queue.first))

        guard case .preempting(let label) = model.queueRunStatus else {
            return XCTFail("expected preempting, got \(model.queueRunStatus)")
        }
        XCTAssertEqual(label, "q1")
        XCTAssertEqual(model.state.queue.count, 1)
        model.stop()
    }

    func testFailedRunResponseShowsTheTurnFailureWithoutOfferingRetry() async throws {
        Self.mockQueue = ["q_1"]
        installHandler(runSucceeds: true)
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
            if path.hasSuffix("/queue/q_1/run") {
                Self.mockQueue = []
                return json(
                    202,
                    #"{"queue_id":"q_1","turn_id":"tn_failed","status":"failed"}"#
                )
            }
            if path == "/api/sessions/cs_1/turns/tn_failed" {
                return json(200, """
                {"turn_id":"tn_failed","session_id":"cs_1","provider":"opencode",
                 "agent":null,"thought_level":null,"model":null,"workdir":"/tmp",
                 "status":"failed","stop_reason":"dequeue_failed","error_code":"spawn_failed",
                 "error_message":"could not start","created_at":"2026-11-01T10:10:00.000Z",
                 "started_at":null,"finished_at":"2026-11-01T10:10:01.000Z","usage":null,
                 "response":null,"resumed_from":null,"wait_kind":null,"waiting_request":null,
                 "steps_total":1,"template_name":null}
                """)
            }
            return try fallback!(request)
        }
        let model = makeModel(transport: makeTransport())
        model.start()
        try await waitUntil { model.phase == .live && model.state.queue.count == 1 }

        await model.runQueuedNow(try XCTUnwrap(model.state.queue.first))

        XCTAssertEqual(model.queueRunStatus, .idle)
        XCTAssertTrue(model.actionError?.contains("failed turn") ?? false)
        XCTAssertEqual(model.state.turns["tn_failed"]?.turn.status, "failed")
        XCTAssertTrue(model.state.queue.isEmpty)
        model.stop()
    }

    func testRetryFailedQueueRunUsesTheFailedItem() async throws {
        Self.mockQueue = ["q_1", "q_2"]
        installHandler(runSucceeds: false)
        let model = makeModel(transport: makeTransport())
        model.start()
        try await waitUntil { model.phase == .live }
        try await waitUntil { model.state.queue.count == 2 }

        let item = try XCTUnwrap(model.state.queue.last)
        await model.runQueuedNow(item)
        guard case .failed = model.queueRunStatus else {
            return XCTFail("expected a failed run before retry")
        }

        installHandler(runSucceeds: true)
        await model.retryFailedQueueRun()

        guard case .started = model.queueRunStatus else {
            return XCTFail("expected the retry to start, got \(model.queueRunStatus)")
        }
        model.stop()
    }

    func testQueueLabelUsesTheCurrentPosition() async throws {
        Self.mockQueue = ["q_1", "q_2"]
        let model = try await startedModel(queueCount: 2)
        let second = try XCTUnwrap(model.state.queue.last)
        XCTAssertEqual(model.queueLabel(for: second), "q2")
        model.stop()
    }

    // MARK: - Withdraw / edit backfill

    func testWithdrawWithRefillSetsEditingStateAndCandidate() async throws {
        Self.mockQueue = ["q_1"]
        let model = try await startedModel(queueCount: 1)
        let item = try XCTUnwrap(model.state.queue.first)

        await model.withdrawQueued(item, refill: true)

        XCTAssertEqual(model.refillCandidate?.queueID, "q_1")
        XCTAssertEqual(model.editingQueuePrompt, "queued text 0")
        XCTAssertEqual(model.state.queue.count, 0)
        model.stop()
    }

    func testPublishSuccessClearsTheEditingState() async throws {
        Self.mockQueue = ["q_1"]
        let model = try await startedModel(queueCount: 1)
        let item = try XCTUnwrap(model.state.queue.first)
        await model.withdrawQueued(item, refill: true)
        XCTAssertNotNil(model.editingQueuePrompt)

        let body = PublishModels.TurnPublishBody(workdir: "/tmp", text: nil, prompt: [.text("edited text")])
        _ = await model.publish(body)
        XCTAssertNil(model.editingQueuePrompt)
        model.stop()
    }

    func testWithdrawWithoutRefillShowsTheToast() async throws {
        Self.mockQueue = ["q_1"]
        let model = try await startedModel(queueCount: 1)
        let item = try XCTUnwrap(model.state.queue.first)

        await model.withdrawQueued(item, refill: false)

        XCTAssertEqual(model.withdrawnPrompt, "queued text 0")
        XCTAssertNil(model.refillCandidate)
        model.stop()
    }

    // MARK: - Artifacts per turn

    func testArtifactsLoadOncePerLoadKey() async throws {
        Self.mockQueue = []
        installHandler(runSucceeds: true)
        let model = makeModel(transport: makeTransport())
        model.start()
        try await waitUntil { model.phase == .live }

        await model.loadArtifactsIfStale(turnID: "tn_a", loadKey: "running|0")
        XCTAssertEqual(model.artifacts(forTurn: "tn_a").count, 1)
        XCTAssertEqual(model.artifacts(forTurn: "tn_a")[0].name, "plan")

        // The same key again: no second fetch (the recorded request count
        // stays put).
        let recordedAfterFirst = MockURLProtocol.recordedRequests.count
        await model.loadArtifactsIfStale(turnID: "tn_a", loadKey: "running|0")
        XCTAssertEqual(MockURLProtocol.recordedRequests.count, recordedAfterFirst)

        // A key change refetches once — including a finished-job count that
        // moves while the turn stays `running` (review finding: mid-turn
        // artifact writes previously never surfaced).
        await model.loadArtifactsIfStale(turnID: "tn_a", loadKey: "running|1")
        XCTAssertEqual(
            MockURLProtocol.recordedRequests.count, recordedAfterFirst + 1,
            "a finished-job count change should refetch the artifacts once"
        )
        await model.loadArtifactsIfStale(turnID: "tn_a", loadKey: "completed|2|0")
        XCTAssertEqual(MockURLProtocol.recordedRequests.count, recordedAfterFirst + 2)
        model.stop()
    }

    func testTrailingCheckRepeatsWhileTheTurnIsActive() async throws {
        // podium publishes some step outputs' job frame before processing
        // and persisting the artifact — the follow-up work can take longer
        // than any fixed delay, so a single re-check cannot guarantee it.
        // The chain reads once per interval while the turn stays active
        // (review finding) and stopping the session cancels it.
        Self.mockQueue = []
        installHandler(runSucceeds: true)
        let model = makeModel(transport: makeTransport())
        model.artifactsTrailingCheckDelay = 0.1
        model.start()
        try await waitUntil { model.phase == .live }

        await model.loadArtifactsIfStale(turnID: "tn_a", loadKey: "running|0|0")
        let afterLoad = MockURLProtocol.recordedRequests.count
        try await Task.sleep(nanoseconds: 450_000_000)
        let readCount = MockURLProtocol.recordedRequests.count - afterLoad
        XCTAssertGreaterThanOrEqual(
            readCount, 3,
            "the chain re-reads once per interval while the turn is active (got \(readCount))"
        )
        model.stop()
        let afterStop = MockURLProtocol.recordedRequests.count
        try await Task.sleep(nanoseconds: 350_000_000)
        XCTAssertEqual(
            MockURLProtocol.recordedRequests.count, afterStop,
            "stopping the session cancels the chain"
        )
    }

    func testLoadKeyCountsFinishedJobsAndRevisions() throws {
        let turnJSON = """
        {"turn_id": "tn_k", "session_id": "cs_1", "provider": null, "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "running",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null,
         "usage": null, "response": null, "resumed_from": null, "wait_kind": null,
         "waiting_request": null, "steps_total": 2}
        """
        func jobJSON(_ jobID: String, _ status: String, revision: Int?) -> String {
            let revisionJSON = revision.map { ", \"execution_revision\": \($0)" } ?? ""
            return """
            {"job_id": "\(jobID)", "turn_id": "tn_k", "session_id": "cs_1", "kind": "step",
             "step_id": "s1", "seq": 1, "provider": null, "agent": null, "status": "\(status)",
             "error_code": null, "error_message": null,
             "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null,
             "wait_kind": null, "waiting_request": null, "step_type": "agent",
             "iteration": 1\(revisionJSON)}
            """
        }
        func entry(_ jobs: [(String, String, Int?)]) -> TurnEntry {
            var turnEntry = TurnEntry(turn: Fixtures.turn(turnJSON))
            turnEntry.jobs = jobs.map { Fixtures.job(jobJSON($0.0, $0.1, revision: $0.2)) }
            return turnEntry
        }

        let model = makeModel(transport: makeTransport())
        let fresh = entry([("jb_1", "running", nil), ("jb_2", "pending", nil)])
        XCTAssertEqual(model.artifactsLoadKey(for: fresh), "running|0|0")
        // A waiting job is not finished; the key stays put.
        let waiting = entry([("jb_1", "waiting_human", 3), ("jb_2", "running", nil)])
        XCTAssertEqual(model.artifactsLoadKey(for: waiting), "running|0|3")
        // Finished jobs move the key without a status change.
        let one = entry([("jb_1", "completed", 4), ("jb_2", "running", nil)])
        XCTAssertEqual(model.artifactsLoadKey(for: one), "running|1|4")
        let two = entry([("jb_1", "completed", 4), ("jb_2", "failed", 6)])
        XCTAssertEqual(model.artifactsLoadKey(for: two), "running|2|10")
        // A running job that progressed (record writes push job frames with
        // a larger revision) moves the key too — same-job artifact rewrites
        // surface (review finding).
        let progressed = entry([("jb_1", "running", 4), ("jb_2", "pending", nil)])
        XCTAssertEqual(model.artifactsLoadKey(for: progressed), "running|0|4")
        // Old servers omit the field entirely.
        let legacy = entry([("jb_1", "running", nil)])
        XCTAssertEqual(model.artifactsLoadKey(for: legacy), "running|0|0")
        model.stop()
    }
}
