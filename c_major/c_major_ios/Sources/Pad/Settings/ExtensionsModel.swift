import Combine
import Foundation

/// The Extensions section's data (web S3.7): sync status, the AGENTS.md
/// sections, the MCP servers and the skills, all for the active server.
/// Every write goes through the server's own endpoints; failures keep the
/// edited text in the fields.
@MainActor
final class ExtensionsModel: ObservableObject {
    @Published private(set) var sync: SyncStatusResponse?
    @Published private(set) var agentsMD: AgentsMDResponse?
    @Published private(set) var mcpServers: [MCPServer] = []
    @Published private(set) var skills: [SkillSummary] = []
    @Published private(set) var isLoading = false
    @Published private(set) var syncBusy = false
    /// Failure of a write action, shown next to the section that caused it.
    @Published var failureText: String?

    private let manager: ConnectionManager
    /// Injectable so tests route requests through a mock protocol.
    private let networkSession: URLSession
    private let syncPollIntervalNanoseconds: UInt64
    private var serverID: UUID?

    init(
        manager: ConnectionManager,
        session: URLSession = .shared,
        syncPollIntervalNanoseconds: UInt64 = 500_000_000
    ) {
        self.manager = manager
        self.networkSession = session
        self.syncPollIntervalNanoseconds = syncPollIntervalNanoseconds
    }

    private func repository() -> SettingsRepository? {
        guard let server = manager.activeServer else { return nil }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        return SettingsRepository(client: PodiumClient(baseURL: base, auth: credential, timeout: 15, session: networkSession))
    }

    /// Loads everything. A section that fails keeps its previous content.
    func reload() async {
        guard let server = manager.activeServer else { return }
        if SettingsVisualFixture.isEnabled {
            loadVisualFixture(serverID: server.id)
            return
        }
        guard let repository = repository() else { return }
        if serverID != server.id {
            serverID = server.id
            sync = nil
            agentsMD = nil
            mcpServers = []
            skills = []
        }
        failureText = nil
        isLoading = true
        defer { isLoading = false }
        do {
            sync = try await repository.syncStatus()
        } catch {
            failureText = error.requestMessage
        }
        do {
            agentsMD = try await repository.agentsMD()
        } catch {
            failureText = error.requestMessage
        }
        do {
            mcpServers = try await repository.mcpServers().items
        } catch {
            failureText = error.requestMessage
        }
        do {
            skills = try await repository.skills().items
        } catch {
            failureText = error.requestMessage
        }
    }

    /// Applies the finalized board data without issuing network requests.
    /// UI tests opt into this fixture explicitly and still exercise the
    /// regular app, Settings, section, and subpage navigation controls.
    private func loadVisualFixture(serverID: UUID) {
        self.serverID = serverID
        failureText = nil
        isLoading = false
        sync = SyncStatusResponse(
            running: false,
            currentRunID: nil,
            lastRun: SyncStatusResponse.Run(
                id: "settings-visual-sync",
                trigger: "manual",
                status: "Partial",
                startedAt: "Today, 09:34",
                finishedAt: "Today, 09:34",
                result: .object([
                    "providers": .array([
                        .object(["provider": .string("opencode"), "ok": .bool(true)]),
                        .object(["provider": .string("kimi"), "ok": .bool(true)]),
                        .object([
                            "provider": .string("zcode"),
                            "ok": .bool(false),
                            "targets": .array([
                                .object([
                                    "action": .string("failed"),
                                    "detail": .string("Provider unavailable"),
                                ]),
                            ]),
                        ]),
                    ]),
                ])
            ),
            history: []
        )
        agentsMD = AgentsMDResponse(
            global: AgentsMDResponse.Section(content: "", updatedAt: nil),
            providers: [
                "opencode": AgentsMDResponse.Section(
                    content: """
                    # Project instructions

                    Use the existing test suite for the changed module.
                    Preserve user input and agent output verbatim.
                    """,
                    updatedAt: "2026-10-25T09:34:00Z"
                ),
                "kimi": AgentsMDResponse.Section(content: "", updatedAt: nil),
                "zcode": AgentsMDResponse.Section(content: "", updatedAt: nil),
            ]
        )
        mcpServers = [
            MCPServer(
                id: "design-tools",
                name: "Design tools",
                base: MCPEntryValue(kind: .http, url: "https://tools.example/mcp"),
                overrides: [
                    "opencode": MCPEntryValue(kind: .http, url: "https://tools.example/mcp"),
                    "kimi": MCPEntryValue(kind: .http, url: "https://tools.example/mcp"),
                ],
                enabled: true,
                createdAt: "2026-10-25T09:34:00Z",
                updatedAt: "2026-10-25T09:34:00Z"
            ),
            MCPServer(
                id: "workspace-files",
                name: "Workspace files",
                base: MCPEntryValue(kind: .stdio, command: ["workspace-tools", "--workspace", "."]),
                overrides: [
                    "opencode": MCPEntryValue(
                        kind: .stdio,
                        command: ["workspace-tools", "--workspace", "."]
                    ),
                    "zcode": MCPEntryValue(
                        kind: .stdio,
                        command: ["workspace-tools", "--workspace", "."]
                    ),
                ],
                enabled: true,
                createdAt: "2026-10-25T09:34:00Z",
                updatedAt: "2026-10-25T09:34:00Z"
            ),
        ]
        skills = [
            SkillSummary(
                id: "migration-review",
                name: "migration-review",
                description: "Review migrations and rollback plans.",
                fileCount: 1,
                createdAt: "2026-10-25T09:34:00Z",
                updatedAt: "2026-10-25T09:34:00Z"
            ),
            SkillSummary(
                id: "release-notes",
                name: "release-notes",
                description: "Summarize changes for release notes.",
                fileCount: 1,
                createdAt: "2026-10-25T09:34:00Z",
                updatedAt: "2026-10-25T09:34:00Z"
            ),
        ]
    }

    // MARK: - Sync

    /// Manual trigger; the run then progresses on the server. The status
    /// stays read-only here — the client never computes sync results.
    func triggerSync(providers: [String]? = nil) async {
        guard let repository = repository() else { return }
        syncBusy = true
        defer { syncBusy = false }
        do {
            _ = try await repository.triggerSync(providers: providers)
            failureText = nil
            var latest = try await repository.syncStatus()
            sync = latest
            while latest.running {
                try await Task.sleep(nanoseconds: syncPollIntervalNanoseconds)
                try Task.checkCancellation()
                latest = try await repository.syncStatus()
                sync = latest
            }
        } catch is CancellationError {
            return
        } catch {
            failureText = error.requestMessage
        }
    }

    // MARK: - AGENTS.md

    /// Writes one section; on failure the editor keeps the text (the caller
    /// does not clear its field).
    func writeAgentsMD(sectionKey: String?, content: String) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            if let sectionKey {
                _ = try await repository.writeProviderAgentsMD(provider: sectionKey, content: content)
            } else {
                _ = try await repository.writeGlobalAgentsMD(content: content)
            }
            agentsMD = try await repository.agentsMD()
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }

    func deleteProviderSection(provider: String) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            try await repository.deleteProviderAgentsMD(provider: provider)
            agentsMD = try await repository.agentsMD()
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }

    // MARK: - MCP servers

    func createMCPServer(name: String, base: MCPEntryValue?, overrides: [String: MCPEntryValue]) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            _ = try await repository.createMCPServer(MCPCreateBody(name: name, base: base, overrides: overrides))
            mcpServers = try await repository.mcpServers().items
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }

    /// `PATCH` semantics: only the given keys change; `overrides` replaces
    /// as a whole — `replaceOverrides` sends the key even when the map is
    /// empty, so removing every override sticks; `clearBase` sends an
    /// explicit `base: null`.
    func updateMCPServer(
        id: String,
        name: String?,
        base: MCPEntryValue?,
        clearBase: Bool,
        overrides: [String: MCPEntryValue]?,
        replaceOverrides: Bool = false,
        enabled: Bool?
    ) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            _ = try await repository.updateMCPServer(
                id: id,
                body: MCPUpdateBody(
                    name: name,
                    base: base,
                    clearBase: clearBase,
                    overrides: overrides,
                    replaceOverrides: replaceOverrides,
                    enabled: enabled
                )
            )
            mcpServers = try await repository.mcpServers().items
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }

    func deleteMCPServer(id: String) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            try await repository.deleteMCPServer(id: id)
            mcpServers.removeAll { $0.id == id }
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }

    // MARK: - Skills

    func createSkill(name: String, content: String) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            _ = try await repository.createSkill(name: name, content: content)
            skills = try await repository.skills().items
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }

    /// Reads the current SKILL.md for the editor.
    func skillMD(skillID: String) async -> String? {
        if SettingsVisualFixture.isEnabled, skillID == "migration-review" {
            return """
            ---
            name: migration-review
            description: Review migrations and rollback plans.
            ---

            Inspect the migration and its rollback steps.
            Report gaps in verification.
            """
        }
        guard let repository = repository() else { return nil }
        do {
            return try await repository.skillMD(skillID: skillID).content
        } catch {
            failureText = error.requestMessage
            return nil
        }
    }

    func writeSkillMD(skillID: String, content: String) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            _ = try await repository.writeSkillMD(skillID: skillID, content: content)
            skills = try await repository.skills().items
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }

    func deleteSkill(skillID: String) async -> Bool {
        guard let repository = repository() else { return false }
        do {
            try await repository.deleteSkill(skillID: skillID)
            skills.removeAll { $0.id == skillID }
            failureText = nil
            return true
        } catch {
            failureText = error.requestMessage
            return false
        }
    }
}
