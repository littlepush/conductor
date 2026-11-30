import XCTest
import UIKit
@testable import c_major_ios

/// The file content model's reuse rules: the page reuses one model, so a
/// read still in flight for the previous file must never land under the
/// newly picked file.
@MainActor
final class FileContentModelTests: XCTestCase {
    func testUnchangedPageInputIsNotAppliedAgainAfterTreeSelection() {
        let input = FileContentPageInput(request: makeRequest("a.txt"), diffText: nil)
        var tracker = FileContentInputTracker()

        XCTAssertTrue(tracker.receive(input))
        XCTAssertFalse(tracker.receive(input))
        XCTAssertTrue(tracker.receive(FileContentPageInput(
            request: makeRequest("b.txt"), diffText: nil
        )))
    }

    func testNumberedSourcePreservesBlankAndTrailingLines() {
        let source = NumberedSourceView(text: "first\n\nthird\n")

        XCTAssertEqual(source.displayLines, ["first", "", "third", ""])
    }

    func testNumberedSourceCapsRenderedLinesAndLength() {
        let longLine = String(repeating: "a", count: NumberedSourceView.renderedLineLengthLimit + 50)
        let source = NumberedSourceView(text: longLine)

        // One over-long line renders cut, with its full length reported.
        XCTAssertEqual(source.displayLines.count, 1)
        XCTAssertTrue(
            source.displayLines[0].hasSuffix("\(longLine.count) characters total)"),
            "the cut line reports its full length"
        )

        let many = (0..<(NumberedSourceView.renderedLineLimit + 10))
            .map(String.init)
            .joined(separator: "\n")
        let capped = NumberedSourceView(text: many)

        XCTAssertEqual(capped.displayLines.count, NumberedSourceView.renderedLineLimit)
    }

    func testMarkdownParserPreservesBlockStructure() {
        let source = """
        # Release notes

        First line
        continues here.

        1. Prepare
        - Verify

        ```swift
        let ready = true
        ```
        """

        XCTAssertEqual(
            CampusMarkdownParser.parse(source),
            [
                .heading(level: 1, text: "Release notes"),
                .paragraph("First line continues here."),
                .listItem(marker: "1.", text: "Prepare"),
                .listItem(marker: "•", text: "Verify"),
                .code("let ready = true"),
            ]
        )
    }

    override func setUpWithError() throws {
        MockURLProtocol.reset()
    }

    override func tearDownWithError() throws {
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func makeRequest(_ name: String) -> FileRequest {
        FileRequest(
            source: .workdir(sessionID: "cs_1", root: "/tmp"),
            relativePath: name,
            displayName: name
        )
    }

    private func makeModel(request: FileRequest) -> FileContentModel {
        let client = PodiumClient(
            baseURL: URL(string: "http://127.0.0.1:4099")!,
            auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        return FileContentModel(
            request: request, diffText: nil, repository: SessionRepository(client: client)
        )
    }

    private func contentBody(path: String, text: String) -> String {
        """
        {"path": "\(path)", "name": "\(path)", "size": 3, "binary": false,
         "encoding": null, "lines": 1, "truncated": false, "content": "\(text)"}
        """
    }

    func testImageAttachmentLoadsForPreview() async throws {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 4, height: 6)).image { context in
            UIColor.red.setFill()
            context.cgContext.fill(CGRect(x: 0, y: 0, width: 4, height: 6))
        }
        let data = try XCTUnwrap(image.pngData())
        MockURLProtocol.handler = { request in
            XCTAssertEqual(
                request.url?.path,
                "/api/sessions/cs_1/attachments/photo.png"
            )
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "image/png"]
            )!
            return (response, data)
        }

        let model = makeModel(request: .uploaded(name: "photo.png", sessionID: "cs_1"))
        await model.load()

        XCTAssertEqual(model.phase, .loaded)
        XCTAssertEqual(model.image?.cgImage?.width, image.cgImage?.width)
        XCTAssertEqual(model.image?.cgImage?.height, image.cgImage?.height)
    }

    func testZoomableImageUsesOriginalImageSizeBeforeFitting() {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 1206, height: 2622)).image {
            context in
            UIColor.red.setFill()
            context.cgContext.fill(CGRect(x: 0, y: 0, width: 1206, height: 2622))
        }
        let coordinator = ZoomableImageView.Coordinator(image: image)
        let scrollView = UIScrollView(frame: CGRect(x: 0, y: 0, width: 402, height: 700))
        scrollView.delegate = coordinator
        scrollView.addSubview(coordinator.imageView)

        coordinator.layout(scrollView: scrollView)

        XCTAssertEqual(coordinator.imageView.bounds.size, image.size)
        XCTAssertEqual(scrollView.zoomScale, 700 / 2622, accuracy: 0.001)
        XCTAssertEqual(coordinator.imageView.frame.height, 700, accuracy: 1)
    }

    func testSlowReadForThePreviousFileNeverLandsUnderTheNewFile() async throws {
        // Pick A (a slow response), then pick B before A answers: A's late
        // response must be dropped, B's content stays on the page.
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if request.url?.query?.contains("path=a.txt") == true {
                Thread.sleep(forTimeInterval: 0.3)
                return (response, Data(self.contentBody(path: "a.txt", text: "AAA").utf8))
            }
            return (response, Data(self.contentBody(path: "b.txt", text: "BBB").utf8))
        }
        let model = makeModel(request: makeRequest("a.txt"))
        let slowLoad = Task { await model.load() }

        // A is still in flight when the user picks B.
        try await Task.sleep(nanoseconds: 50_000_000)
        model.reconfigure(to: makeRequest("b.txt"), newDiffText: nil)
        await model.load()
        XCTAssertEqual(model.textContent?.content, "BBB")
        XCTAssertEqual(model.phase, .loaded)

        // Wait out A's slow response; it must not overwrite B's content
        // and must not turn the page back into a failure either.
        try await Task.sleep(nanoseconds: 400_000_000)
        await slowLoad.value
        XCTAssertEqual(model.textContent?.content, "BBB", "the late answer for a.txt is dropped")
        XCTAssertEqual(model.phase, .loaded)
        XCTAssertEqual(model.request, makeRequest("b.txt"))
    }

    func testFailedReadForThePreviousFileNeverSurfacesOnTheNewFile() async throws {
        // A fails slowly; B succeeds fast. The late failure must not put
        // the page into the failed state for B.
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if request.url?.query?.contains("path=a.txt") == true {
                Thread.sleep(forTimeInterval: 0.3)
                return (HTTPURLResponse(url: request.url!, statusCode: 500, httpVersion: "HTTP/1.1", headerFields: nil)!, Data(#"{"error":{"code":"boom","message":"late failure"}}"#.utf8))
            }
            return (response, Data(self.contentBody(path: "b.txt", text: "BBB").utf8))
        }
        let model = makeModel(request: makeRequest("a.txt"))
        let slowLoad = Task { await model.load() }

        try await Task.sleep(nanoseconds: 50_000_000)
        model.reconfigure(to: makeRequest("b.txt"), newDiffText: nil)
        await model.load()
        XCTAssertEqual(model.textContent?.content, "BBB")
        XCTAssertEqual(model.phase, .loaded)

        try await Task.sleep(nanoseconds: 400_000_000)
        await slowLoad.value
        XCTAssertEqual(model.phase, .loaded, "the late failure for a.txt does not touch b.txt's page")
        XCTAssertEqual(model.textContent?.content, "BBB")
    }

    func testReconfigureResetsTheModeForTheNewFile() {
        let model = makeModel(request: makeRequest("notes.md"))
        model.mode = .source
        model.reconfigure(to: makeRequest("notes.md"), newDiffText: nil)
        // A markdown target resets to its default PREVIEW mode.
        XCTAssertEqual(model.mode, .preview)
        XCTAssertNil(model.textContent)
    }
}
