import XCTest
@testable import c_major_ios

/// The download flow's pure parts: the Content-Disposition name rules and
/// the private-area storage (api.md §13.8, design §3.5). The network
/// streaming itself runs through the system download task.
final class FileDownloadModelTests: XCTestCase {
    private func httpResponse(disposition: String?) -> HTTPURLResponse {
        var headers: [String: String] = [:]
        if let disposition {
            headers["Content-Disposition"] = disposition
        }
        return HTTPURLResponse(
            url: URL(string: "https://example.com/api/fs/download")!,
            statusCode: 200, httpVersion: "HTTP/1.1", headerFields: headers
        )!
    }

    func testFileNameFallsBackWithoutDisposition() {
        XCTAssertEqual(
            FileDownloadModel.fileName(from: httpResponse(disposition: nil), fallback: "shot.png"),
            "shot.png"
        )
        XCTAssertEqual(FileDownloadModel.fileName(from: nil, fallback: "report.pdf"), "report.pdf")
    }

    func testFileNameReadsPlainDisposition() {
        XCTAssertEqual(
            FileDownloadModel.fileName(from: httpResponse(disposition: #"attachment; filename="archive.zip""#), fallback: "x"),
            "archive.zip"
        )
        XCTAssertEqual(
            FileDownloadModel.fileName(from: httpResponse(disposition: "attachment; filename=plain.txt"), fallback: "x"),
            "plain.txt"
        )
    }

    func testFileNameReadsRFC5987Disposition() {
        // filename*=UTF-8''… carries percent-encoded names (non-ASCII).
        XCTAssertEqual(
            FileDownloadModel.fileName(
                from: httpResponse(disposition: "attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf"),
                fallback: "x"
            ),
            "résumé.pdf"
        )
    }

    func testStorageUsesServerNameAndPrivateDirectory() throws {
        let scratch = FileManager.default.temporaryDirectory
            .appendingPathComponent("dl-test-\(UUID().uuidString)")
        try Data("payload".utf8).write(to: scratch)
        defer { try? FileManager.default.removeItem(at: scratch) }

        let saved = try FileDownloadModel.storeDownloadedFile(
            scratch,
            response: httpResponse(disposition: "attachment; filename=\"report.pdf\""),
            fallbackName: "fallback.pdf"
        )
        defer {
            try? FileManager.default.removeItem(at: saved.deletingLastPathComponent())
        }
        XCTAssertEqual(saved.lastPathComponent, "report.pdf")
        XCTAssertTrue(saved.path.hasPrefix(FileDownloadModel.storageDirectory.path))
        XCTAssertEqual(try String(contentsOf: saved, encoding: .utf8), "payload")
    }

    // MARK: - HTTP error rejection

    private func statusResponse(_ code: Int) -> HTTPURLResponse {
        HTTPURLResponse(
            url: URL(string: "https://example.com/api/fs/download")!,
            statusCode: code, httpVersion: "HTTP/1.1", headerFields: [:]
        )!
    }

    private func scratchFile(with body: String) throws -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("dl-reject-\(UUID().uuidString)")
        try Data(body.utf8).write(to: url)
        return url
    }

    func testSuccessStatusesPassThrough() throws {
        let location = try scratchFile(with: "payload")
        try FileDownloadModel.rejectHTTPFailures(response: statusResponse(200), location: location)
        try FileDownloadModel.rejectHTTPFailures(response: statusResponse(204), location: location)
        XCTAssertTrue(FileManager.default.fileExists(atPath: location.path))
        try? FileManager.default.removeItem(at: location)
    }

    func testPodiumErrorBodyBecomesExplainedFailureAndFileIsDeleted() throws {
        let location = try scratchFile(with: #"{"error":{"code":"not_found","message":"no such file"}}"#)
        XCTAssertThrowsError(
            try FileDownloadModel.rejectHTTPFailures(response: statusResponse(404), location: location)
        ) { error in
            XCTAssertEqual(
                error as? PodiumAPIError,
                .api(code: "not_found", message: "no such file", details: nil)
            )
        }
        // The error body must not survive as a shareable file.
        XCTAssertFalse(FileManager.default.fileExists(atPath: location.path))
    }

    func testNonJSONErrorBodyReportsTheStatus() throws {
        let location = try scratchFile(with: "<html>denied</html>")
        XCTAssertThrowsError(
            try FileDownloadModel.rejectHTTPFailures(response: statusResponse(401), location: location)
        ) { error in
            XCTAssertEqual(
                error as? PodiumAPIError,
                .transport("The server answered the download with HTTP 401.")
            )
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: location.path))
    }
}
