import XCTest
@testable import c_major_ios

/// The Settings repository's request shapes: paths, methods and bodies for
/// custom skins, templates, stats, MCP, AGENTS.md, skills and sync
/// (api.md §4.8, §11, §14, §17–§21).
@MainActor
final class SettingsRepositoryTests: XCTestCase {
    private var repository: SettingsRepository!

    override func setUpWithError() throws {
        MockURLProtocol.reset()
        repository = SettingsRepository(
            client: PodiumClient(
                baseURL: URL(string: "http://127.0.0.1:4099")!,
                auth: PodiumCredential(authKind: .token, credential: "secret"),
                timeout: 5,
                session: MockURLProtocol.makeSession()
            )
        )
    }

    override func tearDownWithError() throws {
        MockURLProtocol.reset()
    }

    private func recordedBody(_ request: URLRequest?) throws -> [String: Any] {
        let data = MockURLProtocol.body(of: request ?? URLRequest(url: URL(string: "http://x")!))
        guard !data.isEmpty else { return [:] }
        return try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
    }

    // MARK: - Custom skins

    func testCustomSkinCRUDRequestShapes() async throws {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            if request.url?.path.hasPrefix("/api/custom-skins") == true, request.httpMethod == "GET" {
                return (response, Data(#"{"items": [], "total": 0}"#.utf8))
            }
            return (response, Data(#"{"id": "s", "name": "n", "base_skin": null, "colors": {}, "created_at": "t", "updated_at": "t"}"#.utf8))
        }

        _ = try await repository.customSkins()
        let skin = CustomSkinWriteBody(name: "Mine", baseSkin: "paper", colors: ["accent": "#123456"])
        _ = try await repository.createCustomSkin(skin)
        _ = try await repository.updateCustomSkin(skinID: "skin_9", skin)
        try await repository.deleteCustomSkin(skinID: "skin_9")

        let requests = MockURLProtocol.recordedRequests
        XCTAssertEqual(requests[0].url?.path, "/api/custom-skins")
        XCTAssertEqual(requests[0].httpMethod, "GET")
        XCTAssertEqual(requests[1].httpMethod, "POST")
        let createBody = try recordedBody(requests[1])
        XCTAssertEqual(createBody["name"] as? String, "Mine")
        XCTAssertEqual(createBody["base_skin"] as? String, "paper")
        XCTAssertEqual(requests[2].httpMethod, "PUT")
        XCTAssertEqual(requests[2].url?.path, "/api/custom-skins/skin_9")
        XCTAssertEqual(requests[3].httpMethod, "DELETE")
        XCTAssertEqual(requests[3].url?.path, "/api/custom-skins/skin_9")
        // Credentials travel in the header, never in the URL (design §4.2).
        XCTAssertEqual(requests[0].value(forHTTPHeaderField: "Authorization"), "Bearer secret")
    }

    // MARK: - Templates

    func testTemplateValidateSendsTheBodyForServerSideChecks() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/validate",
            status: 200,
            body: #"{"errors": [], "warnings": [], "issues": []}"#
        )
        let body: JSONValue = .object(["name": .string("demo"), "entry": .string("a")])
        let response = try await repository.validateTemplate(body: body)
        XCTAssertTrue(response.errors.isEmpty)
        let sent = try recordedBody(MockURLProtocol.recordedRequests.first)
        XCTAssertEqual(sent["name"] as? String, "demo", "the request body is the template body itself")
    }

    func testTemplateSaveCarriesRequestIDOriginalAndBody() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "warnings": []}"#
        )
        let body: JSONValue = .object(["name": .string("demo")])
        let request = TemplateSaveRequest(
            requestID: "req_42",
            originalName: "demo",
            original: TemplateOriginal(body: .object(["name": .string("demo")]), canvas: .null),
            body: body,
            canvas: .object(["version": .number(3)])
        )
        _ = try await repository.saveTemplate(request)
        let sent = try recordedBody(MockURLProtocol.recordedRequests.first)
        XCTAssertEqual(sent["request_id"] as? String, "req_42")
        XCTAssertEqual((sent["original"] as? [String: Any])?["body"] as? [String: String], ["name": "demo"])
        XCTAssertEqual((sent["canvas"] as? [String: Any])?["version"] as? Double, 3)
    }

    func testTemplateDeletePostsNameAndSnapshot() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/delete",
            status: 200,
            body: #"{"deleted": "demo"}"#
        )
        try await repository.deleteTemplate(
            TemplateDeleteRequest(
                name: "demo",
                requestID: "req_7",
                original: TemplateOriginal(body: .object(["name": .string("demo")]), canvas: .null)
            )
        )
        let request = MockURLProtocol.recordedRequests.first
        XCTAssertEqual(request?.url?.path, "/api/templates/delete")
        let sent = try recordedBody(request)
        XCTAssertEqual(sent["name"] as? String, "demo")
        XCTAssertEqual(sent["request_id"] as? String, "req_7")
        XCTAssertNotNil(sent["original"])
    }

    // MARK: - Stats

    func testStatsQueryCarriesDailyDays() async throws {
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/stats",
            status: 200,
            body: #"""
            {"turns": {"count": 0}, "jobs": {"count": 0},
             "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0,
             "reasoning_output": 0, "total": 0, "available": false},
             "sessions": {"total": 0, "active": 0, "waiting": 0},
             "daily_turns": [], "provider_share": [], "outcomes": [], "provider_tokens": []}
            """#
        )
        _ = try await repository.stats(dailyDays: 30)
        let query = MockURLProtocol.recordedRequests.first?.url?.query
        XCTAssertTrue(query?.contains("daily_days=30") == true)
    }

    // MARK: - MCP

    func testMCPCreateAndUpdateRequestShapes() async throws {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            return (response, Data(
                #"""
                {"id": "mc_1", "name": "penpot", "base": null, "overrides": {}, "enabled": true,
                 "created_at": "t", "updated_at": "t"}
                """#.utf8
            ))
        }
        _ = try await repository.createMCPServer(
            MCPCreateBody(
                name: "penpot",
                base: nil,
                overrides: ["opencode": MCPEntryValue(kind: .http, url: "https://p/mcp")]
            )
        )
        _ = try await repository.updateMCPServer(
            id: "mc_1",
            body: MCPUpdateBody(name: "renamed", enabled: false)
        )
        try await repository.deleteMCPServer(id: "mc_1")

        let requests = MockURLProtocol.recordedRequests
        XCTAssertEqual(requests[0].httpMethod, "POST")
        let createBody = try recordedBody(requests[0])
        XCTAssertEqual((createBody["overrides"] as? [String: Any])?["opencode"] as? [String: String],
                       ["type": "http", "url": "https://p/mcp"])
        XCTAssertEqual(requests[1].httpMethod, "PATCH")
        XCTAssertEqual(requests[1].url?.path, "/api/mcp-servers/mc_1")
        let patchBody = try recordedBody(requests[1])
        XCTAssertEqual(patchBody["name"] as? String, "renamed")
        XCTAssertEqual(patchBody["enabled"] as? Bool, false)
        XCTAssertEqual(requests[2].httpMethod, "DELETE")
    }

    // MARK: - AGENTS.md

    func testAgentsMDWritesTargetTheRightPaths() async throws {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            if request.httpMethod == "GET" {
                return (response, Data(
                    #"{"global": {"content": "", "updated_at": null}, "providers": {}}"#.utf8
                ))
            }
            // PUT returns the written section (api.md §19 / agents_md.py).
            return (response, Data(
                ##"{"provider": "global", "content": "# global", "updated_at": "t"}"##.utf8
            ))
        }
        let written = try await repository.writeGlobalAgentsMD(content: "# global")
        XCTAssertEqual(written.content, "# global")
        try await repository.writeProviderAgentsMD(provider: "kimi", content: "# kimi")
        try await repository.deleteProviderAgentsMD(provider: "kimi")

        let requests = MockURLProtocol.recordedRequests
        XCTAssertEqual(requests[0].url?.path, "/api/agents-md/global")
        XCTAssertEqual(requests[0].httpMethod, "PUT")
        let globalBody = try recordedBody(requests[0])
        XCTAssertEqual(globalBody["content"] as? String, "# global")
        XCTAssertEqual(requests[1].url?.path, "/api/agents-md/kimi")
        XCTAssertEqual(requests[2].httpMethod, "DELETE")
    }

    // MARK: - Skills

    func testSkillCreateAndSkillMDShapes() async throws {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            if request.url?.query?.contains("path=SKILL.md") == true {
                return (response, Data(##"{"path": "SKILL.md", "content": "# old"}"##.utf8))
            }
            return (response, Data(
                #"""
                {"id": "sk_1", "name": "review", "description": "", "file_count": 1,
                 "created_at": "t", "updated_at": "t"}
                """#.utf8
            ))
        }
        _ = try await repository.createSkill(name: "review", content: "# review")
        let content = try await repository.skillMD(skillID: "sk_1")
        XCTAssertEqual(content.content, "# old")
        try await repository.writeSkillMD(skillID: "sk_1", content: "# new")

        let requests = MockURLProtocol.recordedRequests
        let createBody = try recordedBody(requests[0])
        XCTAssertEqual(createBody["name"] as? String, "review")
        XCTAssertEqual(requests[1].url?.query?.contains("path=SKILL.md") == true, true)
        XCTAssertEqual(requests[2].url?.path, "/api/skills/sk_1/skill-md")
        let writeBody = try recordedBody(requests[2])
        XCTAssertEqual(writeBody["content"] as? String, "# new")
    }

    // MARK: - Sync

    func testSyncTriggerAndStatusPaths() async throws {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            if request.httpMethod == "POST" {
                return (response, Data(#"{"run_id": "sy_9", "status": "running"}"#.utf8))
            }
            return (response, Data(
                #"""
                {"running": true, "current_run_id": "sy_9", "last_run": null, "history": []}
                """#.utf8
            ))
        }
        let triggered = try await repository.triggerSync(providers: ["opencode"])
        XCTAssertEqual(triggered.runID, "sy_9")
        let status = try await repository.syncStatus()
        XCTAssertTrue(status.running)

        let requests = MockURLProtocol.recordedRequests
        XCTAssertEqual(requests[0].httpMethod, "POST")
        let body = try recordedBody(requests[0])
        XCTAssertEqual(body["providers"] as? [String], ["opencode"])
        XCTAssertTrue(requests[1].url?.query?.contains("limit=") == true)
    }
}
