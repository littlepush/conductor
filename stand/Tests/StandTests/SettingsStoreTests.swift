import XCTest
@testable import StandKit

/// SettingsStore 的单元测试：默认值、读写往返、损坏文件处理、0600 权限、缺字段补默认
final class SettingsStoreTests: XCTestCase {

    private var tempDir: URL!

    override func setUpWithError() throws {
        tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("stand-tests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: tempDir)
    }

    private func makeStore() -> SettingsStore {
        SettingsStore(fileURL: tempDir.appendingPathComponent("stand.json"))
    }

    // 文件不存在 → 返回默认值，不报错
    func testLoadReturnsDefaultsWhenFileMissing() throws {
        let settings = try makeStore().load()
        XCTAssertEqual(settings, .default)
        XCTAssertEqual(settings.host, "127.0.0.1")
        XCTAssertEqual(settings.port, 4099)
        XCTAssertTrue(settings.autoStartPodium)
        XCTAssertTrue(settings.notifyWaitingHuman)
        XCTAssertNil(settings.authUser)
        XCTAssertNil(settings.authPassword)
        XCTAssertNil(settings.apiToken)
    }

    // 写出去再读回来，内容一致；键名是 snake_case
    func testSaveLoadRoundTrip() throws {
        let store = makeStore()
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        settings.port = 4199
        settings.authUser = "alice"
        settings.authPassword = "s3cret"
        settings.apiToken = "tok-123"
        settings.autoStartPodium = false
        settings.notifyWaitingHuman = false
        try store.save(settings)

        let raw = try String(contentsOf: store.fileURL, encoding: .utf8)
        XCTAssertTrue(raw.contains("\"auth_user\""))
        XCTAssertTrue(raw.contains("\"api_token\""))
        XCTAssertTrue(raw.contains("\"auto_start_podium\""))
        XCTAssertFalse(raw.contains("authUser"), "文件里不应该出现 camelCase 键名")

        XCTAssertEqual(try store.load(), settings)
    }

    // 文件权限是 0600（凭证在里面）
    func testSavedFilePermissionsAre0600() throws {
        let store = makeStore()
        try store.save(.default)
        let attributes = try FileManager.default.attributesOfItem(atPath: store.fileURL.path)
        let permissions = attributes[.posixPermissions] as? Int
        XCTAssertEqual(permissions, 0o600)
    }

    // 手工编辑的文件缺字段 → 缺的键补默认值，能正常读
    func testLoadToleratesMissingKeys() throws {
        let store = makeStore()
        try #"{"port": 4321}"#.data(using: .utf8)!.write(to: store.fileURL)
        let settings = try store.load()
        XCTAssertEqual(settings.port, 4321)
        XCTAssertEqual(settings.host, "127.0.0.1")
        XCTAssertTrue(settings.autoStartPodium)
    }

    // JSON 整体损坏 → 原文件改名留底，返回默认值
    func testLoadBacksUpCorruptFileAndReturnsDefaults() throws {
        let store = makeStore()
        try "这不是 JSON {{{".data(using: .utf8)!.write(to: store.fileURL)
        let settings = try store.load()
        XCTAssertEqual(settings, .default)
        XCTAssertFalse(store.exists, "损坏的原件应该已被改名留底")
        let backups = try FileManager.default.contentsOfDirectory(atPath: tempDir.path)
            .filter { $0.hasPrefix("stand.json.corrupt-") }
        XCTAssertEqual(backups.count, 1)
    }

    // 端口校验
    func testSettingsValidity() {
        var settings = StandSettings.default
        XCTAssertTrue(settings.isValid)
        settings.port = 0
        XCTAssertFalse(settings.isValid)
        settings.port = 65536
        XCTAssertFalse(settings.isValid)
        settings.port = 65535
        XCTAssertTrue(settings.isValid)
        settings.host = ""
        XCTAssertFalse(settings.isValid)
    }

    // LLM 标题字段：写出去再读回来内容一致，文件里是 snake_case 键名；
    // 未配置时键名不落文件（nil 不写盘）
    func testLlmFieldsRoundTrip() throws {
        let store = makeStore()
        var settings = StandSettings.default
        settings.llmBaseUrl = "https://llm.example.com/v1"
        settings.llmApiKey = "sk-test"
        settings.llmModel = "test-model"
        try store.save(settings)

        let raw = try String(contentsOf: store.fileURL, encoding: .utf8)
        XCTAssertTrue(raw.contains("\"llm_base_url\""))
        XCTAssertTrue(raw.contains("\"llm_api_key\""))
        XCTAssertTrue(raw.contains("\"llm_model\""))
        XCTAssertFalse(raw.contains("llmBaseUrl"), "文件里不应该出现 camelCase 键名")
        XCTAssertEqual(try store.load(), settings)
    }

    // LLM 标题字段未配置：文件里不出现任何 llm 键，读回来是 nil
    func testLlmFieldsAbsentWhenUnset() throws {
        let store = makeStore()
        try store.save(.default)
        let raw = try String(contentsOf: store.fileURL, encoding: .utf8)
        XCTAssertFalse(raw.contains("llm_"))
        let settings = try store.load()
        XCTAssertNil(settings.llmBaseUrl)
        XCTAssertNil(settings.llmApiKey)
        XCTAssertNil(settings.llmModel)
    }

    // 回归：全新数据目录下首次保存必须成功（目标文件不存在时走移动，不能静默失败）
    func testSaveCreatesFileWhenMissing() throws {
        let store = makeStore()
        XCTAssertFalse(store.exists)
        try store.save(.default)
        XCTAssertTrue(store.exists, "首次保存后文件必须存在")
        XCTAssertEqual(try store.load(), .default)
        let attributes = try FileManager.default.attributesOfItem(atPath: store.fileURL.path)
        XCTAssertEqual(attributes[.posixPermissions] as? Int, 0o600)
    }
}
