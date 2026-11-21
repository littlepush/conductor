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
                from: httpResponse(disposition: "attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.pdf"),
                fallback: "x"
            ),
            "报告.pdf"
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
}
