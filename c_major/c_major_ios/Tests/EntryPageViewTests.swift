import Foundation
import XCTest
@testable import c_major_ios

@MainActor
final class EntryPageViewTests: XCTestCase {
    override func setUp() {
        super.setUp()
        MockURLProtocol.reset()
    }

    override func tearDown() {
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func row(id: String, openedAt: String?) -> SessionListModel.Row {
        let session = SessionItem(
            sessionID: id,
            title: id,
            defaultProvider: nil,
            defaultWorkdir: nil,
            createdAt: "2026-11-01T10:00:00.000Z",
            updatedAt: "2026-11-01T10:00:00.000Z",
            activeTurn: nil,
            lastTurnStatus: nil,
            lastTurnCreatedAt: nil,
            waitingHuman: nil,
            firstTemplateName: nil
        )
        return SessionListModel.Row(session: session, openedAt: openedAt)
    }

    func testRecentSessionsExcludeRowsAlreadyOpen() {
        let opened = row(id: "opened", openedAt: "2026-11-01T11:00:00.000Z")
        let closed = row(id: "closed", openedAt: nil)

        let rows = sessionRowsForOpenPage([opened, closed], isSearching: false)

        XCTAssertEqual(rows.map(\.id), ["closed"])
    }

    func testSearchResultsIncludeRowsAlreadyOpen() {
        let opened = row(id: "opened", openedAt: "2026-11-01T11:00:00.000Z")
        let closed = row(id: "closed", openedAt: nil)

        let rows = sessionRowsForOpenPage([opened, closed], isSearching: true)

        XCTAssertEqual(rows.map(\.id), ["opened", "closed"])
    }

    func testExpiredAccountWaitsForExplicitSignInRequest() {
        XCTAssertFalse(ConductorFlowView.shouldShowSignIn(
            accountExists: true,
            isExpired: true,
            signInRequested: false
        ))
        XCTAssertTrue(ConductorFlowView.shouldShowSignIn(
            accountExists: true,
            isExpired: true,
            signInRequested: true
        ))
        XCTAssertTrue(ConductorFlowView.shouldShowSignIn(
            accountExists: false,
            isExpired: false,
            signInRequested: false
        ))
    }

    func testConductorSignInReusesKnownServerWithoutAddingAField() {
        XCTAssertEqual(
            ConductorSignInView.initialServerBaseURL(
                savedServerBaseURL: "https://saved.example.com",
                suggestedServerBaseURL: "https://typed.example.com"
            ),
            "https://saved.example.com"
        )
        XCTAssertEqual(
            ConductorSignInView.initialServerBaseURL(
                savedServerBaseURL: nil,
                suggestedServerBaseURL: "https://typed.example.com"
            ),
            "https://typed.example.com"
        )
        XCTAssertFalse(ConductorSignInView.shouldShowServerField(
            serverBaseURL: "https://typed.example.com"
        ))
        XCTAssertTrue(ConductorSignInView.shouldShowServerField(serverBaseURL: "  "))
    }

    func testLatestUserMessageSearchesOlderPagesAndSkipsAgentEchoes() async throws {
        installMessageHistory()
        let message = try await repository().latestUserMessage(sessionID: "cs_1", pageSize: 2)

        XCTAssertEqual(message?.text, "Chosen answer")
        XCTAssertEqual(
            MockURLProtocol.recordedRequests.compactMap { request in
                URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?
                    .queryItems?.first(where: { $0.name == "offset" })?.value
            },
            ["0", "3", "1"]
        )
    }

    func testOpenSessionPreviewPublishesTheLatestUserMessage() async {
        installMessageHistory()
        let server = ServerConnection(
            id: UUID(),
            name: "Studio",
            baseURL: "http://127.0.0.1:4099",
            authKind: .none,
            username: "",
            createdAt: Date()
        )
        let model = PadOpenSessionPreviewModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )

        await model.load(sessionID: "cs_1")

        XCTAssertEqual(model.messageText, "Chosen answer")
        XCTAssertFalse(model.isLoading)
    }

    private func repository() -> SessionRepository {
        SessionRepository(client: PodiumClient(
            baseURL: URL(string: "http://127.0.0.1:4099")!,
            auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        ))
    }

    private func installMessageHistory() {
        let messages = [
            messageJSON(id: 1, role: "user", origin: "podium", text: "First input"),
            messageJSON(id: 2, role: "user", origin: "human", text: "Chosen answer"),
            messageJSON(id: 3, role: "assistant", origin: "agent", text: "Response"),
            messageJSON(id: 4, role: "reasoning", origin: "agent", text: "Thinking"),
            messageJSON(id: 5, role: "user", origin: "agent", text: "Prompt echo"),
        ]
        MockURLProtocol.handler = { request in
            let components = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)
            let query = Dictionary(uniqueKeysWithValues: (components?.queryItems ?? []).map {
                ($0.name, $0.value ?? "")
            })
            let offset = Int(query["offset"] ?? "0") ?? 0
            let limit = Int(query["limit"] ?? "50") ?? 50
            let end = min(messages.count, offset + limit)
            let page = offset < end ? Array(messages[offset ..< end]) : []
            let body = "{\"items\":[\(page.joined(separator: ","))],\"total\":\(messages.count)}"
            let response = HTTPURLResponse(
                url: request.url!,
                statusCode: 200,
                httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(body.utf8))
        }
    }

    private func messageJSON(id: Int, role: String, origin: String, text: String) -> String {
        """
        {"id":\(id),"turn_id":"tn_1","session_id":"cs_1","message_id":"m_\(id)",
        "role":"\(role)","subagent":null,"origin":"\(origin)",
        "content":[{"type":"text","text":"\(text)"}],"text":"\(text)",
        "started_at":"2026-11-01T10:00:00.000Z","ended_at":null,"job_id":null,"request_id":null}
        """
    }
}
