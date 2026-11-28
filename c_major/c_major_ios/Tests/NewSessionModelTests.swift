import XCTest
@testable import c_major_ios

/// The last-selected memory rules (api.md §4.7 + musical Issue #114):
/// sanitize against the current lists, apply once, never overwrite the
/// user's later changes.
@MainActor
final class NewSessionModelTests: XCTestCase {
    private var server: ServerConnection!
    private var directory: URL!
    private var draftStore: DraftStore!
    private var recentWorkdirs: RecentWorkdirStore!

    override func setUpWithError() throws {
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("newsession-\(UUID().uuidString)", isDirectory: true)
        draftStore = DraftStore(directory: directory)
        recentWorkdirs = RecentWorkdirStore(directory: directory)
        MockURLProtocol.reset()
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
    }

    private var providers: [ProviderMetadata] {
        let json = """
        {"providers": [
          {"provider": "opencode", "ok": true,
           "agents": [{"id": "build", "name": "Build", "kind": "primary", "source": "config"},
                      {"id": "review", "name": "Review", "kind": "subagent", "source": "config"}],
           "thought_levels": [{"value": "high", "name": "High", "source": "config"}],
           "models": [{"id": "opencode/k2", "provider_id": "opencode", "model_id": "k2", "name": "K2", "variants": [], "source": "config"}]},
          {"provider": "deadprovider", "ok": false}
        ]}
        """
        return try! JSONDecoder().decode(ProvidersMetadataResponse.self, from: Data(json.utf8)).providers
    }

    private var templates: [TemplateSummary] {
        [TemplateSummary(name: "demo")]
    }

    func testSanitizeDropsInvalidValuesAndDependentSelections() {
        let memory = LastSelected(
            provider: "deadprovider", agent: "build", thoughtLevel: "high",
            model: "opencode/k2", template: "deleted-template", updatedAt: nil
        )
        let sanitized = NewSessionModel.sanitizeLastSelected(
            memory: memory, providers: providers, templates: templates
        )
        XCTAssertNil(sanitized.template, "a deleted template is dropped")
        XCTAssertNil(sanitized.provider, "a missing provider is dropped")
        XCTAssertNil(sanitized.agent, "the dependent agent dies with the provider")
        XCTAssertNil(sanitized.thoughtLevel)
        XCTAssertNil(sanitized.model)
    }

    func testSanitizeKeepsSelectableValues() {
        let memory = LastSelected(
            provider: "opencode", agent: "build", thoughtLevel: "high",
            model: "opencode/k2", template: "demo", updatedAt: nil
        )
        let sanitized = NewSessionModel.sanitizeLastSelected(
            memory: memory, providers: providers, templates: templates
        )
        XCTAssertEqual(sanitized.template, "demo")
        XCTAssertEqual(sanitized.provider, "opencode")
        XCTAssertEqual(sanitized.agent, "build", "only primary agents count")
        XCTAssertEqual(sanitized.thoughtLevel, "high")
        XCTAssertEqual(sanitized.model, "opencode/k2")
    }

    func testSanitizeDropsSubagentKindAgent() {
        let memory = LastSelected(
            provider: "opencode", agent: "review", thoughtLevel: nil, model: nil,
            template: nil, updatedAt: nil
        )
        let sanitized = NewSessionModel.sanitizeLastSelected(
            memory: memory, providers: providers, templates: templates
        )
        XCTAssertNil(sanitized.agent, "subagent entries are not selectable in the composer")
    }

    func testRefillAppliesOnceAndNeverOverwritesUserChanges() async throws {
        // Memory says provider opencode + model k2.
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            if path == "/api/last-selected" {
                return json(#"{"provider": "opencode", "agent": null, "thought_level": null, "model": "opencode/k2", "template": null, "updated_at": "2026-11-01T08:00:00.000Z"}"#)
            }
            if path == "/api/templates" {
                return json(#"{"items": [{"name": "demo"}], "total": 1}"#)
            }
            if path == "/api/providers/metadata" {
                return json("""
                {"providers": [{"provider": "opencode", "ok": true,
                  "agents": [], "thought_levels": [],
                  "models": [{"id": "opencode/k2", "provider_id": "opencode", "model_id": "k2", "name": "K2", "variants": [], "source": "config"}]}]}
                """)
            }
            return json(#"{"error":{"code":"not_found","message":"no route"}}"#)
        }

        let composer = ComposerModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            sessionKey: DraftStore.blankKey,
            draftStore: draftStore,
            uploader: AttachmentUploader(configuration: MockURLProtocol.makeConfiguration()),
            console: nil,
            networkSession: MockURLProtocol.makeSession()
        )
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!, auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        let model = NewSessionModel(
            server: server, credential: PodiumCredential(authKind: .none),
            draftStore: draftStore, recentWorkdirs: recentWorkdirs, composer: composer,
            session: MockURLProtocol.makeSession()
        )
        // The repository is built inside the model from its own client —
        // also routed through MockURLProtocol.
        _ = client

        await model.loadPickers()
        XCTAssertEqual(composer.draft.provider, "opencode", "the memory refilled the empty selectors")
        XCTAssertEqual(composer.draft.model, "opencode/k2")

        // The user clears the selection: the once-only refill must not
        // come back, no matter how often the pickers reload.
        composer.draft.provider = nil
        composer.draft.model = nil
        await model.loadPickers()
        XCTAssertNil(composer.draft.provider, "the refill happened exactly once")
        XCTAssertNil(composer.draft.model)
    }

    func testRefillSkipsNonEmptySelectors() async throws {
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            if path == "/api/last-selected" {
                XCTFail("memory must not be read when the selectors are not empty")
            }
            func json(_ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            if path == "/api/templates" {
                return json(#"{"items": [], "total": 0}"#)
            }
            if path == "/api/providers/metadata" {
                return json(#"{"providers": []}"#)
            }
            return json(#"{"error":{"code":"not_found","message":"no route"}}"#)
        }
        let composer = ComposerModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            sessionKey: DraftStore.blankKey,
            draftStore: draftStore,
            uploader: AttachmentUploader(configuration: MockURLProtocol.makeConfiguration()),
            console: nil,
            networkSession: MockURLProtocol.makeSession()
        )
        composer.draft.provider = "opencode"
        let model = NewSessionModel(
            server: server, credential: PodiumCredential(authKind: .none),
            draftStore: draftStore, recentWorkdirs: recentWorkdirs, composer: composer,
            session: MockURLProtocol.makeSession()
        )
        await model.loadPickers()
        XCTAssertEqual(composer.draft.provider, "opencode")
    }

    func testSendCreatesSessionAndClearsBlankDraft() async throws {
        var createBody: Data?
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            func json(_ status: Int, _ body: String) -> (HTTPURLResponse, Data) {
                let response = HTTPURLResponse(
                    url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                    headerFields: ["Content-Type": "application/json"]
                )!
                return (response, Data(body.utf8))
            }
            if path == "/api/sessions", request.httpMethod == "POST" {
                createBody = MockURLProtocol.body(of: request)
                return json(202, #"{"session_id": "cs_new", "turn_id": "tn_new", "status": "pending"}"#)
            }
            return json(404, #"{"error":{"code":"not_found","message":"no route"}}"#)
        }
        let composer = ComposerModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            sessionKey: DraftStore.blankKey,
            draftStore: draftStore,
            uploader: AttachmentUploader(configuration: MockURLProtocol.makeConfiguration()),
            console: nil,
            networkSession: MockURLProtocol.makeSession()
        )
        composer.draft.text = "first input"
        composer.draft.workdir = "/proj"
        composer.draft.provider = "opencode"
        composer.persistNow()
        let model = NewSessionModel(
            server: server, credential: PodiumCredential(authKind: .none),
            draftStore: draftStore, recentWorkdirs: recentWorkdirs, composer: composer,
            session: MockURLProtocol.makeSession()
        )
        let sessionID = await model.send()
        XCTAssertEqual(sessionID, "cs_new")
        XCTAssertTrue(TimelineFollowRequestStore.consume(
            serverID: server.id, sessionID: "cs_new"
        ))
        let bodyObject = try XCTUnwrap(try JSONSerialization.jsonObject(with: createBody ?? Data()) as? [String: Any])
        XCTAssertEqual(bodyObject["provider"] as? String, "opencode")
        XCTAssertEqual(bodyObject["workdir"] as? String, "/proj")
        let blocks = try XCTUnwrap(bodyObject["prompt"] as? [[String: Any]])
        XCTAssertEqual(blocks.first?["text"] as? String, "first input", "the first turn rides as prompt blocks")
        // The blank draft record is gone after a successful first send.
        XCTAssertEqual(draftStore.draft(serverID: server.id, sessionKey: DraftStore.blankKey), Draft())
        XCTAssertEqual(composer.draft, Draft(), "the in-memory draft is cleared before the page disappears")
        XCTAssertEqual(recentWorkdirs.paths(for: server.id), ["/proj"])
        composer.persistNow()
        XCTAssertEqual(
            draftStore.draft(serverID: server.id, sessionKey: DraftStore.blankKey),
            Draft(),
            "a final page save cannot recreate the sent draft"
        )
    }

    func testWorkdirCompletionUsesTheTypedParentAndFiltersTheLastSegment() async throws {
        MockURLProtocol.handler = { request in
            let components = try XCTUnwrap(URLComponents(url: request.url!, resolvingAgainstBaseURL: false))
            XCTAssertEqual(components.path, "/api/fs")
            XCTAssertEqual(
                components.queryItems?.first(where: { $0.name == "path" })?.value,
                "~/projects"
            )
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            let body = """
            {"path":"/Users/test/projects","parent":"/Users/test","entries":[
              {"name":"conductor","type":"dir"},
              {"name":"docs","type":"dir"},
              {"name":"Config","type":"dir"}
            ],"truncated":false}
            """
            return (response, Data(body.utf8))
        }
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!,
            auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        let browser = WorkdirBrowserModel(repository: SessionRepository(client: client))

        await browser.complete(input: "~/projects/con")

        XCTAssertEqual(browser.suggestions, ["~/projects/conductor", "~/projects/Config"])
        XCTAssertNil(browser.error)
    }

    func testWorkdirCompletionPathHelpers() {
        XCTAssertEqual(WorkdirBrowserModel.completionParent(for: "/ho"), "/")
        XCTAssertEqual(WorkdirBrowserModel.completionParent(for: "~/projects/con"), "~/projects")
        XCTAssertEqual(WorkdirBrowserModel.completionParent(for: "~"), "~")
        XCTAssertEqual(WorkdirBrowserModel.completionParent(for: "projects"), ".")
        XCTAssertEqual(WorkdirBrowserModel.completionSegment(for: "~/projects/con"), "con")
        XCTAssertEqual(WorkdirBrowserModel.join(parent: "/", child: "home"), "/home")
        XCTAssertEqual(WorkdirBrowserModel.join(parent: ".", child: "projects"), "projects")
    }

    func testWorkdirCompletionQueriesCurrentDirectoryForRelativePrefix() async throws {
        MockURLProtocol.handler = { request in
            let components = try XCTUnwrap(URLComponents(url: request.url!, resolvingAgainstBaseURL: false))
            XCTAssertEqual(
                components.queryItems?.first(where: { $0.name == "path" })?.value,
                "."
            )
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            let body = """
            {"path":"/srv/conductor","parent":"/srv","entries":[
              {"name":"projects","type":"dir"},
              {"name":"podium","type":"dir"}
            ],"truncated":false}
            """
            return (response, Data(body.utf8))
        }
        let client = PodiumClient(
            baseURL: URL(string: server.baseURL)!,
            auth: PodiumCredential(authKind: .none),
            session: MockURLProtocol.makeSession()
        )
        let browser = WorkdirBrowserModel(repository: SessionRepository(client: client))

        await browser.complete(input: "projects")

        XCTAssertEqual(browser.suggestions, ["projects"])
        XCTAssertNil(browser.error)
    }

    func testSendFailureKeepsTheWholeDraft() async throws {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 400, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"error":{"code":"bad_request","message":"workdir missing"}}"#.utf8))
        }
        let composer = ComposerModel(
            server: server,
            credential: PodiumCredential(authKind: .none),
            sessionKey: DraftStore.blankKey,
            draftStore: draftStore,
            uploader: AttachmentUploader(configuration: MockURLProtocol.makeConfiguration()),
            console: nil,
            networkSession: MockURLProtocol.makeSession()
        )
        composer.draft.text = "careful text"
        composer.draft.workdir = "/proj"
        composer.draft.provider = "opencode"
        composer.persistNow()
        let model = NewSessionModel(
            server: server, credential: PodiumCredential(authKind: .none),
            draftStore: draftStore, composer: composer,
            session: MockURLProtocol.makeSession()
        )
        let sessionID = await model.send()
        XCTAssertNil(sessionID)
        XCTAssertNotNil(model.sendError)
        XCTAssertEqual(draftStore.draft(serverID: server.id, sessionKey: DraftStore.blankKey).text, "careful text", "failure keeps the complete draft")
    }
}
