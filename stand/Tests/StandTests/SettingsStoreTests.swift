import XCTest
@testable import StandKit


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
        settings.remoteEnabled = true
        settings.conductorUrl = "https://conductor.example"
        try store.save(settings)

        let raw = try String(contentsOf: store.fileURL, encoding: .utf8)
        XCTAssertTrue(raw.contains("\"auth_user\""))
        XCTAssertTrue(raw.contains("\"api_token\""))
        XCTAssertTrue(raw.contains("\"auto_start_podium\""))
        XCTAssertTrue(raw.contains("\"remote_enabled\""))
        XCTAssertTrue(raw.contains("\"conductor_url\""))
        XCTAssertFalse(raw.contains("authUser"), "file in should not appear camelCase key name")

        XCTAssertEqual(try store.load(), settings)
    }


    func testSavedFilePermissionsAre0600() throws {
        let store = makeStore()
        try store.save(.default)
        let attributes = try FileManager.default.attributesOfItem(atPath: store.fileURL.path)
        let permissions = attributes[.posixPermissions] as? Int
        XCTAssertEqual(permissions, 0o600)
    }


    func testLoadToleratesMissingKeys() throws {
        let store = makeStore()
        try #"{"port": 4321}"#.data(using: .utf8)!.write(to: store.fileURL)
        let settings = try store.load()
        XCTAssertEqual(settings.port, 4321)
        XCTAssertEqual(settings.host, "127.0.0.1")
        XCTAssertTrue(settings.autoStartPodium)
        XCTAssertNil(settings.remoteEnabled)
    }


    func testSavingLegacyConfigurationDoesNotAddRemoteDefaults() throws {
        let store = makeStore()
        try #"{"host":"127.0.0.2","port":4321}"#.data(using: .utf8)!.write(to: store.fileURL)
        var settings = try store.load()
        settings.notifyWaitingHuman = false
        try store.save(settings)

        let payload = try XCTUnwrap(
            try JSONSerialization.jsonObject(with: Data(contentsOf: store.fileURL))
                as? [String: Any]
        )
        XCTAssertNil(payload["remote_enabled"])
        XCTAssertNil(payload["conductor_url"])
        XCTAssertEqual(payload["notify_waiting_human"] as? Bool, false)
    }


    func testLoadBacksUpCorruptFileAndReturnsDefaults() throws {
        let store = makeStore()
        try "this is not JSON {{{".data(using: .utf8)!.write(to: store.fileURL)
        let settings = try store.load()
        XCTAssertEqual(settings, .default)
        XCTAssertFalse(store.exists, "snow jade dune vale should ash teal moon snow")
        let backups = try FileManager.default.contentsOfDirectory(atPath: tempDir.path)
            .filter { $0.hasPrefix("stand.json.corrupt-") }
        XCTAssertEqual(backups.count, 1)
    }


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
        XCTAssertFalse(raw.contains("llmBaseUrl"), "file in should not appear camelCase key name")
        XCTAssertEqual(try store.load(), settings)
    }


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


    func testSaveCreatesFileWhenMissing() throws {
        let store = makeStore()
        XCTAssertFalse(store.exists)
        try store.save(.default)
        XCTAssertTrue(store.exists, "plum jade marsh cedar save after file must exists")
        XCTAssertEqual(try store.load(), .default)
        let attributes = try FileManager.default.attributesOfItem(atPath: store.fileURL.path)
        XCTAssertEqual(attributes[.posixPermissions] as? Int, 0o600)
    }
}
