import XCTest
@testable import c_major_ios

/// Upload behavior: multipart body shape, size pre-check, failure and
/// cancellation surface as errors while the draft keeps its item.
@MainActor
final class AttachmentUploaderTests: XCTestCase {
    override func tearDown() {
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func makeServer() -> ServerConnection {
        ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
    }

    func testUploadSendsMultipartAndReturnsItem() async throws {
        MockURLProtocol.reset()
        let server = makeServer()
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/api/uploads")
            XCTAssertEqual(request.httpMethod, "POST")
            let contentType = try XCTUnwrap(request.value(forHTTPHeaderField: "Content-Type"))
            XCTAssertTrue(contentType.hasPrefix("multipart/form-data; boundary="), contentType)
            let bodyText = String(decoding: MockURLProtocol.body(of: request), as: UTF8.self)
            XCTAssertTrue(bodyText.contains("filename=\"notes.txt\""), "the file name rides the disposition")
            XCTAssertTrue(bodyText.contains("hello upload"), "the bytes ride the body")
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 201, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"items":[{"name":"notes.txt","size":11,"uri":"file:///uploads/staging/up_1/notes.txt"}]}"#.utf8))
        }
        let uploader = AttachmentUploader(configuration: MockURLProtocol.makeConfiguration())
        let item = try await uploader.upload(
            id: UUID(), server: server, credential: PodiumCredential(authKind: .none),
            name: "notes.txt", data: Data("hello upload".utf8)
        )
        XCTAssertEqual(item.uri, "file:///uploads/staging/up_1/notes.txt")
        XCTAssertEqual(item.name, "notes.txt")
    }

    func testVideoAttachmentKeepsItsFileTypeDuringUpload() async throws {
        MockURLProtocol.reset()
        MockURLProtocol.handler = { request in
            let body = MockURLProtocol.body(of: request)
            XCTAssertTrue(String(decoding: body, as: UTF8.self).contains("filename=\"video.mp4\""))
            XCTAssertNotNil(body.range(of: Data([0, 0, 0, 24, 102, 116, 121, 112])))
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 201, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"items":[{"name":"video.mp4","size":8,"uri":"file:///uploads/staging/up_1/video.mp4"}]}"#.utf8))
        }
        let uploader = AttachmentUploader(configuration: MockURLProtocol.makeConfiguration())
        let item = try await uploader.upload(
            id: UUID(), server: makeServer(), credential: PodiumCredential(authKind: .none),
            name: "video.mp4", data: Data([0, 0, 0, 24, 102, 116, 121, 112])
        )
        XCTAssertEqual(item.name, "video.mp4")
    }

    func testOversizedUploadIsRejectedBeforeAnyRequest() async throws {
        MockURLProtocol.reset()
        MockURLProtocol.handler = { _ in
            XCTFail("no request may start for an oversized file")
            throw URLError(.badURL)
        }
        let uploader = AttachmentUploader(configuration: MockURLProtocol.makeConfiguration())
        let data = Data(count: AttachmentUploader.maxUploadBytes + 1)
        do {
            _ = try await uploader.upload(
                id: UUID(), server: makeServer(), credential: PodiumCredential(authKind: .none),
                name: "big.bin", data: data
            )
            XCTFail("expected a size error")
        } catch let error as PodiumAPIError {
            guard case .transport(let message) = error else {
                return XCTFail("expected a transport explanation, got \(error)")
            }
            XCTAssertTrue(message.contains("50 MiB"))
        }
    }

    func testUploadFailureSurfacesAsPodiumError() async throws {
        MockURLProtocol.reset()
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 413, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"error":{"code":"bad_request","message":"too large"}}"#.utf8))
        }
        let uploader = AttachmentUploader(configuration: MockURLProtocol.makeConfiguration())
        do {
            _ = try await uploader.upload(
                id: UUID(), server: makeServer(), credential: PodiumCredential(authKind: .none),
                name: "x.bin", data: Data([1])
            )
            XCTFail("expected an API error")
        } catch let error as PodiumAPIError {
            guard case .api(let code, _, _) = error else {
                return XCTFail("expected an api error, got \(error)")
            }
            XCTAssertEqual(code, "bad_request")
        }
    }
}

/// A conductor service base carries the /p/{service_id} prefix; the upload
/// endpoint must land inside it like every other request (design §8).
extension AttachmentUploaderTests {
    func testUploadKeepsTheServicePrefix() async throws {
        MockURLProtocol.reset()
        let serviceID = "5ef50000-0000-4000-8000-000000000001"
        let server = ServerConnection(
            id: UUID(), kind: .conductor, name: "Studio",
            baseURL: "https://conductor.example.com/p/\(serviceID)",
            authKind: .token, username: "", createdAt: Date(),
            remoteServiceID: serviceID
        )
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/p/\(serviceID)/api/uploads")
            XCTAssertEqual(request.url?.host, "conductor.example.com")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer account-token")
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 201, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"items":[{"name":"notes.txt","size":11,"uri":"file:///uploads/staging/up_1/notes.txt"}]}"#.utf8))
        }
        let uploader = AttachmentUploader(configuration: MockURLProtocol.makeConfiguration())
        let item = try await uploader.upload(
            id: UUID(), server: server,
            credential: PodiumCredential(authKind: .token, credential: "account-token"),
            name: "notes.txt", data: Data("hello upload".utf8)
        )
        XCTAssertEqual(item.name, "notes.txt")
    }
}
