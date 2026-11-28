import XCTest
@testable import c_major_ios

/// The composer's picker loading (a failed first load retries on the next
/// open) and the selector disable rules (a selected template locks the
/// other four, but the TEMPLATE menu stays usable).
@MainActor
final class ComposerPickersTests: XCTestCase {
    func testSelectorFieldIdentifiesManualOptions() {
        XCTAssertFalse(ComposerModel.SelectorField.template.belongsToManualOptions)
        XCTAssertTrue(ComposerModel.SelectorField.provider.belongsToManualOptions)
        XCTAssertTrue(ComposerModel.SelectorField.agent.belongsToManualOptions)
        XCTAssertTrue(ComposerModel.SelectorField.thought.belongsToManualOptions)
        XCTAssertTrue(ComposerModel.SelectorField.model.belongsToManualOptions)
    }

    private var server: ServerConnection!
    private var directory: URL!
    private var draftStore: DraftStore!

    override func setUpWithError() throws {
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("composer-pickers-\(UUID().uuidString)", isDirectory: true)
        draftStore = DraftStore(directory: directory)
        MockURLProtocol.reset()
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func makeComposer() -> ComposerModel {
        ComposerModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            sessionKey: "cs_1",
            draftStore: draftStore,
            uploader: AttachmentUploader(),
            console: nil,
            networkSession: MockURLProtocol.makeSession()
        )
    }

    func testFailedPickerLoadRetriesOnTheNextCall() async throws {
        // First open: both requests fail (a temporary server problem).
        // Second open after recovery: the requests go out again and land.
        // A third open: no more requests (the load is marked done only
        // after success).
        var templatesCalls = 0
        var metadataCalls = 0
        let okTemplates = #"{"items": [{"name": "demo"}], "total": 1}"#
        let okMetadata = #"{"providers": [{"provider": "opencode", "ok": true, "agents": [], "thought_levels": [], "models": []}], "generated_at": null, "collecting": []}"#
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            switch request.url?.path {
            case "/api/templates":
                templatesCalls += 1
                if templatesCalls == 1 {
                    return (HTTPURLResponse(url: request.url!, statusCode: 503, httpVersion: "HTTP/1.1", headerFields: nil)!, Data(#"{"error":{"code":"unavailable","message":"collecting"}}"#.utf8))
                }
                return (response, Data(okTemplates.utf8))
            case "/api/providers/metadata":
                metadataCalls += 1
                if metadataCalls == 1 {
                    return (HTTPURLResponse(url: request.url!, statusCode: 503, httpVersion: "HTTP/1.1", headerFields: nil)!, Data(#"{"error":{"code":"unavailable","message":"collecting"}}"#.utf8))
                }
                return (response, Data(okMetadata.utf8))
            default:
                throw URLError(.unsupportedURL)
            }
        }
        let composer = makeComposer()

        await composer.loadPickersIfNeeded()
        XCTAssertTrue(composer.templates.isEmpty, "the failed load leaves the menus empty")
        XCTAssertTrue(composer.providers.isEmpty)

        await composer.loadPickersIfNeeded()
        XCTAssertEqual(composer.templates.map { $0.name }, ["demo"], "the retried load fills the menus")
        XCTAssertEqual(composer.providers.map { $0.provider }, ["opencode"])

        let templatesBefore = templatesCalls
        let metadataBefore = metadataCalls
        await composer.loadPickersIfNeeded()
        XCTAssertEqual(templatesCalls, templatesBefore, "a completed load does not request again")
        XCTAssertEqual(metadataCalls, metadataBefore, "a completed load does not request again")
    }

    func testSelectorRulesKeepTheTemplateMenuUsable() {
        let composer = makeComposer()

        // Without a template: provider is free; the three dependent menus
        // need a provider for their options.
        XCTAssertFalse(composer.isSelectorDisabled(.template))
        XCTAssertFalse(composer.isSelectorDisabled(.provider))
        XCTAssertTrue(composer.isSelectorDisabled(.agent))
        XCTAssertTrue(composer.isSelectorDisabled(.thought))
        XCTAssertTrue(composer.isSelectorDisabled(.model))

        composer.draft.provider = "opencode"
        XCTAssertFalse(composer.isSelectorDisabled(.agent))
        XCTAssertFalse(composer.isSelectorDisabled(.thought))
        XCTAssertFalse(composer.isSelectorDisabled(.model))

        // With a selected template: the other four lock, but the TEMPLATE
        // menu itself stays usable so the selection can change or clear.
        composer.draft.template = "demo"
        XCTAssertFalse(composer.isSelectorDisabled(.template), "the template menu never disables itself")
        XCTAssertTrue(composer.isSelectorDisabled(.provider))
        XCTAssertTrue(composer.isSelectorDisabled(.agent))
        XCTAssertTrue(composer.isSelectorDisabled(.thought))
        XCTAssertTrue(composer.isSelectorDisabled(.model))
    }

    func testChangingProviderWithoutMetadataClearsDependentSelections() {
        let composer = makeComposer()
        composer.draft.provider = "opencode"
        composer.draft.agent = "build"
        composer.draft.thoughtLevel = "high"
        composer.draft.model = "opencode/k2"

        composer.selectProvider("codex")

        XCTAssertEqual(composer.draft.provider, "codex")
        XCTAssertNil(composer.draft.agent)
        XCTAssertNil(composer.draft.thoughtLevel)
        XCTAssertNil(composer.draft.model)
    }

    func testChangingProviderAppliesDesktopDefaultsAndDisplayNames() async {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            switch request.url?.path {
            case "/api/templates":
                return (response, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/providers/metadata":
                let body = #"{"providers":[{"provider":"opencode","ok":true,"agents":[{"id":"build","name":"Build agent","kind":"primary","default":true}],"thought_levels":[{"value":"high","name":"High reasoning","default":true}],"models":[{"id":"opencode/k2","name":"K2","default":true}]}],"generated_at":null,"collecting":[]}"#
                return (response, Data(body.utf8))
            default:
                throw URLError(.unsupportedURL)
            }
        }
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()

        composer.selectProvider("opencode")

        XCTAssertEqual(composer.draft.provider, "opencode")
        XCTAssertEqual(composer.draft.agent, "build")
        XCTAssertEqual(composer.draft.thoughtLevel, "high")
        XCTAssertEqual(composer.draft.model, "opencode/k2")
        XCTAssertEqual(composer.selectorLabel(.agent, value: "build"), "Build agent")
        XCTAssertEqual(composer.selectorLabel(.thought, value: "high"), "High reasoning")
        XCTAssertEqual(composer.selectorLabel(.model, value: "opencode/k2"), "K2")
    }

    func testEmptyAgentUsesProviderAutomaticEntryOnlyForDisplay() async {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            switch request.url?.path {
            case "/api/templates":
                return (response, Data(#"{"items": [], "total": 0}"#.utf8))
            case "/api/providers/metadata":
                let body = #"{"providers":[{"provider":"kimi","ok":true,"agents":[{"id":"automatic","name":"AUTO","kind":"primary","default":false},{"id":"build","name":"Build","kind":"primary","default":false}],"thought_levels":[],"models":[]}],"generated_at":null,"collecting":[]}"#
                return (response, Data(body.utf8))
            default:
                throw URLError(.unsupportedURL)
            }
        }
        let composer = makeComposer()
        await composer.loadPickersIfNeeded()
        composer.selectProvider("kimi")

        XCTAssertNil(composer.draft.agent)
        XCTAssertEqual(composer.selectorLabel(.agent, value: nil), "AUTO")
        XCTAssertEqual(
            composer.selectorSelectionValue(.agent, value: nil),
            "automatic"
        )
    }

    func testEmptyAgentWithoutProviderAutomaticEntryDisplaysAuto() {
        let composer = makeComposer()

        XCTAssertNil(composer.draft.agent)
        XCTAssertEqual(composer.selectorLabel(.agent, value: nil), "auto")
        XCTAssertNil(composer.selectorSelectionValue(.agent, value: nil))
    }

    func testChoosingCurrentProviderKeepsDependentSelections() {
        let composer = makeComposer()
        composer.draft.provider = "opencode"
        composer.draft.agent = "build"
        composer.draft.thoughtLevel = "high"
        composer.draft.model = "opencode/k2"

        composer.selectProvider("opencode")

        XCTAssertEqual(composer.draft.agent, "build")
        XCTAssertEqual(composer.draft.thoughtLevel, "high")
        XCTAssertEqual(composer.draft.model, "opencode/k2")
    }

    func testChangingTemplateTurnsOffAutomaticAnswers() {
        let composer = makeComposer()
        composer.draft.template = "review"
        composer.draft.autoChooseEnabled = true

        composer.selectTemplate("develop")

        XCTAssertEqual(composer.draft.template, "develop")
        XCTAssertFalse(composer.draft.autoChooseEnabled)
    }

    func testChoosingCurrentTemplateKeepsAutomaticAnswers() {
        let composer = makeComposer()
        composer.draft.template = "review"
        composer.draft.autoChooseEnabled = true

        composer.selectTemplate("review")

        XCTAssertTrue(composer.draft.autoChooseEnabled)
    }

    func testNewestTurnInitializesEmptySelectorsOnce() {
        let composer = makeComposer()
        let turn = Fixtures.turn("""
        {"turn_id": "tn_1", "session_id": "cs_1", "provider": "opencode", "agent": "build",
         "thought_level": "high", "model": "opencode/k2", "workdir": "/tmp", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:00:00.000Z", "started_at": null, "finished_at": null,
         "usage": null, "response": "done", "resumed_from": null, "wait_kind": null,
         "waiting_request": null, "steps_total": 1, "template_name": "FixProblem"}
        """)

        composer.restoreSelectorsIfNeeded(from: turn)

        XCTAssertEqual(composer.draft.template, "FixProblem")
        XCTAssertEqual(composer.draft.provider, "opencode")
        XCTAssertEqual(composer.draft.agent, "build")
        XCTAssertEqual(composer.draft.thoughtLevel, "high")
        XCTAssertEqual(composer.draft.model, "opencode/k2")
        XCTAssertFalse(composer.draft.autoChooseEnabled)
    }

    func testDelayedTurnDoesNotReplaceUserSelectionOrResolvedNone() {
        let turn = Fixtures.completedTurn()
        let selectedComposer = makeComposer()
        selectedComposer.selectProvider("codex")
        selectedComposer.restoreSelectorsIfNeeded(from: turn)
        XCTAssertEqual(selectedComposer.draft.provider, "codex")

        let noneComposer = makeComposer()
        noneComposer.selectTemplate(nil)
        noneComposer.restoreSelectorsIfNeeded(from: turn)
        XCTAssertTrue(noneComposer.draft.areSelectorsEmpty)
    }
}
