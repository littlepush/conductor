import Foundation

/// Wire models for sessions, turns, jobs, messages and the queue. Field
/// names and optionality follow `podium/docs/api.md`; that file stays the
/// single authority. Keys not listed here are ignored by the decoder, so a
/// newer server never breaks this client.

/// Prompt block sent with a publish request (api.md §4.1: only `text` and
/// `resource_link` are allowed).
enum PromptBlock: Codable, Equatable, Sendable {
    case text(String)
    /// `uri` is the upload response's `uri`; `name` is the original file
    /// name (optional on the wire — the server does not check it).
    case resourceLink(uri: String, name: String?)

    enum CodingKeys: String, CodingKey {
        case type, text, uri, name
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        switch try container.decode(String.self, forKey: .type) {
        case "text":
            self = .text(try container.decode(String.self, forKey: .text))
        case "resource_link":
            self = .resourceLink(
                uri: try container.decode(String.self, forKey: .uri),
                name: try? container.decode(String.self, forKey: .name)
            )
        case let other:
            throw DecodingError.dataCorruptedError(
                forKey: .type, in: container,
                debugDescription: "Unknown prompt block type \(other)."
            )
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .text(let text):
            try container.encode("text", forKey: .type)
            try container.encode(text, forKey: .text)
        case .resourceLink(let uri, let name):
            try container.encode("resource_link", forKey: .type)
            try container.encode(uri, forKey: .uri)
            try container.encodeIfPresent(name, forKey: .name)
        }
    }

    /// Plain text when this is a text block; attachments carry no inline text.
    var textValue: String? {
        if case .text(let text) = self { return text }
        return nil
    }
}

/// One question of a multi-question agent request (api.md §4.2f). A request
/// that carries exactly one entry is still answered as a single question.
struct RequestQuestion: Codable, Equatable, Sendable {
    let header: String
    let question: String
    let options: [String]
    /// True when several options may be selected; the answer's choice is an
    /// array for this question.
    let multiSelect: Bool?
    /// Descriptions aligned by label; only options that have one are present.
    let optionDetails: [OptionDetail]?

    enum CodingKeys: String, CodingKey {
        case header, question, options, multiSelect
        case optionDetails = "option_details"
    }

    /// One option description (`option_details` entry, api.md §4.2f).
    struct OptionDetail: Codable, Equatable, Sendable {
        let label: String
        let description: String
    }

    /// The description shown under an option, or nil when the option has none.
    func detail(for option: String) -> String? {
        optionDetails?.first { $0.label == option }?.description
    }
}

/// The waiting human request attached to a turn or job (api.md §4.2f).
/// `requestID` binds an agent-question wait to its record: empty for
/// declared waits, which never match a record id.
struct WaitingRequest: Codable, Equatable, Sendable {
    let kind: String
    let title: String
    let description: String
    let options: [String]
    /// Per-question entries; present even for single-question agent asks.
    let questions: [RequestQuestion]?
    /// Snapshot of the inputs a declared step read when it entered the wait.
    let inputs: [DeclaredInput]?
    /// Two-phase declared steps: `choice` (select a verdict) then `input`
    /// (free text). Absent for single-phase waits.
    let phase: String?
    /// Baton-side request id (api.md §4.2f, Issue #226). Older servers omit
    /// it; treat missing as empty, which never matches a record id.
    let requestID: String?

    enum CodingKeys: String, CodingKey {
        case kind, title, description, options, questions, inputs, phase
        case requestID = "request_id"
    }

    struct DeclaredInput: Codable, Equatable, Identifiable, Sendable {
        let name: String
        let content: String
        let promptTitle: String?

        enum CodingKeys: String, CodingKey {
            case name, content
            case promptTitle = "prompt_title"
        }

        var id: String { name }
    }

    /// More than one question means answers are submitted per question.
    var isMultiQuestion: Bool {
        (questions?.count ?? 0) >= 2
    }

    /// Declared steps ask for a verdict only when they declare enum outputs:
    /// options are non-empty and this is not the second (text) phase.
    var isVerdictPhase: Bool {
        !options.isEmpty && phase != "input"
    }

    /// Only agent requests have a usable id. Declared waits encode the id as
    /// an empty string, which cannot identify one job's request.
    var usableRequestID: String? {
        guard let requestID, !requestID.isEmpty else { return nil }
        return requestID
    }

    /// Identity used while the matching job has not arrived yet. Agent
    /// requests use their id; declared waits use their complete content.
    var editableIdentityKey: String {
        if let usableRequestID {
            return "id\u{0000}\(usableRequestID)\u{0000}\(phase ?? "")"
        }
        let normalized = WaitingRequest(
            kind: kind,
            title: title,
            description: description,
            options: options,
            questions: questions,
            inputs: inputs,
            phase: phase,
            requestID: nil
        )
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let data = (try? encoder.encode(normalized)) ?? Data()
        return "content\u{0000}\(String(decoding: data, as: UTF8.self))"
    }

    func representsSameEditableRequest(as other: WaitingRequest) -> Bool {
        if usableRequestID != nil || other.usableRequestID != nil {
            return usableRequestID == other.usableRequestID
                && phase == other.phase
        }
        return editableIdentityKey == other.editableIdentityKey
    }
}

/// Turn usage summary (api.md §4.2b): provider-specific numeric token keys
/// plus the optional `cost` object. The cost arrives as
/// `{amount, currency}` (report-protocol-v1 §5.2) — a plain number
/// dictionary would fail the decode, which is why the shape is typed here.
struct TurnUsage: Codable, Equatable, Sendable {
    /// The `cost` object when the agent reported one; nil otherwise.
    let cost: UsageCost?
    /// The remaining numeric keys (input tokens, output tokens, …). Keys
    /// with non-numeric values other than `cost` are skipped, so a newer
    /// server can add fields without breaking the decode.
    let values: [String: Double]

    struct UsageCost: Codable, Equatable, Sendable {
        let amount: Double
        let currency: String
    }

    /// Dynamic keys: token key names are provider-specific, so the decoder
    /// walks whatever the server sent.
    private struct DynamicKey: CodingKey {
        var stringValue: String
        var intValue: Int? { nil }
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: DynamicKey.self)
        var values: [String: Double] = [:]
        var cost: UsageCost?
        for key in container.allKeys {
            if key.stringValue == "cost" {
                cost = try container.decodeIfPresent(UsageCost.self, forKey: key)
            } else {
                values[key.stringValue] = try? container.decodeIfPresent(Double.self, forKey: key) ?? nil
            }
        }
        self.cost = cost
        self.values = values
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: DynamicKey.self)
        try container.encodeIfPresent(cost, forKey: DynamicKey(stringValue: "cost")!)
        for (name, value) in values {
            try container.encode(value, forKey: DynamicKey(stringValue: name)!)
        }
    }
}

/// A turn row, fully serialized (api.md §4.2b / §5). This shape is shared
/// by the turns list, the turn detail and the WebSocket `turn` frames.
struct Turn: Codable, Equatable, Identifiable, Sendable {
    let turnID: String
    let sessionID: String
    let provider: String?
    let agent: String?
    let thoughtLevel: String?
    let model: String?
    let workdir: String
    let status: String
    let stopReason: String?
    let errorCode: String?
    let errorMessage: String?
    let createdAt: String
    let startedAt: String?
    let finishedAt: String?
    /// Null on the wire when the agent reported nothing.
    let usage: TurnUsage?
    let response: String?
    let resumedFrom: String?
    /// `declared` or `agent_question` while a step waits for a human.
    /// Mutable only because the client mirrors the waiting job onto the turn
    /// after job frames (the server composes the same fields for REST reads).
    var waitKind: String?
    var waitingRequest: WaitingRequest?
    /// Total step count (the m in STEP n/m); simple turns are always 1.
    let stepsTotal: Int?
    /// The orchestrated turn's template snapshot name; null for plain turns.
    let templateName: String?

    enum CodingKeys: String, CodingKey {
        case turnID = "turn_id"
        case sessionID = "session_id"
        case provider, agent
        case thoughtLevel = "thought_level"
        case model, workdir, status
        case stopReason = "stop_reason"
        case errorCode = "error_code"
        case errorMessage = "error_message"
        case createdAt = "created_at"
        case startedAt = "started_at"
        case finishedAt = "finished_at"
        case usage, response
        case resumedFrom = "resumed_from"
        case waitKind = "wait_kind"
        case waitingRequest = "waiting_request"
        case stepsTotal = "steps_total"
        case templateName = "template_name"
    }

    var id: String { turnID }

    /// Turns the console treats as active.
    var isActive: Bool { !isTerminal }
    /// Terminal statuses; the exact set matches the web client.
    var isTerminal: Bool {
        ["completed", "failed", "cancelled", "incomplete", "error"].contains(status)
    }
}

/// A job row (api.md §4.2c). The console uses jobs for step headers and to
/// mirror the waiting request onto the turn. Decodable only — the client
/// never sends jobs back to the server.
struct Job: Decodable, Equatable, Identifiable, Sendable {
    let jobID: String
    let turnID: String
    let sessionID: String
    let kind: String
    let stepID: String?
    let iteration: Int?
    let seq: Int?
    let provider: String?
    let agent: String?
    let status: String
    let errorCode: String?
    let errorMessage: String?
    let createdAt: String
    let startedAt: String?
    let finishedAt: String?
    let waitKind: String?
    let waitingRequest: WaitingRequest?
    /// Template step type (agent / human / …); null for legacy rows and
    /// formatter jobs.
    let stepType: String?
    /// The job's largest persisted execution record index (api.md
    /// §4.2c-1); 0 / null when the job has no records. Record writes push a
    /// job frame with a larger value — the client's signal that the job
    /// progressed (and may have written artifacts again).
    let executionRevision: Int?

    enum CodingKeys: String, CodingKey {
        case jobID = "job_id"
        case turnID = "turn_id"
        case sessionID = "session_id"
        case kind
        case stepID = "step_id"
        case iteration, seq, provider, agent, status
        case errorCode = "error_code"
        case errorMessage = "error_message"
        case createdAt = "created_at"
        case startedAt = "started_at"
        case finishedAt = "finished_at"
        case waitKind = "wait_kind"
        case waitingRequest = "waiting_request"
        case stepType = "step_type"
        case executionRevision = "execution_revision"
    }

    /// Custom decoding: old servers omit `execution_revision`; it reads as
    /// nil instead of failing the whole job.
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        jobID = try container.decode(String.self, forKey: .jobID)
        turnID = try container.decode(String.self, forKey: .turnID)
        sessionID = try container.decode(String.self, forKey: .sessionID)
        kind = try container.decode(String.self, forKey: .kind)
        stepID = try container.decodeIfPresent(String.self, forKey: .stepID)
        iteration = try container.decodeIfPresent(Int.self, forKey: .iteration)
        seq = try container.decodeIfPresent(Int.self, forKey: .seq)
        provider = try container.decodeIfPresent(String.self, forKey: .provider)
        agent = try container.decodeIfPresent(String.self, forKey: .agent)
        status = try container.decode(String.self, forKey: .status)
        errorCode = try container.decodeIfPresent(String.self, forKey: .errorCode)
        errorMessage = try container.decodeIfPresent(String.self, forKey: .errorMessage)
        createdAt = try container.decode(String.self, forKey: .createdAt)
        startedAt = try container.decodeIfPresent(String.self, forKey: .startedAt)
        finishedAt = try container.decodeIfPresent(String.self, forKey: .finishedAt)
        waitKind = try container.decodeIfPresent(String.self, forKey: .waitKind)
        waitingRequest = try container.decodeIfPresent(WaitingRequest.self, forKey: .waitingRequest)
        stepType = try container.decodeIfPresent(String.self, forKey: .stepType)
        executionRevision = try container.decodeIfPresent(Int.self, forKey: .executionRevision)
    }

    var id: String { jobID }

    var isWaitingHuman: Bool { status == "waiting_human" }
}

/// A message row (api.md §5); the same shape arrives in `message` frames.
/// Message identity for the UI is the numeric `id` (server-assigned, so
/// duplicate deliveries merge onto one row).
struct MessageItem: Codable, Equatable, Identifiable, Sendable {
    let id: Int
    let turnID: String
    let sessionID: String
    let messageID: String
    /// user / assistant / reasoning / system.
    let role: String
    /// Sub-agent name, or null for the main agent.
    let subagent: String?
    /// podium (published input) / human (typed by a person) / agent.
    let origin: String
    let content: [JSONValue]
    let text: String
    let startedAt: String
    let endedAt: String?
    /// Producing job; null for turn-level and legacy rows.
    let jobID: String?
    /// Agent request this human response answered.
    let requestID: String?

    enum CodingKeys: String, CodingKey {
        case id
        case turnID = "turn_id"
        case sessionID = "session_id"
        case messageID = "message_id"
        case role, subagent, origin, content, text
        case startedAt = "started_at"
        case endedAt = "ended_at"
        case jobID = "job_id"
        case requestID = "request_id"
    }
}

/// One queued publish (api.md §4.2h). `prompt` holds the user's original
/// input blocks verbatim — that is the refill source for editing a queued
/// item.
struct QueueItem: Codable, Equatable, Identifiable, Sendable {
    let queueID: String
    let sessionID: String
    let createdAt: String
    let provider: String?
    let agent: String?
    let thoughtLevel: String?
    let model: String?
    let workdir: String
    let prompt: [PromptBlock]
    let conductorTemplate: QueueTemplate?
    /// Automatic answers selected when this queued publish was created.
    /// Older servers may omit the field; refill treats that as false.
    let autoChooseEnabled: Bool?
    /// Mutable only for the local `prefer` action (the run-now mark); the
    /// server sends the flag in the item snapshot otherwise.
    var preferred: Bool

    struct QueueTemplate: Codable, Equatable, Sendable {
        let name: String
    }

    enum CodingKeys: String, CodingKey {
        case queueID = "queue_id"
        case sessionID = "session_id"
        case createdAt = "created_at"
        case provider, agent
        case thoughtLevel = "thought_level"
        case model, workdir, prompt
        case conductorTemplate = "conductor_template"
        case autoChooseEnabled = "auto_choose_enabled"
        case preferred
    }

    var id: String { queueID }

    /// The plain text of the queued input (joined text blocks; attachments
    /// cannot be turned back into local files, so only text refills).
    var promptText: String {
        prompt.compactMap { $0.textValue }.joined(separator: "\n")
    }
}

/// A session list item (api.md §4.3; the list carries no `queued_count`).
struct SessionItem: Codable, Equatable, Identifiable, Sendable {
    let sessionID: String
    /// Mutable only for the in-place rename the list model applies from a
    /// server-scope `session_title` frame (design §5) — the rename keeps
    /// the row's position and never needs a list refetch.
    var title: String
    let defaultProvider: String?
    let defaultWorkdir: String?
    let createdAt: String
    let updatedAt: String
    /// Snapshot of the in-flight turn, or null.
    let activeTurn: Turn?
    /// Latest turn's status; null when the session has no turns.
    let lastTurnStatus: String?
    /// Latest turn's publish time — the "last input" sort key.
    let lastTurnCreatedAt: String?
    /// True when the active turn has a step waiting for a human.
    let waitingHuman: Bool?
    /// First turn's template name; null for plain sessions.
    let firstTemplateName: String?

    enum CodingKeys: String, CodingKey {
        case sessionID = "session_id"
        case title
        case defaultProvider = "default_provider"
        case defaultWorkdir = "default_workdir"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case activeTurn = "active_turn"
        case lastTurnStatus = "last_turn_status"
        case lastTurnCreatedAt = "last_turn_created_at"
        case waitingHuman = "waiting_human"
        case firstTemplateName = "first_template_name"
    }

    var id: String { sessionID }

    /// Session detail adds the queue depth; the client reads it from the
    /// detail response or the queue query, never from list items.
    struct Detail: Codable, Equatable, Sendable {
        let sessionID: String
        let queuedCount: Int

        enum CodingKeys: String, CodingKey {
            case sessionID = "session_id"
            case queuedCount = "queued_count"
        }
    }
}

/// One template artifact of a turn (api.md §4.2c). The list endpoint and
/// the single-artifact endpoint return the same shape; `content` is the
/// stored text (structured artifacts store their JSON serialization).
struct ArtifactItem: Decodable, Equatable, Identifiable, Sendable {
    let turnID: String
    let sessionID: String
    let name: String
    let jobID: String
    /// True when the engine formatted the raw output into `format`.
    let formatted: Bool
    let format: JSONValue?
    let updateMode: String
    let consume: String
    /// Fresh identifier written every time the same name is updated.
    let version: String
    let content: String?
    let createdAt: String
    /// Set on artifacts carried over from an earlier resumed turn.
    let sourceTurnID: String?

    enum CodingKeys: String, CodingKey {
        case turnID = "turn_id"
        case sessionID = "session_id"
        case name
        case jobID = "job_id"
        case formatted, format
        case updateMode = "update_mode"
        case consume, version, content
        case createdAt = "created_at"
        case sourceTurnID = "source_turn_id"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        turnID = try container.decode(String.self, forKey: .turnID)
        sessionID = try container.decode(String.self, forKey: .sessionID)
        name = try container.decode(String.self, forKey: .name)
        jobID = try container.decode(String.self, forKey: .jobID)
        formatted = try container.decode(Bool.self, forKey: .formatted)
        format = try container.decodeIfPresent(JSONValue.self, forKey: .format)
        updateMode = try container.decode(String.self, forKey: .updateMode)
        consume = try container.decode(String.self, forKey: .consume)
        if let storedVersion = try? container.decode(String.self, forKey: .version) {
            version = storedVersion
        } else {
            version = String(try container.decode(Int.self, forKey: .version))
        }
        content = try container.decodeIfPresent(String.self, forKey: .content)
        createdAt = try container.decode(String.self, forKey: .createdAt)
        sourceTurnID = try container.decodeIfPresent(String.self, forKey: .sourceTurnID)
    }

    var id: String { "\(turnID)/\(name)" }

    /// The preview text; nil when the artifact carries no readable value.
    var previewText: String? {
        guard let content, !content.isEmpty else { return nil }
        return content
    }

    /// True when the artifact carries markdown the preview renders as rich
    /// text (the format declaration or the formatter's default).
    var rendersAsMarkdown: Bool {
        if formatted { return true }
        switch format {
        case .string(let kind):
            return kind == "markdown"
        case .object(let object):
            if case .string(let kind) = object["type"] { return kind == "markdown" }
            return false
        default:
            return false
        }
    }
}

/// One saved routing result for a template step.
struct TransitionRecord: Decodable, Equatable, Identifiable, Sendable {
    let id: Int
    let fromJobID: String
    let stepID: String
    let matched: Int?
    let detail: JSONValue?
    let nextStepID: String?
    let createdAt: String

    enum CodingKeys: String, CodingKey {
        case id
        case fromJobID = "from_job_id"
        case stepID = "step_id"
        case matched, detail
        case nextStepID = "next_step_id"
        case createdAt = "created_at"
    }
}

/// `GET /api/last-selected` (api.md §4.7). Every field is null when the
/// server has never recorded a session creation.
struct LastSelected: Codable, Equatable, Sendable {
    let provider: String?
    let agent: String?
    let thoughtLevel: String?
    let model: String?
    let template: String?
    let updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case provider, agent
        case thoughtLevel = "thought_level"
        case model, template
        case updatedAt = "updated_at"
    }
}

/// A template list entry. Only the fields the pickers need are decoded; the
/// template DSL body stays server-side.
struct TemplateSummary: Codable, Equatable, Identifiable, Sendable {
    let name: String

    var id: String { name }
}

/// One skill in a provider's metadata `skills` list (api.md §6). The input
/// box's `/` candidates are built from these entries — never from the
/// settings-managed `GET /api/skills` registry (design §6.2).
struct ProviderSkill: Codable, Equatable, Identifiable, Sendable {
    let id: String
    let name: String
    let description: String
    let source: String
}

/// Provider metadata entry — the subset the composer pickers consume
/// (api.md §6). Failed providers carry `ok = false` and no option lists.
struct ProviderMetadata: Codable, Equatable, Identifiable, Sendable {
    struct AgentEntry: Codable, Equatable, Identifiable, Sendable {
        let id: String
        let name: String
        let kind: String
        let isDefault: Bool?

        enum CodingKeys: String, CodingKey {
            case id, name, kind
            case isDefault = "default"
        }
    }

    struct ThoughtLevelEntry: Codable, Equatable, Identifiable, Sendable {
        let value: String
        let name: String
        let isDefault: Bool?

        enum CodingKeys: String, CodingKey {
            case value, name
            case isDefault = "default"
        }

        var id: String { value }
    }

    struct ModelEntry: Codable, Equatable, Identifiable, Sendable {
        let id: String
        let name: String
        let isDefault: Bool?

        enum CodingKeys: String, CodingKey {
            case id, name
            case isDefault = "default"
        }
    }

    let provider: String
    let ok: Bool
    let agents: [AgentEntry]?
    let thoughtLevels: [ThoughtLevelEntry]?
    let models: [ModelEntry]?
    let skills: [ProviderSkill]?

    enum CodingKeys: String, CodingKey {
        case provider, ok, agents, models, skills
        case thoughtLevels = "thought_levels"
    }

    var id: String { provider }

    /// Agents usable as the turn's primary agent (kind == "primary"), the
    /// same set the web picker offers.
    var primaryAgents: [AgentEntry] {
        (agents ?? []).filter { $0.kind == "primary" }
    }

    var defaultPrimaryAgent: AgentEntry? {
        primaryAgents.first { $0.isDefault == true }
    }

    var automaticPrimaryAgent: AgentEntry? {
        primaryAgents.first {
            $0.id.caseInsensitiveCompare("auto") == .orderedSame
                || $0.name.caseInsensitiveCompare("auto") == .orderedSame
        }
    }

    var defaultThoughtLevel: ThoughtLevelEntry? {
        thoughtLevels?.first { $0.isDefault == true }
    }

    var defaultModel: ModelEntry? {
        models?.first { $0.isDefault == true }
    }
}

/// Full metadata envelope (api.md §6, `GET /api/providers/metadata`).
/// `collecting` names providers queued for a forced background re-collect;
/// `generatedAt` is the newest collected time across providers.
struct ProvidersMetadataResponse: Codable, Equatable, Sendable {
    let providers: [ProviderMetadata]
    let generatedAt: String?
    let collecting: [String]?

    enum CodingKeys: String, CodingKey {
        case providers
        case generatedAt = "generated_at"
        case collecting
    }
}

/// Lightweight provider rows from `GET /api/providers`. The desktop Web
/// settings page reads this endpoint beside the metadata envelope because
/// each row owns its collection time.
struct ProviderListResponse: Codable, Equatable, Sendable {
    struct Item: Codable, Equatable, Sendable {
        let provider: String
        let ok: Bool
        let collectedAt: String?

        enum CodingKeys: String, CodingKey {
            case provider, ok
            case collectedAt = "collected_at"
        }
    }

    let items: [Item]
}

/// Server-level directory listing (api.md §13.5): single level, directories
/// only. Feeds the new-session workdir completion.
struct FSDirectoryResponse: Codable, Equatable, Sendable {
    struct Entry: Codable, Equatable, Identifiable, Sendable {
        let name: String
        let type: String

        var id: String { name }
    }

    /// Absolute path as the server normalized it.
    let path: String
    let parent: String?
    let entries: [Entry]
    let truncated: Bool
}
