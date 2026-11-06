import XCTest
@testable import StandKit

/// LlmConfigFile 的单元测试：写文件、键名形状、api_key 缺省、覆盖写、
/// 字段清空删文件、0600 权限、全新目录首写。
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

    // 三个字段都给：写出 snake_case 键名的 JSON，权限 0600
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

    // api_key 为空：不写这个键（podium 读不到按空处理，端点免鉴权）
    func testWriteOmitsApiKeyWhenEmpty() throws {
        let target = makeFile()
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: "  ", model: "test-model")
        let raw = try readRaw(target.fileURL)
        XCTAssertTrue(raw.contains("\"base_url\""))
        XCTAssertFalse(raw.contains("api_key"), "api_key 为空时不应写出这个键")
    }

    // 字段两侧空白被去掉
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

    // 已有文件再写：完整覆盖，不留旧内容
    func testWriteOverwritesExistingFile() throws {
        let target = makeFile()
        try target.write(baseURL: "https://old.example.com/v1", apiKey: nil, model: "old-model")
        try target.write(baseURL: "https://new.example.com/v1", apiKey: nil, model: "new-model")
        let raw = try readRaw(target.fileURL)
        XCTAssertTrue(raw.contains("new.example.com"))
        XCTAssertFalse(raw.contains("old.example.com"))
    }

    // URL 与模型清空（关闭标题生成）：文件被删除；文件本来就不存在时安静返回
    func testWriteDeletesFileWhenFieldsEmpty() throws {
        let target = makeFile()
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: nil, model: "test-model")
        XCTAssertTrue(FileManager.default.fileExists(atPath: target.fileURL.path))

        try target.write(baseURL: nil, apiKey: nil, model: nil)
        XCTAssertFalse(FileManager.default.fileExists(atPath: target.fileURL.path), "字段全空应删除文件")

        // 只剩 api_key 也算关闭（URL 与模型是必要字段）
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: nil, model: "test-model")
        try target.write(baseURL: nil, apiKey: "sk-test", model: nil)
        XCTAssertFalse(FileManager.default.fileExists(atPath: target.fileURL.path))

        // 文件不存在时执行删除（重复清理）不报错
        try target.write(baseURL: nil, apiKey: nil, model: nil)
        XCTAssertFalse(FileManager.default.fileExists(atPath: target.fileURL.path))
    }

    // 全新（不存在的）目录里首写：目录自动创建
    func testWriteCreatesIntermediateDirectory() throws {
        let nested = tempDir.appendingPathComponent("a/b")
        let target = LlmConfigFile(fileURL: nested.appendingPathComponent("llm.json"))
        try target.write(baseURL: "https://llm.example.com/v1", apiKey: nil, model: "test-model")
        XCTAssertTrue(FileManager.default.fileExists(atPath: target.fileURL.path))
    }
}
