import Combine
import XCTest
@testable import c_major_ios

/// ComposerModel send rules: success clears exactly the sent snapshot;
/// anything typed or attached while the request is in flight is newer,
/// unsent input and must survive (review finding 3).
@MainActor
final class ComposerModelSendTests: XCTestCase {
    private var server: ServerConnection!
    private var directory: URL!
    private var draftStore: DraftStore!

    override func setUpWithError() throws {
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("composer-\(UUID().uuidString)", isDirectory: true)
        draftStore = DraftStore(directory: directory)
        MockURLProtocol.reset()
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func makeConsole(publishDelayNanos: UInt64) -> SessionConsoleModel {
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions/cs_1/turns" {
                // The URLProtocol handler is synchronous; block its queue
                // briefly so the test can type "during the flight".
                Thread.sleep(forTimeInterval: Double(publishDelayNanos) / 1_000_000_000)
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 202, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(#"{"session_id": "cs_1", "turn_id": "tn_1", "status": "pending"}"#.utf8))
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 404, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"error":{"code":"not_found","message":"no route"}}"#.utf8))
        }
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!, auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        let transport = ReplayingWebSocketTransport(scripts: [[
            #"{"frame":"hello","version":"p","protocol":1}"#,
            #"{"frame":"sub_ack","sub_id":"s1","scope":{"session_id":"cs_1"}}"#,
        ]])
        let channel = SessionChannel(
            server: server, credential: PodiumCredential(authKind: .none),
            target: .session("cs_1"), transportFactory: { transport }
        )
        return SessionConsoleModel(
            server: server, sessionID: "cs_1",
            repository: SessionRepository(client: client), channel: channel
        )
    }

    private func makeComposer(console: SessionConsoleModel) -> ComposerModel {
        ComposerModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            sessionKey: "cs_1",
            draftStore: draftStore,
            uploader: AttachmentUploader(configuration: MockURLProtocol.makeConfiguration()),
            console: console,
            networkSession: MockURLProtocol.makeSession()
        )
    }

    func testConsoleChangeRefreshesComposerState() {
        let console = makeConsole(publishDelayNanos: 0)
        let composer = makeComposer(console: console)
        var notifications = 0
        let subscription = composer.objectWillChange.sink {
            notifications += 1
        }

        console.reportActionError("probe")

        XCTAssertGreaterThan(notifications, 0)
        subscription.cancel()
    }

    func testSendWithNoMidFlightEditsClearsTextAndSentAttachments() async throws {
        let console = makeConsole(publishDelayNanos: 20_000_000)
        XCTAssertEqual(console.timelineFollowRequestID, 0)
        let composer = makeComposer(console: console)
        let sent = DraftAttachment(
            id: UUID(), name: "shot.png", size: 3, localFileName: nil, uploadedURI: "file:///uploads/s/shot.png"
        )
        composer.draft.text = "sent text"
        composer.draft.autoChooseEnabled = true
        composer.draft.template = "demo"
        composer.draft.attachments = [sent]

        await composer.send()

        XCTAssertEqual(composer.draft.text, "", "the sent text is cleared")
        XCTAssertTrue(composer.draft.attachments.isEmpty, "the sent attachment is removed")
        XCTAssertFalse(composer.draft.autoChooseEnabled, "AUTO CHOOSE closes on success")
        XCTAssertEqual(composer.draft.template, "demo", "selectors survive")
        XCTAssertEqual(draftStore.draft(serverID: server.id, sessionKey: "cs_1").text, "", "the store matches")
        XCTAssertEqual(console.timelineFollowRequestID, 1, "a successful send requests bottom following")
    }

    func testSendKeepsContentTypedDuringFlight() async throws {
        let console = makeConsole(publishDelayNanos: 200_000_000)
        let composer = makeComposer(console: console)
        let sent = DraftAttachment(
            id: UUID(), name: "first.png", size: 3, localFileName: nil, uploadedURI: "file:///uploads/s/first.png"
        )
        composer.draft.text = "sent text"
        composer.draft.attachments = [sent]

        let sendTask = Task { await composer.send() }
        // While the publish request is in flight, the user types more and
        // attaches another file (a real local file, like a freshly picked
        // one waiting for its upload).
        try await Task.sleep(nanoseconds: 30_000_000)
        composer.draft.text = "sent text plus later typing"
        let added = try draftStore.importAttachment(
            serverID: server.id, sessionKey: "cs_1", name: "later.png", data: Data([7, 8, 9])
        )
        composer.draft.attachments.append(added)

        await sendTask.value

        XCTAssertEqual(
            composer.draft.text,
            " plus later typing",
            "only the text added after the send snapshot remains"
        )
        XCTAssertEqual(composer.draft.attachments.map { $0.id }, [added.id], "the sent attachment goes, the later one stays")
        XCTAssertEqual(
            draftStore.draft(serverID: server.id, sessionKey: "cs_1").text,
            " plus later typing"
        )
        XCTAssertFalse(composer.draft.autoChooseEnabled)
        // The mid-flight attachment's local file must exist — the earlier
        // cleanup deleted every file in the persisted draft, which by then
        // already included the mid-flight item.
        let keptURL = try XCTUnwrap(draftStore.attachmentURL(serverID: server.id, sessionKey: "cs_1", added))
        XCTAssertTrue(FileManager.default.fileExists(atPath: keptURL.path), "the mid-flight attachment's file survives the send cleanup")
    }

    func testSendCleanupKeepsInsertionsAndRemovesTheSubmittedSnapshot() {
        XCTAssertEqual(
            ComposerModel.textAddedAfterSend(
                current: "sent middle after",
                sent: "sent middle"
            ),
            " after"
        )
        XCTAssertEqual(
            ComposerModel.textAddedAfterSend(
                current: "before sent middle",
                sent: "sent middle"
            ),
            "before "
        )
        XCTAssertEqual(
            ComposerModel.textAddedAfterSend(current: "sent", sent: "sent text"),
            "sent",
            "shortening the submitted text is an edit that must remain"
        )
        XCTAssertEqual(
            ComposerModel.textAddedAfterSend(current: "hello", sent: "hello world"),
            "hello"
        )
        XCTAssertEqual(
            ComposerModel.textAddedAfterSend(current: "entirely new input", sent: "XYZ"),
            "entirely new input"
        )
        XCTAssertEqual(
            ComposerModel.textAddedAfterSend(
                current: "before sent middle after",
                sent: "sent middle"
            ),
            "before sent middle after",
            "an edited snapshot is kept when its original position is ambiguous"
        )
    }

    func testDeclaredAnswerStaysForRepeatedFramesAndResetsForANewJob() throws {
        let console = makeConsole(publishDelayNanos: 0)
        let composer = makeComposer(console: console)
        composer.draft.text = "ordinary draft"
        let request = try JSONDecoder().decode(
            WaitingRequest.self,
            from: Data(#"{"kind":"input","title":"Notes","description":"","options":[],"phase":"input"}"#.utf8)
        )
        let turn = Fixtures.runningTurn(
            waitKind: "declared",
            waitJSON: #"{"kind":"input","title":"Notes","description":"","options":[],"phase":"input"}"#
        )
        let fallback = SessionConsoleModel.WaitingContext(
            turn: turn, jobID: nil, request: request
        )

        composer.syncTakeOver(waiting: fallback)
        composer.answerText = "answer in progress"
        let first = SessionConsoleModel.WaitingContext(
            turn: turn, jobID: "jb_1", request: request
        )
        composer.syncTakeOver(waiting: first)
        XCTAssertEqual(
            composer.answerText,
            "answer in progress",
            "adding the matching job id does not replace the answer"
        )
        composer.syncTakeOver(waiting: first)
        XCTAssertEqual(composer.answerText, "answer in progress")

        let second = SessionConsoleModel.WaitingContext(
            turn: turn, jobID: "jb_2", request: request
        )
        composer.syncTakeOver(waiting: second)
        XCTAssertEqual(composer.answerText, "", "an answer from another job cannot carry over")
        XCTAssertEqual(composer.frozenDraft?.text, "ordinary draft")

        composer.syncTakeOver(waiting: nil)
        XCTAssertEqual(composer.draft.text, "ordinary draft")
        XCTAssertNil(composer.frozenDraft)
    }

    func testDeclaredFallbackWaitsUseContentWhenRequestIDsAreEmpty() throws {
        let console = makeConsole(publishDelayNanos: 0)
        let composer = makeComposer(console: console)
        let firstRequest = try JSONDecoder().decode(
            WaitingRequest.self,
            from: Data(#"{"kind":"input","title":"First","description":"","options":[],"phase":"input","request_id":""}"#.utf8)
        )
        let secondRequest = try JSONDecoder().decode(
            WaitingRequest.self,
            from: Data(#"{"kind":"input","title":"Second","description":"","options":[],"phase":"input","request_id":""}"#.utf8)
        )
        let firstTurn = Fixtures.runningTurn(
            waitKind: "declared",
            waitJSON: #"{"kind":"input","title":"First","description":"","options":[],"phase":"input","request_id":""}"#
        )
        let secondTurn = Fixtures.runningTurn(
            waitKind: "declared",
            waitJSON: #"{"kind":"input","title":"Second","description":"","options":[],"phase":"input","request_id":""}"#
        )

        composer.syncTakeOver(waiting: SessionConsoleModel.WaitingContext(
            turn: firstTurn, jobID: nil, request: firstRequest
        ))
        composer.answerText = "old answer"
        composer.syncTakeOver(waiting: SessionConsoleModel.WaitingContext(
            turn: secondTurn, jobID: nil, request: secondRequest
        ))

        XCTAssertEqual(composer.answerText, "")
    }

    func testQueueRefillWaitsForMarkedTextToFinish() {
        let console = makeConsole(publishDelayNanos: 0)
        let composer = makeComposer(console: console)
        composer.draft.text = "current"
        let first = Fixtures.queueItem("""
        {"queue_id":"q_1","session_id":"cs_1","created_at":"2026-11-01T10:00:00.000Z",
         "provider":null,"agent":null,"thought_level":null,"model":null,"workdir":"/tmp",
         "prompt":[{"type":"text","text":"first"}],"conductor_template":null,
         "preferred":false}
        """)
        let second = Fixtures.queueItem("""
        {"queue_id":"q_2","session_id":"cs_1","created_at":"2026-11-01T10:00:01.000Z",
         "provider":null,"agent":null,"thought_level":null,"model":null,"workdir":"/tmp",
         "prompt":[{"type":"text","text":"second"}],"conductor_template":null,
         "preferred":false}
        """)

        composer.textCursorChanged(7, composing: true)
        composer.consumeRefill(first)
        composer.consumeRefill(second)
        XCTAssertEqual(composer.draft.text, "current")

        composer.textCursorChanged(7, composing: false)
        XCTAssertEqual(composer.draft.text, "current\nfirst\nsecond")
    }
}
