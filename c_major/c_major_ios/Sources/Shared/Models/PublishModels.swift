import Foundation

/// Request and response bodies for publishing turns, answering humans and
/// uploading attachments. Shapes follow api.md §4.1, §4.2, §4.2d–h, §5 and
/// §15.
enum PublishModels {
    /// The publish body shared by `POST /api/sessions` (creation, workdir and
    /// provider required there) and `POST /api/sessions/{sid}/turns` (all
    /// fields optional, server falls back to session defaults).
    ///
    /// Template mode omits `provider` and `model`: the values stay in the
    /// draft but are not sent with this request (the template steps carry
    /// them). `text` and `prompt` are mutually exclusive on the wire — the
    /// builder always emits `prompt` when attachments exist.
    struct TurnPublishBody: Codable, Equatable, Sendable {
        var provider: String?
        var workdir: String?
        var agent: String?
        var thoughtLevel: String?
        var model: String?
        var conductorTemplate: String?
        var autoChooseEnabled: Bool?
        var text: String?
        var prompt: [PromptBlock]?

        enum CodingKeys: String, CodingKey {
            case provider, workdir, agent
            case thoughtLevel = "thought_level"
            case model
            case conductorTemplate = "conductor_template"
            case autoChooseEnabled = "auto_choose_enabled"
            case text, prompt
        }

        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            // Only non-nil values go out: the server treats absent fields as
            // "fall back to defaults", and a template-mode request must not
            // carry provider/model at all.
            try container.encodeIfPresent(provider, forKey: .provider)
            try container.encodeIfPresent(workdir, forKey: .workdir)
            try container.encodeIfPresent(agent, forKey: .agent)
            try container.encodeIfPresent(thoughtLevel, forKey: .thoughtLevel)
            try container.encodeIfPresent(model, forKey: .model)
            try container.encodeIfPresent(conductorTemplate, forKey: .conductorTemplate)
            try container.encodeIfPresent(autoChooseEnabled, forKey: .autoChooseEnabled)
            try container.encodeIfPresent(text, forKey: .text)
            try container.encodeIfPresent(prompt, forKey: .prompt)
        }

        init(
            provider: String? = nil,
            workdir: String? = nil,
            agent: String? = nil,
            thoughtLevel: String? = nil,
            model: String? = nil,
            conductorTemplate: String? = nil,
            autoChooseEnabled: Bool? = nil,
            text: String? = nil,
            prompt: [PromptBlock]? = nil
        ) {
            self.provider = provider
            self.workdir = workdir
            self.agent = agent
            self.thoughtLevel = thoughtLevel
            self.model = model
            self.conductorTemplate = conductorTemplate
            self.autoChooseEnabled = autoChooseEnabled
            self.text = text
            self.prompt = prompt
        }
    }

    /// The dual-shape publish response (api.md §4.2): `202` with a turn for a
    /// direct start, or `202` with `status: "queued"` plus a queue id when
    /// the session is busy.
    struct PublishResponse: Codable, Equatable, Sendable {
        let sessionID: String?
        let turnID: String?
        let status: String?
        let queueID: String?
        let preemptingTurnID: String?

        enum CodingKeys: String, CodingKey {
            case sessionID = "session_id"
            case turnID = "turn_id"
            case status
            case queueID = "queue_id"
            case preemptingTurnID = "preempting_turn_id"
        }

        var isQueued: Bool { status == "queued" }
        var isPreempting: Bool { status == "preempting" }
        var isFailed: Bool { status == "failed" }
    }

    /// `POST …/turns/{tid}/cancel` response (api.md §5).
    struct CancelResponse: Codable, Equatable, Sendable {
        let turnID: String
        let cancelVia: String

        enum CodingKeys: String, CodingKey {
            case turnID = "turn_id"
            case cancelVia = "cancel_via"
        }
    }

    /// Answer bodies for `POST …/turns/{tid}/human-input`, selected by the
    /// waiting request's kind and phase (api.md §4.2d/§4.2f/§5). Exactly one
    /// case is sent; the encoder emits only that case's fields.
    enum HumanInputBody: Equatable, Sendable, Encodable {
        /// Declared step with enum outputs: `{verdict}`.
        case verdict(String)
        /// Declared step without a contract, or the second phase of a
        /// two-phase step: `{text}`.
        case text(String)
        /// Single-question agent request: `{choice}` or `{choice, text}`.
        /// `choice` is a string, or an array for multi-select questions.
        case agentChoice(choice: AgentChoiceValue, text: String?)
        /// Agent free-text answer (question kind only): `{text}`.
        case agentText(String)
        /// Multi-question answers: `{answers: [{choice?, text?}, …]}` — one
        /// entry per question, same order, each with at least one field.
        case agentAnswers([AgentAnswer])
        /// Decline a question-type agent request: `{decline: true}` —
        /// "continue with the recommended answer", not a cancel.
        case decline

        enum AgentChoiceValue: Equatable, Sendable {
            case single(String)
            case multiple([String])
        }

        struct AgentAnswer: Equatable, Sendable {
            var choice: AgentChoiceValue?
            var text: String?
        }

        private enum CodingKeys: String, CodingKey {
            case verdict, text, choice, answers, decline
        }

        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            switch self {
            case .verdict(let value):
                try container.encode(value, forKey: .verdict)
            case .text(let value), .agentText(let value):
                try container.encode(value, forKey: .text)
            case .agentChoice(let choice, let text):
                switch choice {
                case .single(let value):
                    try container.encode(value, forKey: .choice)
                case .multiple(let values):
                    try container.encode(values, forKey: .choice)
                }
                try container.encodeIfPresent(text, forKey: .text)
            case .agentAnswers(let answers):
                var answersContainer = container.nestedUnkeyedContainer(forKey: .answers)
                for answer in answers {
                    var entry = answersContainer.nestedContainer(keyedBy: CodingKeys.self)
                    switch answer.choice {
                    case .single(let value)?:
                        try entry.encode(value, forKey: .choice)
                    case .multiple(let values)?:
                        try entry.encode(values, forKey: .choice)
                    case nil:
                        break
                    }
                    try entry.encodeIfPresent(answer.text, forKey: .text)
                }
            case .decline:
                try container.encode(true, forKey: .decline)
            }
        }
    }

    /// `POST …/human-input` response: declared steps finish the job,
    /// agent answers resume it, and a two-phase choice may switch to the
    /// input phase.
    struct HumanInputResponse: Codable, Equatable, Sendable {
        let jobID: String?
        let status: String

        enum CodingKeys: String, CodingKey {
            case jobID = "job_id"
            case status
        }
    }

    /// `POST /api/uploads` response (api.md §15). `uri` is the block's data
    /// source and `name` the original file name; both go into the draft.
    struct UploadResponse: Codable, Equatable, Sendable {
        struct Item: Codable, Equatable, Sendable {
            let name: String
            let size: Int
            let uri: String
        }

        let items: [Item]
    }
}
