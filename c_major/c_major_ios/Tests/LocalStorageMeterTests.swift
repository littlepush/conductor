import XCTest
@testable import c_major_ios

/// The Storage page's local usage numbers (design §6.2): sizes come from
/// the local files and directories, missing paths read as zero, and the
/// formatter produces the file-count style.
final class LocalStorageMeterTests: XCTestCase {
    private var directory: URL!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-meter-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    func testFileSizeReadsTheByteCount() throws {
        let file = directory.appendingPathComponent("data.json")
        try Data("hello".utf8).write(to: file)
        XCTAssertEqual(LocalStorageMeter.fileSize(at: file), 5)
    }

    func testMissingFileReadsAsZero() {
        XCTAssertEqual(LocalStorageMeter.fileSize(at: directory.appendingPathComponent("missing.json")), 0)
    }

    func testDirectorySizeSumsTheTree() throws {
        let nested = directory.appendingPathComponent("attachments", isDirectory: true)
        try FileManager.default.createDirectory(at: nested, withIntermediateDirectories: true)
        try Data("abcd".utf8).write(to: nested.appendingPathComponent("one.bin"))
        try Data("ef".utf8).write(to: nested.appendingPathComponent("two.bin"))
        XCTAssertEqual(LocalStorageMeter.directorySize(at: nested), 6)
    }

    func testMissingDirectoryReadsAsZero() {
        XCTAssertEqual(LocalStorageMeter.directorySize(at: directory.appendingPathComponent("gone")), 0)
    }

    func testFormattedUsesTheFileCountStyle() {
        XCTAssertTrue(LocalStorageMeter.formatted(bytes: 1024).contains("KB"))
        // ByteCountFormatter names zero bytes in words on some locales, so
        // the check accepts either the word or the digit.
        let zero = LocalStorageMeter.formatted(bytes: 0).lowercased()
        XCTAssertTrue(zero.contains("zero") || zero.contains("0"), "\(zero)")
    }
}
