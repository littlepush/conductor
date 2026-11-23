import Foundation

/// Wire models for the iPad Settings pages (api.md §4.8, §6, §11, §14,
/// §17–§21). Field names and optionality follow `podium/docs/api.md`; that
/// file stays the single authority. Keys not listed here are ignored by the
/// decoder, so a newer server never breaks this client.

// MARK: - Custom skins (api.md §4.8)

/// One server-stored custom skin. `colors` carries all 16 skin keys (see
/// `SkinColorKey`); values are lowercase hex color strings (`#rrggbb` or
/// `#rrggbbaa`).
struct CustomSkin: Codable, Equatable, Identifiable, Sendable {
    let id: String
    let name: String
    let baseSkin: String?
    let colors: [String: String]
    let createdAt: String
    let updatedAt: String

    enum CodingKeys: String, CodingKey {
        case id, name, colors
        case baseSkin = "base_skin"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

/// `GET /api/custom-skins` — the full list, no pagination.
struct CustomSkinListResponse: Codable, Equatable, Sendable {
    let items: [CustomSkin]
    let total: Int
}

/// Body for `POST /api/custom-skins` and `PUT /api/custom-skins/{skin_id}`.
/// The editor always sends all three keys (an absent base skin travels as
/// an explicit null — the server accepts null or a name).
struct CustomSkinWriteBody: Encodable, Equatable, Sendable {
    let name: String
    let baseSkin: String?
    let colors: [String: String]

    enum CodingKeys: String, CodingKey {
        case name, colors
        case baseSkin = "base_skin"
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(name, forKey: .name)
        try container.encode(baseSkin, forKey: .baseSkin)
        try container.encode(colors, forKey: .colors)
    }
}

// MARK: - Templates (api.md §11)

/// One template as the list and the read endpoint return it: the DSL body
/// (`templates.md` §2) plus the stored canvas. The body stays a `JSONValue`
/// — the client edits fields through the editor model, and the server owns
/// every validation rule.
struct TemplateRecord: Codable, Equatable, Sendable, Identifiable {
    let name: String
    let body: JSONValue
    let createdAt: String
    let updatedAt: String
    let warnings: [String]
    let canvas: JSONValue?

    enum CodingKeys: String, CodingKey {
        case name, body, canvas, warnings
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }

    var id: String { name }
}

/// `GET /api/templates` — paged like the other lists.
struct TemplateListResponse: Codable, Equatable, Sendable {
    let items: [TemplateRecord]
    let total: Int
}

/// One located problem from `POST /api/templates/validate` (§11.4 `issues`).
struct TemplateIssue: Codable, Equatable, Sendable {
    let severity: String
    let code: String
    let message: String
    let stepID: String?
    let field: String?

    enum CodingKeys: String, CodingKey {
        case severity, code, message
        case stepID = "step_id"
        case field
    }
}

/// `POST /api/templates/validate` — validation failure is a 200 with a
/// non-empty `errors` list, not an HTTP error (§11.4).
struct TemplateValidateResponse: Codable, Equatable, Sendable {
    let errors: [String]
    let warnings: [String]
    let issues: [TemplateIssue]?
}

/// The "as opened" snapshot the save and delete endpoints compare against
/// (§11.1: both parts always come from one read).
struct TemplateOriginal: Codable, Equatable, Sendable {
    let body: JSONValue
    let canvas: JSONValue

    enum CodingKeys: String, CodingKey {
        case body, canvas
    }
}

/// `POST /api/templates/save` request (§11.1). Create sends a nil
/// `originalName` and nil `original`; updates and renames send the snapshot
/// the editor opened with.
struct TemplateSaveRequest: Codable, Equatable, Sendable {
    let requestID: String
    let originalName: String?
    let original: TemplateOriginal?
    let body: JSONValue
    let canvas: JSONValue?

    enum CodingKeys: String, CodingKey {
        case body, canvas, original
        case requestID = "request_id"
        case originalName = "original_name"
    }
}

/// The save endpoint's response (§11.1): the committed result flag pair
/// plus the saved template content. `committed` and `replayed` default to
/// true when absent (fresh saves omit them). `current` is false when the
/// template was renamed or deleted on the server after this operation —
/// the body and canvas then echo the request, and the client refreshes the
/// list instead of treating the local view as current.
struct TemplateSaveResponse: Codable, Sendable {
    let name: String?
    let body: JSONValue?
    let canvas: JSONValue?
    let committed: Bool?
    let replayed: Bool?
    let current: Bool?
    let warnings: [String]?

    enum CodingKeys: String, CodingKey {
        case name, body, canvas, committed, replayed, current, warnings
    }
}

/// `POST /api/templates/delete` request and response (§11.3).
struct TemplateDeleteRequest: Codable, Equatable, Sendable {
    let name: String
    let requestID: String
    let original: TemplateOriginal

    enum CodingKeys: String, CodingKey {
        case name, original
        case requestID = "request_id"
    }
}

struct TemplateDeleteResponse: Codable, Equatable, Sendable {
    let deleted: String
}

// MARK: - Statistics (api.md §14)

/// `GET /api/stats?daily_days=7|30` — the fields the Statistics page shows.
struct StatsResponse: Codable, Equatable, Sendable {
    struct Counter: Codable, Equatable, Sendable {
        let count: Int
        let prevCount: Int?
        let deltaPct: Double?
        let formatterCount: Int?

        enum CodingKeys: String, CodingKey {
            case count
            case prevCount = "prev_count"
            case deltaPct = "delta_pct"
            case formatterCount = "formatter_count"
        }
    }

    struct Tokens: Codable, Equatable, Sendable {
        let input: Int
        let output: Int
        let cacheRead: Int
        let cacheWrite: Int
        let reasoningOutput: Int
        let total: Int
        let available: Bool

        enum CodingKeys: String, CodingKey {
            case input, output, total, available
            case cacheRead = "cache_read"
            case cacheWrite = "cache_write"
            case reasoningOutput = "reasoning_output"
        }
    }

    struct Sessions: Codable, Equatable, Sendable {
        let total: Int
        let active: Int
        let waiting: Int
    }

    struct DailyTurn: Codable, Equatable, Sendable {
        let date: String
        let count: Int
    }

    struct ProviderShare: Codable, Equatable, Sendable {
        let provider: String
        let tokens: Int
        let pct: Int
    }

    struct Outcome: Codable, Equatable, Sendable {
        let status: String
        let count: Int
        let pct: Int
    }

    struct ProviderTokens: Codable, Equatable, Sendable {
        let provider: String
        let input: Int
        let output: Int
        let cacheRead: Int
        let cacheWrite: Int
        let reasoningOutput: Int
        let total: Int
        let reportedTurns: Int

        enum CodingKeys: String, CodingKey {
            case provider, input, output, total
            case cacheRead = "cache_read"
            case cacheWrite = "cache_write"
            case reasoningOutput = "reasoning_output"
            case reportedTurns = "reported_turns"
        }
    }

    let turns: Counter
    let jobs: Counter
    let tokens: Tokens
    let sessions: Sessions
    let dailyTurns: [DailyTurn]
    let providerShare: [ProviderShare]
    let outcomes: [Outcome]
    let providerTokens: [ProviderTokens]

    enum CodingKeys: String, CodingKey {
        case turns, jobs, tokens, sessions, outcomes
        case dailyTurns = "daily_turns"
        case providerShare = "provider_share"
        case providerTokens = "provider_tokens"
    }
}

// MARK: - MCP servers (api.md §17/§18)

/// One MCP entry value: `{"type": "http", "url": …, "headers": …}` or
/// `{"type": "stdio", "command": […], "env": …}` (api.md §18).
struct MCPEntryValue: Codable, Equatable, Sendable {
    enum Kind: String, Codable, Sendable {
        case http
        case stdio
    }

    let kind: Kind
    /// Mutable so the editor bindings can write one field in place; the
    /// shape's forbidden fields stay nil for the kind.
    var url: String?
    var headers: [String: String]?
    var command: [String]?
    var env: [String: String]?

    enum CodingKeys: String, CodingKey {
        case url, headers, command, env
        case kind = "type"
    }

    init(
        kind: Kind,
        url: String? = nil,
        headers: [String: String]? = nil,
        command: [String]? = nil,
        env: [String: String]? = nil
    ) {
        self.kind = kind
        self.url = url
        self.headers = headers
        self.command = command
        self.env = env
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let kind = try container.decode(Kind.self, forKey: .kind)
        self.kind = kind
        switch kind {
        case .http:
            url = try? container.decodeIfPresent(String.self, forKey: .url)
            headers = try? container.decodeIfPresent([String: String].self, forKey: .headers)
            command = nil
            env = nil
        case .stdio:
            url = nil
            headers = nil
            command = try? container.decodeIfPresent([String].self, forKey: .command)
            env = try? container.decodeIfPresent([String: String].self, forKey: .env)
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(kind, forKey: .kind)
        switch kind {
        case .http:
            try container.encodeIfPresent(url, forKey: .url)
            try container.encodeIfPresent(headers, forKey: .headers)
        case .stdio:
            try container.encodeIfPresent(command, forKey: .command)
            try container.encodeIfPresent(env, forKey: .env)
        }
    }

    /// One-line summary for the list row.
    var summary: String {
        switch kind {
        case .http: return url ?? ""
        case .stdio: return (command ?? []).joined(separator: " ")
        }
    }
}

/// One MCP server row (api.md §17). `base` is the shared value; `overrides`
/// maps a provider name to a full replacement value.
struct MCPServer: Codable, Equatable, Identifiable, Sendable {
    let id: String
    let name: String
    let base: MCPEntryValue?
    let overrides: [String: MCPEntryValue]
    let enabled: Bool
    let createdAt: String
    let updatedAt: String

    enum CodingKeys: String, CodingKey {
        case id, name, base, overrides, enabled
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

struct MCPServerListResponse: Codable, Equatable, Sendable {
    let items: [MCPServer]
    let total: Int
}

/// Body for `POST /api/mcp-servers` (name + optional base/overrides).
struct MCPCreateBody: Codable, Equatable, Sendable {
    let name: String
    let base: MCPEntryValue?
    let overrides: [String: MCPEntryValue]?
}

/// Body for `PATCH /api/mcp-servers/{id}` — only the given keys change;
/// `overrides` replaces as a whole; `clearBase` sends an explicit
/// `base: null` (the only way to clear the shared value, api.md §18).
/// `replaceOverrides` sends the `overrides` key even when the map is empty,
/// so an edit that removes every override actually replaces the old list
/// (the server replaces the whole map whenever the key is present and keeps
/// the old values when the key is absent).
struct MCPUpdateBody: Encodable, Sendable {
    var name: String?
    var base: MCPEntryValue?
    /// True sends `"base": null` regardless of `base`.
    var clearBase: Bool
    var overrides: [String: MCPEntryValue]?
    /// True sends `"overrides": {…}` even when the map is nil or empty.
    var replaceOverrides: Bool
    var enabled: Bool?

    enum CodingKeys: String, CodingKey {
        case name, base, overrides, enabled
        case clearBase
        case replaceOverrides
    }

    init(
        name: String? = nil,
        base: MCPEntryValue? = nil,
        clearBase: Bool = false,
        overrides: [String: MCPEntryValue]? = nil,
        replaceOverrides: Bool = false,
        enabled: Bool? = nil
    ) {
        self.name = name
        self.base = base
        self.clearBase = clearBase
        self.overrides = overrides
        self.replaceOverrides = replaceOverrides
        self.enabled = enabled
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encodeIfPresent(name, forKey: .name)
        if clearBase {
            try container.encodeNil(forKey: .base)
        } else {
            try container.encodeIfPresent(base, forKey: .base)
        }
        if replaceOverrides {
            // Whole replacement, including the empty map (server §18: the
            // combination with base must still be non-empty; a rejected
            // combination surfaces as an error and the editor keeps input).
            try container.encode(overrides ?? [:], forKey: .overrides)
        } else {
            try container.encodeIfPresent(overrides, forKey: .overrides)
        }
        try container.encodeIfPresent(enabled, forKey: .enabled)
    }
}

// MARK: - AGENTS.md (api.md §19)

/// `GET /api/agents-md` — the global section plus the per-provider sections
/// that exist.
struct AgentsMDResponse: Codable, Equatable, Sendable {
    struct Section: Codable, Equatable, Sendable {
        let content: String
        let updatedAt: String?

        enum CodingKeys: String, CodingKey {
            case content
            case updatedAt = "updated_at"
        }
    }

    let global: Section
    let providers: [String: Section]
}

/// Write body for `PUT /api/agents-md/global` and `PUT /api/agents-md/{provider}`.
struct AgentsMDWriteBody: Codable, Equatable, Sendable {
    let content: String
}

// MARK: - Skills (api.md §19)

/// One skill row from `GET /api/skills`.
struct SkillSummary: Codable, Equatable, Identifiable, Sendable {
    let id: String
    let name: String
    let description: String
    let fileCount: Int
    let createdAt: String
    let updatedAt: String

    enum CodingKeys: String, CodingKey {
        case id, name, description
        case fileCount = "file_count"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

struct SkillListResponse: Codable, Equatable, Sendable {
    let items: [SkillSummary]
    let total: Int
}

/// Body for `POST /api/skills` (single-file skill creation).
struct SkillCreateBody: Codable, Equatable, Sendable {
    let name: String
    let content: String
}

/// Body for `PUT /api/skills/{id}/skill-md`.
struct SkillMDWriteBody: Codable, Equatable, Sendable {
    let content: String
}

/// `GET /api/skills/{id}/content?path=SKILL.md` — `{path, content}`.
struct SkillContentResponse: Codable, Equatable, Sendable {
    let path: String
    let content: String
}

/// `PUT /api/skills/{id}/skill-md` response — the updated row without the
/// file count (the server omits it here).
struct SkillWriteResponse: Codable, Equatable, Sendable {
    let id: String
    let name: String
    let description: String
    let updatedAt: String

    enum CodingKeys: String, CodingKey {
        case id, name, description
        case updatedAt = "updated_at"
    }
}

// MARK: - Sync (api.md §21)

/// `GET /api/sync` — the sync status and recent runs.
struct SyncStatusResponse: Codable, Equatable, Sendable {
    struct Run: Codable, Equatable, Sendable {
        let id: String
        let trigger: String
        let status: String
        let startedAt: String?
        let finishedAt: String?
        /// The result summary as the server wrote it (open shape).
        let result: JSONValue?

        enum CodingKeys: String, CodingKey {
            case id, trigger, status, result
            case startedAt = "started_at"
            case finishedAt = "finished_at"
        }
    }

    let running: Bool
    let currentRunID: String?
    let lastRun: Run?
    let history: [Run]

    enum CodingKeys: String, CodingKey {
        case running, history
        case currentRunID = "current_run_id"
        case lastRun = "last_run"
    }
}

/// `POST /api/sync` response — the run is accepted, not finished.
struct SyncTriggerResponse: Codable, Equatable, Sendable {
    let runID: String
    let status: String

    enum CodingKeys: String, CodingKey {
        case runID = "run_id"
        case status
    }
}
