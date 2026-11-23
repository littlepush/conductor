import Foundation

/// One attachment in a draft. Three shapes:
/// - picked, not yet uploaded: `localFileName` set, `uploadedURI` nil;
/// - uploaded: both set (the server `uri` + original `name` from the upload
///   response go into the `resource_link` block);
/// - refilled from a queued item: only `uploadedURI` set (the file already
///   lives in the session's upload directory on the server; there is no
///   local copy).
struct DraftAttachment: Codable, Equatable, Identifiable, Sendable {
    var id: UUID = UUID()
    var name: String
    var size: Int
    var localFileName: String?
    var uploadedURI: String?

    var isUploaded: Bool { uploadedURI != nil }
    /// True while bytes are still on their way to the server.
    var isPendingUpload: Bool { localFileName != nil && uploadedURI == nil }
}

/// Per-draft state: text, the five selectors and unsent attachments
/// (design §4.1 `draft[serverID, sessionID]`). Blank drafts (a new session
/// not yet created) use the fixed key `DraftStore.blankKey` and also carry
/// the workdir. `cursor` is the text cursor as a UTF-16 offset — saved so
/// switching sessions or restarting the app restores the caret position.
struct Draft: Codable, Equatable, Sendable {
    var text: String = ""
    var workdir: String = ""
    var template: String?
    var provider: String?
    var agent: String?
    var thoughtLevel: String?
    var model: String?
    var autoChooseEnabled: Bool = false
    var attachments: [DraftAttachment] = []
    var cursor: Int?

    var hasText: Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// Sendable content: text or at least one uploaded attachment (the
    /// design's "有文本或已完成上传的附件").
    var hasSendableContent: Bool {
        hasText || attachments.contains { $0.isUploaded }
    }

    /// True while any attachment is still uploading — send stays locked.
    var isUploading: Bool {
        attachments.contains { $0.isPendingUpload }
    }

    /// Five selectors all empty (the refill-once gate, api.md §4.7).
    var areSelectorsEmpty: Bool {
        template == nil && provider == nil && agent == nil && thoughtLevel == nil && model == nil
    }
}

/// The composer's action state (design §3.4 table + web `sendLogic`).
/// One slot for the primary button; STOP and INTERRUPT are separate buttons.
enum PrimaryAction: Equatable {
    /// Nothing to send and nothing running.
    case disabled
    /// Idle with content: send a new turn.
    case send
    /// Turn running without content: cancel it.
    case stop
    /// Turn running with content: publish into the queue.
    case queue
    /// Declared text wait has taken the input area over: submit the answer.
    case submit
}

struct InputState: Equatable {
    let primary: PrimaryAction
    /// Independent STOP button shown next to QUEUE.
    let showStop: Bool
    /// INTERRUPT button shown next to SUBMIT (cancels the waiting turn).
    let showInterrupt: Bool
    /// A verdict / agent question waits: the human-request entry is shown
    /// (banner; iPhone pushes the answer page from it). The composer's own
    /// actions keep following the running-turn rules in this state.
    let humanEntryWaiting: Bool
    /// A declared text wait took the input over: the normal draft is frozen
    /// and attachments hidden; the text field carries the answer.
    let takeOver: Bool

    /// Computes the state from the active turn, the waiting request and the
    /// composer's content. The exact matrix (design §3.4):
    /// - declared text wait (phase `input`, or no options) → SUBMIT +
    ///   INTERRUPT with the draft frozen;
    /// - declared verdict wait or agent question → human entry; the running
    ///   rules continue for the composer itself;
    /// - otherwise running turn → QUEUE/STOP by content;
    /// - otherwise → SEND/disabled.
    static func compute(
        activeTurn: Turn?,
        waiting: WaitingRequest?,
        hasSendableContent: Bool
    ) -> InputState {
        if let request = waiting, activeTurn != nil {
            let declaredTextWait = activeTurn?.waitKind == "declared"
                && (request.phase == "input" || request.options.isEmpty)
            if declaredTextWait {
                return InputState(
                    primary: hasSendableContent ? .submit : .disabled,
                    showStop: false,
                    showInterrupt: true,
                    humanEntryWaiting: false,
                    takeOver: true
                )
            }
            // Verdict or agent question: entry stays; composer follows the
            // running rules so the user can queue the next input meanwhile.
            let running = InputState.compute(
                activeTurn: activeTurn, waiting: nil, hasSendableContent: hasSendableContent
            )
            return InputState(
                primary: running.primary,
                showStop: running.showStop,
                showInterrupt: false,
                humanEntryWaiting: true,
                takeOver: false
            )
        }
        if activeTurn != nil {
            return InputState(
                primary: hasSendableContent ? .queue : .stop,
                // The separate STOP rides beside QUEUE only; without content
                // the primary slot itself is STOP.
                showStop: hasSendableContent,
                showInterrupt: false,
                humanEntryWaiting: false,
                takeOver: false
            )
        }
        return InputState(
            primary: hasSendableContent ? .send : .disabled,
            showStop: false,
            showInterrupt: false,
            humanEntryWaiting: false,
            takeOver: false
        )
    }
}

/// Builds the publish body from a draft (api.md §4.1/§4.2/§6.3). Rules from
/// the design and the web composer:
/// - `resource_link` blocks first, then the text block;
/// - template mode omits provider / agent / thought level / model — the
///   values stay in the draft but do not ride on this request;
/// - `auto_choose_enabled` rides only with a template;
/// - new sessions require a workdir (creation endpoint), existing sessions
///   never resend it.
enum PublishBodyBuilder {
    enum BuildError: LocalizedError, Equatable {
        case emptyContent
        case missingWorkdir
        case missingProvider
        case pendingUpload(String)

        var errorDescription: String? {
            switch self {
            case .emptyContent:
                return "There is nothing to send yet."
            case .missingWorkdir:
                return "Pick a working directory before sending."
            case .missingProvider:
                return "Pick a provider or a template before sending."
            case .pendingUpload(let name):
                return "\(name) is still uploading. Wait for it or cancel it."
            }
        }
    }

    /// Builds the body for appending a turn to an existing session.
    static func buildForExistingSession(_ draft: Draft) throws -> PublishModels.TurnPublishBody {
        try build(draft: draft, isNewSession: false)
    }

    /// Builds the body for creating a session with its first turn.
    static func buildForNewSession(_ draft: Draft) throws -> PublishModels.TurnPublishBody {
        try build(draft: draft, isNewSession: true)
    }

    private static func build(draft: Draft, isNewSession: Bool) throws -> PublishModels.TurnPublishBody {
        // The sendable check trims, the content does not: the text rides on
        // the request verbatim (design §6.2 — a picked `/name ` command
        // keeps its trailing space on send and queue alike).
        let sendableText = draft.text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard sendableText.isEmpty == false || draft.hasSendableContent else {
            throw BuildError.emptyContent
        }
        guard !draft.isUploading else {
            let pending = draft.attachments.first { $0.isPendingUpload }
            throw BuildError.pendingUpload(pending?.name ?? "An attachment")
        }
        if isNewSession {
            guard !draft.workdir.trimmingCharacters(in: .whitespaces).isEmpty else {
                throw BuildError.missingWorkdir
            }
            // A creation without a template has no session defaults to fall
            // back on, so the provider must be picked up front.
            if draft.template == nil, draft.provider?.isEmpty != false {
                throw BuildError.missingProvider
            }
        }
        var blocks: [PromptBlock] = draft.attachments.compactMap { attachment in
            guard let uri = attachment.uploadedURI else { return nil }
            return .resourceLink(uri: uri, name: attachment.name)
        }
        if !sendableText.isEmpty {
            blocks.append(.text(draft.text))
        }
        var body = PublishModels.TurnPublishBody()
        body.prompt = blocks
        if isNewSession {
            body.workdir = draft.workdir.trimmingCharacters(in: .whitespaces)
        }
        if let template = draft.template {
            body.conductorTemplate = template
            body.autoChooseEnabled = draft.autoChooseEnabled
        } else {
            body.provider = draft.provider
            body.agent = draft.agent
            body.thoughtLevel = draft.thoughtLevel
            body.model = draft.model
        }
        return body
    }

    /// Restores a draft's text and attachments from a queued item's prompt
    /// blocks (the documented edit path: withdraw → refill → edit → publish
    /// again). Attachments keep their server uri — republishing references
    /// the same uploaded files without re-uploading.
    static func refillDraft(from item: QueueItem) -> Draft {
        var draft = Draft()
        var textParts: [String] = []
        for block in item.prompt {
            switch block {
            case .text(let text):
                textParts.append(text)
            case .resourceLink(let uri, let name):
                let fileName = name ?? (uri as NSString).lastPathComponent
                draft.attachments.append(DraftAttachment(
                    id: UUID(),
                    name: fileName,
                    size: 0,
                    localFileName: nil,
                    uploadedURI: uri
                ))
            }
        }
        draft.text = textParts.joined(separator: "\n")
        draft.workdir = item.workdir
        draft.template = item.conductorTemplate?.name
        draft.provider = item.provider
        draft.agent = item.agent
        draft.thoughtLevel = item.thoughtLevel
        draft.model = item.model
        return draft
    }

    // MARK: - Timeout resolution helpers

    /// The comparable content signature of what a publish carries: the
    /// prompt blocks in order (text plus the attachments' uploaded uris).
    /// The timeout resolution uses it to recognize the request it sent when
    /// the queue holds it (design §5 — the send was accepted, not lost).
    static func queueSignature(forBody body: PublishModels.TurnPublishBody) -> String {
        var parts: [String] = []
        if let prompt = body.prompt {
            for block in prompt {
                parts.append(signaturePart(of: block))
            }
        } else if let text = body.text, !text.isEmpty {
            parts.append("t:\(text)")
        }
        return parts.joined(separator: "\n")
    }

    /// The same signature for a queue item's stored prompt.
    static func queueSignature(forItem item: QueueItem) -> String {
        item.prompt.map { signaturePart(of: $0) }.joined(separator: "\n")
    }

    /// The single-line summary podium stores on the turn row: the first
    /// non-empty text block's first line, cut at 60 characters with an
    /// ellipsis (podium `textutil.prompt_summary`; api.md §4.2b
    /// `prompt_summary`). The publish-timeout resolution compares a new
    /// turn's summary with what its request carried, so a turn another
    /// client created never counts as this request's acceptance.
    static func promptSummary(forBody body: PublishModels.TurnPublishBody) -> String? {
        let firstText: String?
        if let prompt = body.prompt, !prompt.isEmpty {
            firstText = prompt.compactMap { block in
                if case .text(let value) = block { return value }
                return nil
            }
            .first { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        } else if let text = body.text, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            firstText = text
        } else {
            firstText = nil
        }
        guard let text = firstText else { return nil }
        let firstLine = text
            .components(separatedBy: .newlines)
            .first?
            .trimmingCharacters(in: .whitespaces) ?? ""
        guard !firstLine.isEmpty else { return nil }
        guard firstLine.count > 60 else { return firstLine }
        return firstLine.prefix(59) + "…"
    }

    private static func signaturePart(of block: PromptBlock) -> String {
        switch block {
        case .text(let text):
            return "t:\(text)"
        case .resourceLink(let uri, _):
            return "u:\(uri)"
        }
    }
}
