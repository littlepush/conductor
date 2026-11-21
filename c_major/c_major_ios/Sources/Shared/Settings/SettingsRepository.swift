import Foundation

/// Typed wrappers over the podium endpoints the iPad Settings pages use
/// (api.md §4.8, §11, §14, §17–§21). Server data is only assembled here;
/// views and models consume the decoded values. The template save and
/// validate calls reuse the server's own checks — the client never repeats
/// validation rules locally.
struct SettingsRepository: Sendable {
    let client: PodiumClient

    // MARK: - Custom skins (§4.8)

    func customSkins() async throws -> CustomSkinListResponse {
        try await client.get("/api/custom-skins")
    }

    func createCustomSkin(_ body: CustomSkinWriteBody) async throws -> CustomSkin {
        try await client.post("/api/custom-skins", body: body)
    }

    func updateCustomSkin(skinID: String, _ body: CustomSkinWriteBody) async throws -> CustomSkin {
        try await client.put("/api/custom-skins/\(skinID)", body: body)
    }

    func deleteCustomSkin(skinID: String) async throws {
        try await client.delete("/api/custom-skins/\(skinID)")
    }

    // MARK: - Templates (§11)

    /// `GET /api/templates` — one page big enough for a personal server; the
    /// composer picker uses the same convention.
    func templates() async throws -> TemplateListResponse {
        try await client.get("/api/templates", query: ["limit": "200"])
    }

    /// `GET /api/templates/{name}`.
    func template(name: String) async throws -> TemplateRecord {
        try await client.get("/api/templates/\(name)")
    }

    /// `POST /api/templates/validate` — the server's own full check; a 200
    /// with a non-empty `errors` list means the body would be rejected.
    func validateTemplate(body: JSONValue) async throws -> TemplateValidateResponse {
        try await client.post("/api/templates/validate", body: body)
    }

    /// `POST /api/templates/save` (§11.1).
    func saveTemplate(_ request: TemplateSaveRequest) async throws -> TemplateSaveResponse {
        try await client.post("/api/templates/save", body: request)
    }

    /// `POST /api/templates/delete` (§11.3).
    func deleteTemplate(_ request: TemplateDeleteRequest) async throws {
        _ = try await client.post("/api/templates/delete", body: request) as TemplateDeleteResponse
    }

    // MARK: - Statistics (§14)

    /// `GET /api/stats?daily_days=7|30`. Only 7 and 30 are accepted.
    func stats(dailyDays: Int) async throws -> StatsResponse {
        try await client.get("/api/stats", query: ["daily_days": String(dailyDays)])
    }

    // MARK: - MCP servers (§17/§18)

    func mcpServers() async throws -> MCPServerListResponse {
        try await client.get("/api/mcp-servers")
    }

    func createMCPServer(_ body: MCPCreateBody) async throws -> MCPServer {
        try await client.post("/api/mcp-servers", body: body)
    }

    /// `PATCH /api/mcp-servers/{id}` — partial update.
    func updateMCPServer(id: String, body: MCPUpdateBody) async throws -> MCPServer {
        try await client.patch("/api/mcp-servers/\(id)", body: body)
    }

    func deleteMCPServer(id: String) async throws {
        try await client.delete("/api/mcp-servers/\(id)")
    }

    // MARK: - AGENTS.md (§19)

    func agentsMD() async throws -> AgentsMDResponse {
        try await client.get("/api/agents-md")
    }

    func writeGlobalAgentsMD(content: String) async throws -> AgentsMDResponse.Section {
        try await client.put("/api/agents-md/global", body: AgentsMDWriteBody(content: content))
    }

    func writeProviderAgentsMD(provider: String, content: String) async throws -> AgentsMDResponse.Section {
        try await client.put(
            "/api/agents-md/\(provider)",
            body: AgentsMDWriteBody(content: content)
        )
    }

    func deleteProviderAgentsMD(provider: String) async throws {
        try await client.delete("/api/agents-md/\(provider)")
    }

    // MARK: - Skills (§19)

    func skills() async throws -> SkillListResponse {
        try await client.get("/api/skills")
    }

    func createSkill(name: String, content: String) async throws -> SkillSummary {
        try await client.post(
            "/api/skills",
            body: SkillCreateBody(name: name, content: content)
        )
    }

    /// Reads the skill's SKILL.md through the content endpoint.
    func skillMD(skillID: String) async throws -> SkillContentResponse {
        try await client.get("/api/skills/\(skillID)/content", query: ["path": "SKILL.md"])
    }

    func writeSkillMD(skillID: String, content: String) async throws -> SkillWriteResponse {
        try await client.put(
            "/api/skills/\(skillID)/skill-md",
            body: SkillMDWriteBody(content: content)
        )
    }

    func deleteSkill(skillID: String) async throws {
        try await client.delete("/api/skills/\(skillID)")
    }

    // MARK: - Sync (§21)

    func syncStatus(limit: Int = 10) async throws -> SyncStatusResponse {
        try await client.get("/api/sync", query: ["limit": String(limit)])
    }

    /// Manual trigger; optional provider subset.
    func triggerSync(providers: [String]? = nil) async throws -> SyncTriggerResponse {
        struct Body: Codable, Equatable, Sendable {
            let providers: [String]?
        }
        return try await client.post("/api/sync", body: Body(providers: providers))
    }
}
