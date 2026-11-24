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

        XCTAssertEqual(composer.draft.text, "sent text plus later typing", "the mid-flight typing is unsent input and survives")
        XCTAssertEqual(composer.draft.attachments.map { $0.id }, [added.id], "the sent attachment goes, the later one stays")
        XCTAssertEqual(draftStore.draft(serverID: server.id, sessionKey: "cs_1").text, "sent text plus later typing")
        XCTAssertFalse(composer.draft.autoChooseEnabled)
        // The mid-flight attachment's local file must exist — the earlier
        // cleanup deleted every file in the persisted draft, which by then
        // already included the mid-flight item.
        let keptURL = try XCTUnwrap(draftStore.attachmentURL(serverID: server.id, sessionKey: "cs_1", added))
        XCTAssertTrue(FileManager.default.fileExists(atPath: keptURL.path), "the mid-flight attachment's file survives the send cleanup")
    }
}
