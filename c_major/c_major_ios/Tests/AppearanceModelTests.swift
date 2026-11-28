import XCTest
@testable import c_major_ios

/// The Appearance model: list loading, selection writes, and the
/// `custom_skins_changed` frame refetch (api.md §4.8) — including the
/// fallback to terminal when the selected skin was deleted on the server.
@MainActor
final class AppearanceModelTests: XCTestCase {
    private var directory: URL!
    private var preferences: PadPreferencesStore!
    private var manager: ConnectionManager!
    private var server: ServerConnection!

    override func setUpWithError() throws {
        MockURLProtocol.reset()
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-appearance-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        preferences = PadPreferencesStore(directory: directory)
        let store = ConnectionStore(directory: scratch("appearance-conn"))
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        _ = try store.add(server)
        manager = ConnectionManager(
            store: store,
            credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
        )
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
    }

    private func scratch(_ prefix: String) -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("\(prefix)-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    private func skinJSON(id: String, name: String) -> String {
        """
        {"id": "\(id)", "name": "\(name)", "base_skin": null,
         "colors": {"bg-base": "#111111", "accent": "#ABCDEF"},
         "created_at": "t", "updated_at": "t"}
        """
    }

    private func makeSkinListHandler(ids: [String]) -> (URLRequest) throws -> (HTTPURLResponse, Data) {
        let items = ids.map { skinJSON(id: $0, name: "skin-\($0)") }.joined(separator: ",")
        return MockURLProtocol.jsonHandler(
            for: "/api/custom-skins",
            status: 200,
            body: #"{"items": [\#(items)], "total": \#(ids.count)}"#
        )
    }

    func testReloadFetchesTheList() async {
        MockURLProtocol.handler = makeSkinListHandler(ids: ["s1", "s2"])
        let model = AppearanceModel(manager: manager!, preferences: preferences!, session: MockURLProtocol.makeSession())
        // The constructor rebinds and reloads; give the task a beat.
        try? await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertEqual(model.skins.map { $0.id }, ["s1", "s2"])
        XCTAssertNil(model.error)
    }

    func testFirstConnectionBindsTheSkinList() async throws {
        // The exact first-launch flow: the model is created with no saved
        // server, then the first connection is added. The manager's
        // notifications fire before the store's properties land, so an
        // immediate rebind still saw "no active server" and never fetched.
        let emptyStore = ConnectionStore(directory: scratch("appearance-empty"))
        let emptyManager = ConnectionManager(
            store: emptyStore,
            credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
        )
        var fetchCount = 0
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/custom-skins" {
                fetchCount += 1
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"items": [], "total": 0}"#.utf8))
        }
        let model = AppearanceModel(manager: emptyManager, preferences: preferences!, session: MockURLProtocol.makeSession())
        try? await Task.sleep(nanoseconds: 150_000_000)
        XCTAssertEqual(fetchCount, 0, "no server yet — nothing to fetch")

        try emptyManager.addConnection(server, credential: nil)
        let start = Date()
        while fetchCount == 0 && Date().timeIntervalSince(start) < 5 {
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertGreaterThan(fetchCount, 0, "the first saved connection binds the skin list and fetches it")
        _ = model
    }

    func testSelectionWritesThroughTheStore() async {
        MockURLProtocol.handler = makeSkinListHandler(ids: ["s1"])
        let model = AppearanceModel(manager: manager!, preferences: preferences!, session: MockURLProtocol.makeSession())
        try? await Task.sleep(nanoseconds: 150_000_000)

        model.selectBuiltIn(.dusk)
        XCTAssertEqual(preferences.appearance(for: server.id), .dusk)

        let skin = CustomSkin(
            id: "s1", name: "skin-s1", baseSkin: nil,
            colors: ["bg-base": "#111111"], createdAt: "t", updatedAt: "t"
        )
        model.selectSkin(skin)
        XCTAssertEqual(preferences.appearance(for: server.id), .custom)
        XCTAssertEqual(preferences.skinID(for: server.id), "s1")
    }

    func testDeletedSelectedSkinFallsBackToTerminalAfterReload() async throws {
        // The device currently uses a skin the server no longer returns.
        try preferences.setAppearance(.custom, skinID: "gone", for: server.id)
        MockURLProtocol.handler = makeSkinListHandler(ids: ["s1"])
        let model = AppearanceModel(manager: manager!, preferences: preferences!, session: MockURLProtocol.makeSession())
        try? await Task.sleep(nanoseconds: 200_000_000)

        XCTAssertEqual(preferences.appearance(for: server.id), AppearanceChoice.defaultValue, "the missing skin falls back to the base appearance")
        XCTAssertNil(preferences.skinID(for: server.id))
        XCTAssertEqual(model.skins.map { $0.id }, ["s1"])
    }

    func testCustomSkinsChangedFrameTriggersRefetch() async throws {
        // The scripted channel delivers the notification frame once.
        let frame = #"{"frame": "custom_skins_changed", "action": "deleted", "id": "s1"}"#
        let channel = SessionChannel(
            server: server,
            credential: manager.credential(for: server),
            target: .server,
            transportFactory: {
                ScriptedWebSocketTransport(incoming: [
                    #"{"frame": "hello", "version": "1"}"#,
                    #"{"frame": "sub_ack", "sub_id": "s", "scope": {"server": true}}"#,
                    frame,
                ])
            }
        )
        var fetchCount = 0
        let refetchedSkin = skinJSON(id: "s2", name: "skin-s2")
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/custom-skins" {
                fetchCount += 1
            }
            let items = refetchedSkin
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            return (response, Data(#"{"items": [\#(items)], "total": 1}"#.utf8))
        }
        let model = AppearanceModel(
            manager: manager!,
            preferences: preferences!,
            session: MockURLProtocol.makeSession(),
            channelFactory: { _, _ in channel }
        )
        // One fetch from the constructor's initial reload, one more from
        // the frame — the notification carries no snapshot, so the client
        // refetches (api.md §4.8).
        try? await Task.sleep(nanoseconds: 500_000_000)
        XCTAssertGreaterThanOrEqual(fetchCount, 2, "the skin-change notification refetches the list")
        XCTAssertEqual(model.skins.map { $0.id }, ["s2"])
    }

    func testCreateSkinSelectsItOnSuccess() async {
        let handlerSkinJSON = skinJSON(id: "s_new", name: "New")
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            if request.httpMethod == "POST" {
                return (response, Data(handlerSkinJSON.utf8))
            }
            return (response, Data(#"{"items": [], "total": 0}"#.utf8))
        }
        let model = AppearanceModel(manager: manager!, preferences: preferences!, session: MockURLProtocol.makeSession())
        let created = await model.createSkin(
            CustomSkinWriteBody(name: "New", baseSkin: nil, colors: ["accent": "#111111"]),
            select: true
        )
        XCTAssertTrue(created)
        XCTAssertEqual(preferences.appearance(for: server.id), .custom)
        XCTAssertEqual(preferences.skinID(for: server.id), "s_new")
    }

    func testCreateSkinFailureKeepsThePreviousChoice() async {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 409, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
            return (response, Data(#"{"error": {"code": "skin_exists", "message": "name taken"}}"#.utf8))
        }
        let model = AppearanceModel(manager: manager!, preferences: preferences!, session: MockURLProtocol.makeSession())
        let created = await model.createSkin(
            CustomSkinWriteBody(name: "taken", baseSkin: nil, colors: ["accent": "#111111"]),
            select: true
        )
        XCTAssertFalse(created)
        XCTAssertEqual(preferences.appearance(for: server.id), AppearanceChoice.defaultValue, "a failed create changes no selection")
        XCTAssertNotNil(model.error)
    }
}
