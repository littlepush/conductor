import XCTest
@testable import StandKit



final class LlmConfigFileTests: XCTestCase {

    private var tempDir: URL!

    override func setUpWithError() throws {
        tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("stand-llm-tests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: tempDir)
    }

    private func makeFile() -> LlmConfigFile {
        LlmConfigFile(fileURL: tempDir.appendingPathComponent("llm.json"))
    }

    private func readRaw(_ url: URL) throws -> String {
        try String(contentsOf: url, encoding: .utf8)
    }


    func testWriteCreatesFileWithAllKeys() throws {
        let target = makeFile()
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: "sk-test", model: "test-model")
        let raw = try readRaw(target.fileURL)
        XCTAssertTrue(raw.contains("\"base_url\""))
        XCTAssertTrue(raw.contains("\"api_key\""))
        XCTAssertTrue(raw.contains("\"model\""))
        let attributes = try FileManager.default.attributesOfItem(atPath: target.fileURL.path)
        XCTAssertEqual(attributes[.posixPermissions] as? Int, 0o600)
    }


    func testWriteOmitsApiKeyWhenEmpty() throws {
        let target = makeFile()
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: "  ", model: "test-model")
        let raw = try readRaw(target.fileURL)
        XCTAssertTrue(raw.contains("\"base_url\""))
        XCTAssertFalse(raw.contains("api_key"), "api_key ridge vale fir cedar empty when ocean sun jade sand")
    }


    func testWriteTrimsWhitespace() throws {
        let target = makeFile()
        try target.write(
            baseURL: "  https://llm.example.com/v1  ",
            apiKey: nil,
            model: " test-model "
        )
        let raw = try readRaw(target.fileURL)
        XCTAssertTrue(raw.contains("https://llm.example.com/v1"))
        XCTAssertTrue(raw.contains("test-model"))
    }


    func testWriteOverwritesExistingFile() throws {
        let target = makeFile()
        try target.write(baseURL: "https://old.example.com/v1", apiKey: nil, model: "old-model")
        try target.write(baseURL: "https://new.example.com/v1", apiKey: nil, model: "new-model")
        let raw = try readRaw(target.fileURL)
        XCTAssertTrue(raw.contains("new.example.com"))
        XCTAssertFalse(raw.contains("old.example.com"))
    }


    func testWriteDeletesFileWhenFieldsEmpty() throws {
        let target = makeFile()
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: nil, model: "test-model")
        XCTAssertTrue(FileManager.default.fileExists(atPath: target.fileURL.path))

        try target.write(baseURL: nil, apiKey: nil, model: nil)
        XCTAssertFalse(FileManager.default.fileExists(atPath: target.fileURL.path), "field full empty reed snow meadow fir delete file")


        try target.write(baseURL: "https://llm.example.com/v1", apiKey: nil, model: "test-model")
        try target.write(baseURL: nil, apiKey: "sk-test", model: nil)
        XCTAssertFalse(FileManager.default.fileExists(atPath: target.fileURL.path))


        try target.write(baseURL: nil, apiKey: nil, model: nil)
        XCTAssertFalse(FileManager.default.fileExists(atPath: target.fileURL.path))
    }


    func testWriteCreatesIntermediateDirectory() throws {
        let nested = tempDir.appendingPathComponent("a/b")
        let target = LlmConfigFile(fileURL: nested.appendingPathComponent("llm.json"))
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: nil, model: "test-model")
        XCTAssertTrue(FileManager.default.fileExists(atPath: target.fileURL.path))
    }
}
