import XCTest
@testable import c_major_ios

/// The file endpoints: request shapes per api.md §13/§15 (session-level vs
/// workdir-level vs attachments), response decoding and the image whitelist.
final class FileEndpointsTests: XCTestCase {
    private let base = URL(string: "http://127.0.0.1:4099")!
    private let auth = PodiumCredential(authKind: .token, username: nil, credential: "tok")

    override func setUp() {
        super.setUp()
        MockURLProtocol.reset()
    }

    private func makeRepository() -> SessionRepository {
        SessionRepository(client: PodiumClient(
            baseURL: base, auth: auth, timeout: 5, session: MockURLProtocol.makeSession()
        ))
    }

    /// The query of the recorded request.
    private func recordedQuery() throws -> [String: String] {
        let request = try XCTUnwrap(MockURLProtocol.recordedRequests.last)
        let components = try XCTUnwrap(URLComponents(url: try XCTUnwrap(request.url), resolvingAgainstBaseURL: false))
        let items = components.queryItems ?? []
        return Dictionary(uniqueKeysWithValues: items.map { ($0.name, $0.value ?? "") })
    }

    private func recordedPath() throws -> String {
        try XCTUnwrap(MockURLProtocol.recordedRequests.last?.url?.path)
    }

    private func recordedHeader(_ name: String) throws -> String? {
        try XCTUnwrap(MockURLProtocol.recordedRequests.last?.value(forHTTPHeaderField: name))
    }

    // MARK: - Session-level vs workdir-level

    func testSessionLevelBrowseUsesSessionEndpoint() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/sessions/cs_1/fs", status: 200,
            body: #"{"path":"src","parent":"","entries":[{"name":"util.py","type":"file","size":10,"modified_at":"2026-11-01T10:00:00.000Z"}],"truncated":false}"#
        )
        let request = FileRequest.path("/w/src/util.py", workdir: "/w", sessionID: "cs_1")
        let listing = try await makeRepository().browseFiles(request, path: "src")
        XCTAssertEqual(try recordedPath(), "/api/sessions/cs_1/fs")
        XCTAssertEqual(try recordedQuery()["path"], "src")
        XCTAssertEqual(listing.entries.count, 1)
        XCTAssertFalse(listing.entries[0].isDirectory)
        XCTAssertEqual(listing.entries[0].size, 10)
    }

    func testOutsideWorkdirBrowseUsesWorkdirEndpoint() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/fs/browse", status: 200,
            body: #"{"path":"/tmp/out","parent":null,"entries":[{"name":"sub","type":"dir","size":null,"modified_at":null}],"truncated":false}"#
        )
        let request = FileRequest.path("/tmp/out/shot.png", workdir: "/w", sessionID: "cs_1")
        let listing = try await makeRepository().browseFiles(request, path: "")
        XCTAssertEqual(try recordedPath(), "/api/fs/browse")
        let query = try recordedQuery()
        XCTAssertEqual(query["workdir"], "/tmp/out")
        XCTAssertEqual(query["path"], "")
        XCTAssertTrue(try XCTUnwrap(listing.entries.first).isDirectory)
    }

    func testContentReadsSessionEndpointInsideWorkdir() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/sessions/cs_1/fs/content", status: 200,
            body: #"{"path":"a.md","name":"a.md","size":12,"binary":false,"encoding":"utf-8","lines":1,"truncated":false,"content":"hello doc"}"#
        )
        let request = FileRequest.path("/w/a.md", workdir: "/w", sessionID: "cs_1")
        let content = try await makeRepository().fileContent(request)
        XCTAssertEqual(try recordedPath(), "/api/sessions/cs_1/fs/content")
        XCTAssertEqual(content.content, "hello doc")
        XCTAssertFalse(content.binary)
    }

    func testRawImageReadsWorkdirEndpointOutside() async throws {
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/api/fs/raw")
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "image/png"]
            )!
            return (response, Data([0x89, 0x50]))
        }
        let request = FileRequest.path("/tmp/out/shot.png", workdir: "/w", sessionID: "cs_1")
        let data = try await makeRepository().rawImageData(request)
        XCTAssertEqual(data, Data([0x89, 0x50]))
    }

    func testDownloadRequestCarriesAuthHeaderAndQuery() throws {
        let repository = makeRepository()
        let inside = repository.downloadRequest(
            FileRequest(source: .workdir(sessionID: "cs_1", root: "/w"),
                        relativePath: "report.pdf", displayName: "report.pdf")
        )
        XCTAssertEqual(inside?.url?.path, "/api/sessions/cs_1/fs/download")
        XCTAssertEqual(inside?.value(forHTTPHeaderField: "Authorization"), "Bearer tok")
        let outside = repository.downloadRequest(
            FileRequest(source: .workdir(sessionID: nil, root: "/tmp/out"),
                        relativePath: "shot.png", displayName: "shot.png")
        )
        XCTAssertEqual(outside?.url?.path, "/api/fs/download")
        let components = try XCTUnwrap(URLComponents(url: try XCTUnwrap(outside?.url), resolvingAgainstBaseURL: false))
        let query = Dictionary(uniqueKeysWithValues: (components.queryItems ?? []).map { ($0.name, $0.value ?? "") })
        XCTAssertEqual(query["workdir"], "/tmp/out")
        XCTAssertEqual(query["path"], "shot.png")
    }

    func testAttachmentReadsUploadEndpoint() async throws {
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/api/sessions/cs_1/attachments/shot.png")
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "image/png"]
            )!
            return (response, Data("bytes".utf8))
        }
        let data = try await makeRepository().attachmentData(sessionID: "cs_1", name: "shot.png")
        XCTAssertEqual(data, Data("bytes".utf8))
    }

    func testFileNamesPercentEncodeIntoPaths() throws {
        // A file name with a space stays one path segment, encoded.
        let repository = makeRepository()
        let request = repository.downloadRequest(
            FileRequest(source: .attachment(sessionID: "cs_1", name: "my shot.png"),
                        relativePath: "my shot.png", displayName: "my shot.png")
        )
        XCTAssertEqual(try XCTUnwrap(request?.url?.path), "/api/sessions/cs_1/attachments/my shot.png")
    }

    // MARK: - Image whitelist

    func testImageWhitelist() {
        XCTAssertTrue(FSImages.isImageFile("a.PNG"))
        XCTAssertTrue(FSImages.isImageFile("b.jpeg"))
        XCTAssertTrue(FSImages.isImageFile("c.svg"))
        XCTAssertFalse(FSImages.isImageFile("d.pdf"))
        XCTAssertFalse(FSImages.isImageFile("e"))
        XCTAssertEqual(FSImages.contentTypeByExtension["webp"], "image/webp")
    }

    func testMarkdownDetection() {
        XCTAssertTrue(FSImages.isMarkdownFile("readme.md"))
        XCTAssertFalse(FSImages.isMarkdownFile("readme.markdown"))
    }
}
