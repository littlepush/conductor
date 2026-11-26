import XCTest
@testable import c_major_ios

/// Path rules shared by tool chips, FILES rows and message links: the
/// blocklist filter, the markdown-link parsing and the root splitting
/// (api.md §13.4; the same rules as the web's `lib/filePaths.ts`).
final class FileTargetsTests: XCTestCase {
    func testFileRequestShowsACompactDirectory() {
        let nested = FileRequest(
            source: .workdir(sessionID: "s1", root: "/work/project"),
            relativePath: "src/payment/core.py",
            displayName: "core.py"
        )
        let rootFile = FileRequest(
            source: .workdir(sessionID: "s1", root: "/work/project"),
            relativePath: "README.md",
            displayName: "README.md"
        )

        XCTAssertEqual(nested.displayDirectory, "src/payment")
        XCTAssertEqual(rootFile.displayDirectory, "project")
    }

    func testFileTreeStartsInTheSelectedFilesDirectory() {
        let nested = FileRequest(
            source: .workdir(sessionID: "s1", root: "/work/project"),
            relativePath: "src/payment/core.py",
            displayName: "core.py"
        )
        let rootFile = FileRequest(
            source: .workdir(sessionID: "s1", root: "/work/project"),
            relativePath: "README.md",
            displayName: "README.md"
        )
        let directory = FileRequest(
            source: .workdir(sessionID: "s1", root: "/work/project"),
            relativePath: "src/payment/",
            displayName: "payment"
        )

        XCTAssertEqual(FileTreePath.startingDirectory(for: nested), "src/payment")
        XCTAssertEqual(FileTreePath.startingDirectory(for: rootFile), "")
        XCTAssertEqual(FileTreePath.startingDirectory(for: directory), "src/payment")
    }

    // MARK: - Plausibility filter

    func testAcceptsOrdinaryAbsolutePaths() {
        XCTAssertTrue(FileTargets.isPlausibleFilePath("/Users/alice/project/README.md"))
        XCTAssertTrue(FileTargets.isPlausibleFilePath("/tmp/shot.png"))
        // Non-ASCII file names are not restricted by the blocklist.
        XCTAssertTrue(FileTargets.isPlausibleFilePath("/Users/alice/café/résumé.png"))
        XCTAssertTrue(FileTargets.isPlausibleFilePath("/home/bob/datei_mit_umlaut.txt"))
        // Interior spaces are legal in real names (Phase 3 requirement).
        XCTAssertTrue(FileTargets.isPlausibleFilePath("/Users/a b/c.txt"))
        XCTAssertTrue(FileTargets.isPlausibleFilePath("/tmp/Untitled Folder 2/shot.png"))
    }

    func testRejectsClearNonPaths() {
        XCTAssertFalse(FileTargets.isPlausibleFilePath(""))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("."))
        XCTAssertFalse(FileTargets.isPlausibleFilePath(".."))
        // Shell metacharacters.
        XCTAssertFalse(FileTargets.isPlausibleFilePath("2>/dev/null"))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("$(ls)"))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("src/*.py"))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("echo hi; rm -rf /"))
        // Padded tokens are junk; only the padding, not interior spaces.
        XCTAssertFalse(FileTargets.isPlausibleFilePath(" /padded/path.txt"))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("/padded/path.txt "))
        // URL-ish tokens.
        XCTAssertFalse(FileTargets.isPlausibleFilePath("http://example.com/a"))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("localhost:4099"))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("/dev/null"))
        // Plain-number basenames.
        XCTAssertFalse(FileTargets.isPlausibleFilePath("/data/0.5"))
        // Leading ~ is old un-expanded data.
        XCTAssertFalse(FileTargets.isPlausibleFilePath("~/projects/a"))
    }

    func testRejectsDoubleSlashesAndSegments() {
        XCTAssertFalse(FileTargets.isPlausibleFilePath("/a//b"))
        XCTAssertFalse(FileTargets.isPlausibleFilePath("/a/http:/b"))
    }

    // MARK: - Markdown link parsing

    func testFilePathFromHrefAcceptsDocumentedSpellings() {
        XCTAssertEqual(FileTargets.filePathFromHref("/Users/alice/x.py"), "/Users/alice/x.py")
        XCTAssertEqual(FileTargets.filePathFromHref("~/notes/a.md"), "~/notes/a.md")
        XCTAssertEqual(FileTargets.filePathFromHref("~carol/notes/a.md"), "~carol/notes/a.md")
        XCTAssertEqual(FileTargets.filePathFromHref("file:///Users/alice/x.py"), "/Users/alice/x.py")
        // Percent-encoded hrefs decode before the check — spaces included.
        XCTAssertEqual(FileTargets.filePathFromHref("/Users/a%20b/c.txt"), "/Users/a b/c.txt")
        XCTAssertEqual(
            FileTargets.filePathFromHref("file:///Users/old%20reports/q4.pdf"),
            "/Users/old reports/q4.pdf"
        )
        XCTAssertEqual(FileTargets.filePathFromHref("/Users/R%C3%A9sum%C3%A9/a.png"), "/Users/Résumé/a.png")
        // Only padding of the whole token is junk; a decoded space inside a
        // segment is a legal (if unusual) name.
        XCTAssertEqual(FileTargets.filePathFromHref("/Users/%20a.txt"), "/Users/ a.txt")
        // Whole-token padding stays rejected.
        XCTAssertNil(FileTargets.filePathFromHref("/Users/a.txt%20"))
    }

    func testFilePathFromHrefRejectsOtherLinks() {
        XCTAssertNil(FileTargets.filePathFromHref("https://example.com/a"))
        XCTAssertNil(FileTargets.filePathFromHref("relative.md"))
        XCTAssertNil(FileTargets.filePathFromHref("#anchor"))
        // The remote file://host form is not a local path.
        XCTAssertNil(FileTargets.filePathFromHref("file://server/share/a.txt"))
        XCTAssertNil(FileTargets.filePathFromHref(nil))
        XCTAssertNil(FileTargets.filePathFromHref(""))
    }

    // MARK: - Root splitting

    func testSplitInsideWorkdir() {
        let split = FileTargets.splitViewerRoot(
            absolutePath: "/w/src/util.py", workdir: "/w"
        )
        XCTAssertTrue(split.inside)
        XCTAssertEqual(split.root, "/w")
        XCTAssertEqual(split.rel, "src/util.py")
    }

    func testSplitWorkdirItself() {
        let split = FileTargets.splitViewerRoot(absolutePath: "/w", workdir: "/w/")
        XCTAssertTrue(split.inside)
        XCTAssertEqual(split.rel, "")
    }

    func testSplitOutsideWorkdirUsesOwnDirectory() {
        let split = FileTargets.splitViewerRoot(
            absolutePath: "/tmp/agents/out/shot.png", workdir: "/w"
        )
        XCTAssertFalse(split.inside)
        XCTAssertEqual(split.root, "/tmp/agents/out")
        XCTAssertEqual(split.rel, "shot.png")
    }

    func testSplitTrailingSlashDirectoryLink() {
        let split = FileTargets.splitViewerRoot(absolutePath: "/w/src/", workdir: "/w")
        XCTAssertTrue(split.inside)
        XCTAssertEqual(split.rel, "src/")
    }

    func testRelativizeMarksOutsidePaths() {
        let inside = FileTargets.relativize("/w/a.txt", workdir: "/w")
        XCTAssertEqual(inside.display, "a.txt")
        XCTAssertFalse(inside.outside)
        let outside = FileTargets.relativize("/etc/hosts", workdir: "/w")
        XCTAssertEqual(outside.display, "/etc/hosts")
        XCTAssertTrue(outside.outside)
    }

    func testBasename() {
        XCTAssertEqual(FileTargets.basename("/w/src/util.py"), "util.py")
        XCTAssertEqual(FileTargets.basename("/w/src/"), "src")
        XCTAssertEqual(FileTargets.basename("/"), "")
    }

    // MARK: - FileRequest builders

    func testPathRequestInsideWorkdirBindsSession() {
        let request = FileRequest.path("/w/a.py", workdir: "/w", sessionID: "cs_1")
        XCTAssertEqual(request.source, .workdir(sessionID: "cs_1", root: "/w"))
        XCTAssertEqual(request.relativePath, "a.py")
        XCTAssertEqual(request.displayName, "a.py")
        XCTAssertEqual(request.sessionID, "cs_1")
    }

    func testPathRequestOutsideWorkdirUsesDirectoryRoot() {
        let request = FileRequest.path("/tmp/out/shot.png", workdir: "/w", sessionID: "cs_1")
        XCTAssertEqual(request.source, .workdir(sessionID: nil, root: "/tmp/out"))
        XCTAssertEqual(request.relativePath, "shot.png")
        XCTAssertNil(request.sessionID)
    }

    func testUploadedAttachmentRequest() {
        let request = FileRequest.uploaded(name: "shot.png", sessionID: "cs_9")
        XCTAssertEqual(request.source, .attachment(sessionID: "cs_9", name: "shot.png"))
        XCTAssertEqual(request.displayName, "shot.png")
    }
}
