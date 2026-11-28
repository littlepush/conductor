import XCTest
@testable import c_major_ios

/// The artifact endpoints (api.md §4.2c): list and single-artifact request
/// shapes, decoding, name encoding, and the preview fields.
final class ArtifactEndpointsTests: XCTestCase {
    private let base = URL(string: "http://127.0.0.1:4099")!

    override func setUp() {
        super.setUp()
        MockURLProtocol.reset()
    }

    private func makeRepository() -> SessionRepository {
        SessionRepository(client: PodiumClient(
            baseURL: base, auth: PodiumCredential(authKind: .none),
            timeout: 5, session: MockURLProtocol.makeSession()
        ))
    }

    private func recordedPath() throws -> String {
        try XCTUnwrap(MockURLProtocol.recordedRequests.last?.url?.path)
    }

    func testListUsesTheTurnArtifactsEndpointAndDecodes() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/sessions/cs_1/turns/tn_2/artifacts", status: 200,
            body: """
            {"items": [
              {"turn_id": "tn_2", "session_id": "cs_1", "name": "plan", "job_id": "jb_9",
               "formatted": true, "format": {"type": "markdown"}, "update_mode": "overwrite",
               "consume": "always", "version": "01JCVTQF8P4K0Z3M7S2N6R9BHD", "content": "# Plan",
               "created_at": "2026-11-01T10:00:00.000Z", "source_turn_id": null,
               "consumed_at": "2026-11-01T11:00:00.000Z"}
            ], "total": 1}
            """
        )
        let items = try await makeRepository().artifacts(sessionID: "cs_1", turnID: "tn_2")
        XCTAssertEqual(try recordedPath(), "/api/sessions/cs_1/turns/tn_2/artifacts")
        XCTAssertEqual(items.count, 1)
        let artifact = try XCTUnwrap(items.first)
        XCTAssertEqual(artifact.name, "plan")
        XCTAssertEqual(artifact.jobID, "jb_9")
        XCTAssertEqual(artifact.version, "01JCVTQF8P4K0Z3M7S2N6R9BHD")
        XCTAssertEqual(artifact.previewText, "# Plan")
        XCTAssertEqual(artifact.updateMode, "overwrite")
        XCTAssertEqual(artifact.consume, "always")
        // A formatter artifact renders as markdown.
        XCTAssertTrue(artifact.rendersAsMarkdown)
    }

    func testSingleArtifactEncodesNameAndDecodesContent() async throws {
        // A name with a space exercises the client's URL composition: the
        // raw name goes into the path, the built URL percent-encodes it.
        let body = """
        {"turn_id": "tn_2", "session_id": "cs_1", "name": "review verdict", "job_id": "jb_1",
         "formatted": false, "format": null, "update_mode": "overwrite",
         "consume": "once", "version": 1, "content": "",
         "created_at": "2026-11-01T10:00:00.000Z", "source_turn_id": "tn_1"}
        """
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            let target = "/api/sessions/cs_1/turns/tn_2/artifacts/review verdict"
            guard path == target || path == target.replacingOccurrences(of: " ", with: "%20") else {
                throw URLError(.unsupportedURL)
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(body.utf8))
        }
        let artifact = try await makeRepository().artifact(
            sessionID: "cs_1", turnID: "tn_2", name: "review verdict"
        )
        let rawRequest = try XCTUnwrap(MockURLProtocol.recordedRequests.last?.url?.absoluteString)
        XCTAssertTrue(rawRequest.contains("review%20verdict"))
        XCTAssertEqual(artifact.name, "review verdict")
        XCTAssertEqual(artifact.sourceTurnID, "tn_1")
        // An empty stored value has no readable preview text.
        XCTAssertNil(artifact.previewText)
    }

    func testTransitionsUseTheTurnEndpointAndDecodeInOrder() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/sessions/cs_1/turns/tn_2/transitions", status: 200,
            body: """
            {"items": [
              {"id": 4, "from_job_id": "jb_1", "step_id": "write", "matched": 0,
               "detail": {"rules": [{"index": 0, "when": {"status": "completed"}, "to": "review"}]},
               "next_step_id": "review", "created_at": "2026-11-01T10:01:00.000Z"},
              {"id": 5, "from_job_id": "jb_2", "step_id": "review", "matched": null,
               "detail": {"tables": []}, "next_step_id": null,
               "created_at": "2026-11-01T10:02:00.000Z"}
            ], "total": 2}
            """
        )

        let items = try await makeRepository().transitions(sessionID: "cs_1", turnID: "tn_2")
        XCTAssertEqual(try recordedPath(), "/api/sessions/cs_1/turns/tn_2/transitions")
        XCTAssertEqual(items.map(\.id), [4, 5])
        XCTAssertEqual(items.first?.fromJobID, "jb_1")
        XCTAssertEqual(items.first?.nextStepID, "review")
        XCTAssertNil(items.last?.matched)
    }

    func testPreviewTextAndMarkdownDecision() throws {
        func item(content: String?, formatted: Bool, format: JSONValue?) throws -> ArtifactItem {
            let formatJSON: String
            switch format {
            case .string(let kind): formatJSON = "\"\(kind)\""
            case .object(let object):
                let type = object["type"]?.stringValue ?? ""
                formatJSON = "{\"type\": \"\(type)\"}"
            default: formatJSON = "null"
            }
            let contentJSON = content.map { $0.isEmpty ? "\"\"" : "\"\(content!)\"" } ?? "null"
            let json = """
            {"turn_id": "t", "session_id": "s", "name": "n", "job_id": "j",
             "formatted": \(formatted), "format": \(formatJSON),
             "update_mode": "overwrite", "consume": "always", "version": 1,
             "content": \(contentJSON),
             "created_at": "2026-11-01T10:00:00.000Z", "source_turn_id": null}
            """
            return try JSONDecoder().decode(ArtifactItem.self, from: Data(json.utf8))
        }

        // String content previews verbatim; a markdown declaration renders rich.
        XCTAssertTrue(try item(content: "# x", formatted: false, format: .string("markdown")).rendersAsMarkdown)
        XCTAssertTrue(try item(content: "# x", formatted: false, format: .object(["type": .string("markdown")])).rendersAsMarkdown)
        XCTAssertTrue(try item(content: "# x", formatted: true, format: nil).rendersAsMarkdown)
        // Plain values render verbatim.
        XCTAssertFalse(try item(content: "42", formatted: false, format: nil).rendersAsMarkdown)
        // Missing content has neither text nor markdown.
        XCTAssertNil(try item(content: nil, formatted: false, format: nil).previewText)
    }
}
