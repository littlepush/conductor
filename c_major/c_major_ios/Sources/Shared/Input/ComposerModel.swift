import Combine
import Foundation

/// Drives one input area: the draft for its (server, session) pair, the
/// attachment uploads, the declared-text takeover and the send actions.
/// All business rules live here; the Phone and Pad views only present it.
///
/// Draft persistence: every change is saved through `DraftStore` (debounced
/// for typing), so switching sessions, short network drops and backgrounding
/// never lose the draft (design §3.6).
@MainActor
final class ComposerModel: ObservableObject {
    let server: ServerConnection
    let sessionKey: String
    /// The connection's credential — uploads send the same header as the
    /// console's requests.
    private let credential: PodiumCredential
    private let draftStore: DraftStore
    private let uploader: AttachmentUploader
    /// The console this composer publishes into; nil only in tests that
    /// exercise draft handling alone.
    weak var console: SessionConsoleModel?
    /// The input action and prompt depend on the console's active turn and
    /// waiting request, so console updates must refresh composer views too.
    private var consoleSubscription: AnyCancellable?

    /// The live draft. Persisted on every mutation (debounced).
    @Published var draft: Draft {
        didSet { schedulePersist() }
    }
    /// The normal draft while a declared text wait has taken the input over.

    @Published private(set) var frozenDraft: Draft?
    /// The answer text in takeover mode.
    @Published var answerText: String = ""
    /// Identifies the wait that owns `answerText`. A new job or phase gets a
    /// blank answer even when it arrives without an intermediate idle frame.
    private var answerContext: SessionConsoleModel.WaitingContext?
    /// True while the keyboard's input method is composing (marked text, for
    /// example a pinyin preview): the candidate panel stays closed so an
    /// in-flight composition never opens it.
    @Published private(set) var isComposing = false
    /// The token start the candidate panel was explicitly dismissed for;
    /// the panel stays closed for that token until the caret moves to a
    /// different one or the token disappears.
    @Published private(set) var dismissedTokenStart: Int?
    /// Attachment-local failure (upload error) shown under the row.
    @Published private(set) var uploadError: String?
    /// True while a send or a takeover submit is in flight — one request
    /// per click, retries only after it settles.
    @Published private(set) var isSending = false
    /// Ids of attachments currently uploading (progress from the uploader).
    @Published private(set) var uploadingIDs: Set<UUID> = []

    private var persistTask: Task<Void, Never>?
    private var uploadTasks: [UUID: Task<Void, Never>] = [:]
    /// Successful queue withdrawals may arrive while the input method still
    /// has marked text. Every refill waits in order until composition ends.
    private var pendingRefills: [QueueItem] = []
    /// The REST session for picker loads (tests route it through a mock).
    private let networkSession: URLSession

    /// Picker data for the five selectors, loaded on first menu open.
    @Published private(set) var templates: [TemplateSummary] = []
    @Published private(set) var providers: [ProviderMetadata] = []
    private var pickersLoaded = false
    /// Once a turn has initialized the selectors, or the user has changed
    /// one, a later history response must not replace that decision.
    private var initialSelectorsResolved = false

    /// Loads the template list and the provider metadata once. A failed
    /// load leaves the flag unset, so the next open retries both requests;
    /// the menus keep whatever they had.
    func loadPickersIfNeeded() async {
        guard !pickersLoaded else { return }
        if SettingsVisualFixture.isEnabled {
            templates = [TemplateSummary(name: "dev-pipeline")]
            providers = Self.visualFixtureProviders
            pickersLoaded = true
            return
        }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let repository = SessionRepository(client: PodiumClient(
            baseURL: base, auth: credential, timeout: 10, session: networkSession
        ))
        async let templatesTask = repository.templates()
        async let providersTask = repository.providersMetadata().providers
        do {
            let templates = try await templatesTask
            let providers = try await providersTask
            self.templates = templates
            self.providers = providers
            pickersLoaded = true
        } catch {
            // Nothing to mark: the next menu open tries again.
        }
    }

    private static let visualFixtureProviders: [ProviderMetadata] = [
        ProviderMetadata(
            provider: "opencode",
            ok: true,
            agents: [
                ProviderMetadata.AgentEntry(id: "build", name: "build", kind: "primary", isDefault: false),
                ProviderMetadata.AgentEntry(id: "review", name: "review", kind: "primary", isDefault: false),
            ],
            thoughtLevels: [
                ProviderMetadata.ThoughtLevelEntry(value: "medium", name: "medium", isDefault: false),
                ProviderMetadata.ThoughtLevelEntry(value: "high", name: "high", isDefault: false),
                ProviderMetadata.ThoughtLevelEntry(value: "xhigh", name: "xhigh", isDefault: false),
            ],
            models: [
                ProviderMetadata.ModelEntry(id: "m_1", name: "m_1", isDefault: false),
                ProviderMetadata.ModelEntry(id: "m_2", name: "m_2", isDefault: false),
            ],
            skills: []
        ),
        ProviderMetadata(
            provider: "claude",
            ok: true,
            agents: [],
            thoughtLevels: [],
            models: [],
            skills: []
        ),
    ]

    /// The provider entry for the currently selected provider.
    var selectedProvider: ProviderMetadata? {
        draft.provider.flatMap { name in providers.first { $0.provider == name } }
    }

    /// Changes the provider and applies that provider's declared defaults,
    /// matching the desktop composer. Choosing the current provider again
    /// keeps the user's dependent selections unchanged.
    func selectProvider(_ provider: String?) {
        initialSelectorsResolved = true
        guard draft.provider != provider else { return }
        let metadata = provider.flatMap { selected in
            providers.first { $0.provider == selected }
        }
        var updated = draft
        updated.provider = provider
        updated.agent = metadata?.defaultPrimaryAgent?.id
        updated.thoughtLevel = metadata?.defaultThoughtLevel?.value
        updated.model = metadata?.defaultModel?.id
        draft = updated
    }

    /// Returns the provider-supplied display name while drafts keep the raw
    /// value required by the publish API. Unknown values remain readable.
    func selectorLabel(_ field: SelectorField, value: String?) -> String? {
        if field == .agent, value == nil {
            if SettingsVisualFixture.isEnabled {
                return "None"
            }
            return selectedProvider?.automaticPrimaryAgent?.name ?? "auto"
        }
        guard let value else { return nil }
        switch field {
        case .template, .provider:
            return value
        case .agent:
            return selectedProvider?.primaryAgents.first { $0.id == value }?.name ?? value
        case .thought:
            return selectedProvider?.thoughtLevels?.first { $0.value == value }?.name ?? value
        case .model:
            return selectedProvider?.models?.first { $0.id == value }?.name ?? value
        }
    }

    /// Returns the value that the Agent menu should mark as selected. The
    /// provider's automatic entry is visual only when the draft is empty;
    /// publishing still omits the Agent parameter in that state.
    func selectorSelectionValue(_ field: SelectorField, value: String?) -> String? {
        guard field == .agent, value == nil else { return value }
        return selectedProvider?.automaticPrimaryAgent?.id
    }

    /// Changes the template. Automatic answers belong to one template
    /// selection and always return to off when that selection changes.
    func selectTemplate(_ template: String?) {
        initialSelectorsResolved = true
        guard draft.template != template else { return }
        var updated = draft
        updated.template = template
        updated.autoChooseEnabled = false
        draft = updated
    }

    func selectAgent(_ agent: String?) {
        initialSelectorsResolved = true
        draft.agent = agent
    }

    func selectThoughtLevel(_ thoughtLevel: String?) {
        initialSelectorsResolved = true
        draft.thoughtLevel = thoughtLevel
    }

    func selectModel(_ model: String?) {
        initialSelectorsResolved = true
        draft.model = model
    }

    /// Initializes an existing session from its newest turn when no local
    /// selector has been saved or changed. A resolved empty selection is
    /// preserved, so a delayed history response cannot undo a user choice.
    func restoreSelectorsIfNeeded(from turn: Turn?) {
        guard !initialSelectorsResolved, let turn else { return }
        initialSelectorsResolved = true
        guard draft.areSelectorsEmpty else { return }
        var updated = draft
        updated.template = turn.templateName
        updated.provider = turn.provider
        updated.agent = turn.agent
        updated.thoughtLevel = turn.thoughtLevel
        updated.model = turn.model
        updated.autoChooseEnabled = false
        if updated != draft {
            draft = updated
        }
    }

    /// Selector disable rules (the web composer's): a selected template
    /// locks the other four selectors, while the TEMPLATE menu itself stays
    /// usable so the selection can change or clear to None; without a
    /// template the agent, thought and model menus need a provider for
    /// their options.
    func isSelectorDisabled(_ field: SelectorField) -> Bool {
        if field == .template { return false }
        if draft.template != nil { return true }
        switch field {
        case .template, .provider:
            return false
        case .agent, .thought, .model:
            return draft.provider == nil
        }
    }

    enum SelectorField {
        case template, provider, agent, thought, model

        var belongsToManualOptions: Bool {
            self != .template
        }
    }

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        sessionKey: String,
        draftStore: DraftStore,
        uploader: AttachmentUploader,
        console: SessionConsoleModel?,
        networkSession: URLSession = .shared
    ) {
        self.server = server
        self.credential = credential
        self.sessionKey = sessionKey
        self.draftStore = draftStore
        self.uploader = uploader
        self.console = console
        self.networkSession = networkSession
        if SettingsVisualFixture.usesRunningSessionData || SettingsVisualFixture.usesQueueDeckData {
            self.draft = Draft(
                text: ProcessInfo.processInfo.arguments.contains(
                    SettingsVisualFixture.queueDeckLongDraftArgument
                ) ? "A long draft stays inside the composer while the queue is visible. "
                    + "The editor should grow as text wraps across several lines, "
                    + "and the message list should give it room above the keyboard. "
                    + "Keep writing here to check that the queue and input never overlap. "
                    + "The last lines stay reachable by scrolling inside the editor."
                    : SettingsVisualFixture.usesQueueDeckData
                        ? "" : "双写期间出问题怎么回退",
                workdir: "~/projects/conductor",
                template: "dev-pipeline",
                provider: "conductor",
                agent: nil,
                thoughtLevel: nil,
                model: nil,
                autoChooseEnabled: false
            )
        } else {
            self.draft = draftStore.draft(serverID: server.id, sessionKey: sessionKey)
        }
        self.consoleSubscription = console?.objectWillChange.sink { [weak self] _ in
            self?.objectWillChange.send()
        }
    }

    deinit {
        persistTask?.cancel()
        for task in uploadTasks.values {
            task.cancel()
        }
    }

    // MARK: - Draft persistence

    private func schedulePersist() {
        persistTask?.cancel()
        persistTask = Task { [weak self] in
            // Coalesce keystrokes: one write per pause, not per character.
            try? await Task.sleep(nanoseconds: 250_000_000)
            guard !Task.isCancelled, let self else { return }
            try? self.draftStore.save(
                serverID: self.server.id, sessionKey: self.sessionKey, self.draft
            )
        }
    }

    /// Saves immediately (called when leaving the screen or sending).
    func persistNow() {
        persistTask?.cancel()
        try? draftStore.save(serverID: server.id, sessionKey: sessionKey, draft)
    }

    // MARK: - Input state

    /// The action state for the input area, from the console's turn status
    /// and this draft's content.
    var inputState: InputState {
        let waiting = console?.waiting
        return InputState.compute(
            activeTurn: console?.activeTurn,
            waiting: waiting?.request,
            hasSendableContent: frozenDraft == nil
                ? draft.hasSendableContent
                : !answerText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        )
    }

    /// The takeover answer needs text; the sendable-content check above
    /// covers it through `answerText`.
    var isTakeOver: Bool { inputState.takeOver }

    // MARK: - Attachments

    func reportAttachmentImportFailure(_ message: String) {
        uploadError = message
    }

    /// Adds picked bytes as a new attachment and starts its upload. A
    /// failing upload keeps the item and records the reason; the user can
    /// retry or cancel. A retry never duplicates the item (the same id is
    /// reused, api.md §15 semantics: one upload per item).
    func addAttachment(name: String, data: Data) {
        let attachment: DraftAttachment
        do {
            attachment = try draftStore.importAttachment(
                serverID: server.id, sessionKey: sessionKey, name: name, data: data
            )
        } catch {
            uploadError = (error as? LocalizedError)?.errorDescription ?? "The attachment could not be saved on this device."
            return
        }
        draft.attachments.append(attachment)
        startUpload(attachment)
    }

    /// Starts (or restarts) the upload of one attachment.
    func startUpload(_ attachment: DraftAttachment) {
        guard attachment.isPendingUpload, uploadTasks[attachment.id] == nil else { return }
        uploadError = nil
        uploadingIDs.insert(attachment.id)
        let task = Task { [weak self] in
            guard let self else { return }
            defer {
                self.uploadingIDs.remove(attachment.id)
                self.uploadTasks[attachment.id] = nil
            }
            guard let localURL = self.draftStore.attachmentURL(
                serverID: self.server.id, sessionKey: self.sessionKey, attachment
            ), let data = try? Data(contentsOf: localURL) else {
                self.uploadError = "The attachment file is no longer readable on this device."
                return
            }
            do {
                let item = try await self.uploader.upload(
                    id: attachment.id,
                    server: self.server,
                    credential: self.credential,
                    name: attachment.name,
                    data: data
                )
                if let index = self.draft.attachments.firstIndex(where: { $0.id == attachment.id }) {
                    self.draft.attachments[index].uploadedURI = item.uri
                    self.draft.attachments[index].name = item.name
                }
            } catch {
                if (error as? PodiumAPIError) != .cancelled {
                    self.uploadError = (error as? LocalizedError)?.errorDescription ?? "Uploading \(attachment.name) failed."
                }
            }
        }
        uploadTasks[attachment.id] = task
    }

    /// Cancels an in-flight upload and removes the item with its local file.
    func cancelAttachment(_ attachment: DraftAttachment) {
        uploader.cancel(id: attachment.id)
        uploadTasks[attachment.id]?.cancel()
        uploadTasks[attachment.id] = nil
        uploadingIDs.remove(attachment.id)
        draft.attachments.removeAll { $0.id == attachment.id }
        draftStore.removeAttachmentFile(serverID: server.id, sessionKey: sessionKey, attachment)
    }

    /// Progress fraction for one attachment (nil when not uploading).
    func progress(for attachment: DraftAttachment) -> Double? {
        uploadingIDs.contains(attachment.id) ? uploader.progress[attachment.id] ?? 0 : nil
    }

    // MARK: - Slash skill candidates

    /// The live text cursor (UTF-16 offset) — mirrored into the draft so it
    /// persists across switches and restarts (design §6.1 draft fields).
    var textCursor: Int? { draft.cursor }

    /// The editor reports every caret move and composition change; the
    /// draft cursor keeps in step (debounced persist), and an explicit
    /// dismissal re-arms as soon as the caret reaches a different token.
    func textCursorChanged(_ offset: Int?, composing: Bool) {
        isComposing = composing
        draft.cursor = offset
        if let current = SkillCandidates.slashQuery(text: draft.text, cursor: offset ?? -1) {
            if let dismissed = dismissedTokenStart, dismissed != current.tokenStart {
                dismissedTokenStart = nil
            }
        } else {
            dismissedTokenStart = nil
        }
        if !composing, !pendingRefills.isEmpty {
            let items = pendingRefills
            pendingRefills.removeAll()
            for item in items {
                applyRefill(item)
            }
        }
    }

    /// The slash token at the cursor, when candidates are allowed here:
    /// never during a takeover answer, never while the input method is
    /// composing, and the template mode suppresses candidates entirely
    /// (design §6.2).
    var slashQuery: SkillCandidates.Query? {
        guard !isTakeOver, !isComposing, let cursor = draft.cursor else { return nil }
        return SkillCandidates.slashQuery(text: draft.text, cursor: cursor)
    }

    /// Candidates for the current source (design §6.2): a selected provider
    /// narrows the list to its skills; without one the usable providers'
    /// skills are merged in metadata order.
    var skillItems: [SkillCandidates.Candidate] {
        SkillCandidates.build(providers: providers, selectedProvider: draft.provider)
    }

    /// The rows the panel shows: the candidates filtered by the typed part
    /// of the token (name and description, case-insensitive), capped. The
    /// template mode suppresses candidates entirely (design §6.2).
    var visibleSkillItems: [SkillCandidates.Candidate] {
        guard draft.template == nil else { return [] }
        guard let query = slashQuery else { return [] }
        return SkillCandidates.filter(skillItems, query: query.typed)
    }

    /// Whether the candidate panel belongs above the text field right now.
    var showsSkillMenu: Bool {
        guard draft.template == nil else { return false }
        guard let query = slashQuery else { return false }
        return dismissedTokenStart != query.tokenStart
    }

    /// Applies the picked candidate: the token at the cursor is rewritten
    /// into `/name ` verbatim (trailing space included) and the caret moves
    /// right after the space. The text stays plain — nothing else records
    /// the skill, exactly as the design requires. The completed token stays
    /// dismissed so the panel does not reopen over the just-picked command.
    func pickSkill(_ candidate: SkillCandidates.Candidate) {
        guard let cursor = draft.cursor,
              let query = SkillCandidates.slashQuery(text: draft.text, cursor: cursor),
              let result = SkillCandidates.insert(name: candidate.name, text: draft.text, cursor: cursor)
        else { return }
        var updated = draft
        updated.text = result.text
        updated.cursor = result.cursor
        if updated.provider == nil {
            updated.provider = candidate.provider
        }
        draft = updated
        initialSelectorsResolved = true
        dismissedTokenStart = query.tokenStart
    }

    /// Closes the panel without picking. With `removingToken` the
    /// unconfirmed `/query` token is deleted as well (the Escape path);
    /// otherwise it stays and the panel remains closed for this token.
    func dismissSkillMenu(removingToken: Bool) {
        if removingToken, let cursor = draft.cursor,
           let removed = SkillCandidates.deleteToken(text: draft.text, cursor: cursor) {
            draft.text = removed.text
            draft.cursor = removed.cursor
            dismissedTokenStart = nil
        } else if let query = slashQuery {
            dismissedTokenStart = query.tokenStart
        }
    }

    // MARK: - Send

    /// Sends the draft as a new turn (or queues it — the server decides).
    /// Success clears exactly the sent content and closes AUTO CHOOSE;
    /// failure keeps the complete draft and attachments (design §3.4).
    ///
    /// The request does not lock the text field: anything the user types or
    /// attaches while it is in flight is newer, unsent input and must
    /// survive the success cleanup. Only the snapshot taken at send time is
    /// treated as "sent content".
    func send() async {
        guard !isSending, let console else { return }
        isSending = true
        defer { isSending = false }
        // Snapshot: what this send carries.
        let sentDraft = draft
        let sentAttachmentIDs = Set(sentDraft.attachments.map { $0.id })
        do {
            let body = try PublishBodyBuilder.buildForExistingSession(sentDraft)
            persistNow()
            let success = await console.publish(body)
            if success {
                // The store clears the sent text, the sent attachments
                // (their files included) and AUTO CHOOSE — keyed by the
                // send-time snapshot, so attachments added mid-flight keep
                // their files on disk.
                draftStore.clearAfterSend(
                    serverID: server.id, sessionKey: sessionKey,
                    sentAttachments: sentDraft.attachments,
                    wasBlankDraft: false
                )
                // Then re-apply whatever the user changed during the flight.
                var kept = draft
                kept.text = Self.textAddedAfterSend(
                    current: kept.text, sent: sentDraft.text
                )
                kept.attachments.removeAll { sentAttachmentIDs.contains($0.id) }
                kept.autoChooseEnabled = false
                kept.cursor = nil
                draft = kept
                try? draftStore.save(serverID: server.id, sessionKey: sessionKey, kept)
            }
        } catch {
            console.reportActionError((error as? LocalizedError)?.errorDescription)
        }
    }

    /// Removes the submitted snapshot when it still appears unchanged in the
    /// editor. If the user edited that snapshot itself, the complete current
    /// value is kept because separating old and new text would lose input.
    static func textAddedAfterSend(current: String, sent: String) -> String {
        guard !sent.isEmpty else { return current }
        if current.hasPrefix(sent) {
            return String(current.dropFirst(sent.count))
        }
        if current.hasSuffix(sent) {
            return String(current.dropLast(sent.count))
        }
        return current
    }

    // MARK: - Takeover (declared text wait)

    /// Enters takeover when the console reports a declared text wait: the
    /// normal draft is frozen (kept untouched) and the answer field starts
    /// empty. Called from the view when the waiting state changes.
    func syncTakeOver(with console: SessionConsoleModel) {
        syncTakeOver(waiting: console.waiting)
    }

    /// Synchronizes the declared-text editor with one waiting job. Exposed to
    /// tests so repeated and replaced waits can be checked without a live
    /// channel.
    func syncTakeOver(waiting: SessionConsoleModel.WaitingContext?) {
        let isDeclaredTextWait = waiting?.turn.waitKind == "declared"
            && (waiting?.request.phase == "input" || waiting?.request.options.isEmpty == true)
        if isDeclaredTextWait, let waiting {
            if frozenDraft == nil {
                frozenDraft = draft
            }
            if answerContext?.representsSameWait(as: waiting) != true {
                answerText = ""
            }
            answerContext = waiting
        } else if frozenDraft != nil {
            // Leave takeover (answered, cancelled or closed by the agent):
            // restore the frozen draft, keep any typed answer out of it.
            draft = frozenDraft ?? draft
            draft.cursor = nil
            frozenDraft = nil
            answerContext = nil
            answerText = ""
        }
    }

    /// Submits the takeover answer as `{text}`. On success the frozen draft
    /// is restored; on failure the answer text stays for a retry.
    func submitAnswer() async {
        guard !isSending, let console, let waiting = console.waiting else { return }
        let text = answerText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        isSending = true
        defer { isSending = false }
        let success = await console.submitHumanAnswer(
            .text(text), turnID: waiting.turn.turnID
        )
        if success {
            draft = frozenDraft ?? draft
            draft.cursor = nil
            frozenDraft = nil
            answerContext = nil
            answerText = ""
            persistNow()
        }
    }

    /// INTERRUPT during takeover: cancel the waiting turn.
    func interrupt() async {
        await console?.stopTurn()
    }

    /// Consumes a queue refill handed over by the console (withdraw →
    /// refill → edit → publish again).
    func consumeRefill(_ item: QueueItem) {
        if isComposing {
            pendingRefills.append(item)
            return
        }
        applyRefill(item)
    }

    private func applyRefill(_ item: QueueItem) {
        initialSelectorsResolved = true
        draft = PublishBodyBuilder.refillDraft(from: item, merging: draft)
        persistNow()
    }
}
