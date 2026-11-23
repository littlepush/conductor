import Combine
import Foundation

/// Drives the blank-draft page (design §3.2 "新建会话"): the one-time
/// last-selected refill and the create-session send. The draft itself lives
/// in the page's `ComposerModel` (same store key `DraftStore.blankKey`) —
/// one source of truth for text, selectors and attachments.
///
/// Refill rule (api.md §4.7, musical Issue #114): when the page opens and
/// the five selectors are all empty, the server's last-selected memory is
/// applied once — values that no longer exist are dropped against the
/// current lists, and the user's later changes are never overwritten,
/// because the automatic refill happens exactly once per draft page.
@MainActor
final class NewSessionModel: ObservableObject {
    @Published private(set) var isLoadingPickers = false
    @Published private(set) var loadError: String?
    /// Set when the send failed; the page keeps the whole draft.
    @Published private(set) var sendError: String?
    @Published private(set) var isSending = false
    /// True after the automatic refill ran for this draft page. Guards
    /// against a second application when pickers reload.
    private(set) var refillDone = false

    private let server: ServerConnection
    private let repository: SessionRepository
    private let draftStore: DraftStore
    private weak var composer: ComposerModel?

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        draftStore: DraftStore,
        composer: ComposerModel,
        session: URLSession = .shared
    ) {
        self.server = server
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        self.repository = SessionRepository(client: PodiumClient(baseURL: base, auth: credential, timeout: 10, session: session))
        self.draftStore = draftStore
        self.composer = composer
    }

    // MARK: - Picker data and memory

    /// Loads templates and provider metadata through the composer, then
    /// applies the last-selected memory once if the selectors are empty.
    func loadPickers() async {
        isLoadingPickers = true
        defer { isLoadingPickers = false }
        await composer?.loadPickersIfNeeded()
        loadError = composer == nil ? "The page lost its composer." : nil
        await applyLastSelectedOnce()
    }

    /// One-time automatic refill (api.md §4.7): only when all five
    /// selectors are empty, and only values that are still selectable
    /// against the freshly loaded lists.
    func applyLastSelectedOnce() async {
        guard !refillDone else { return }
        refillDone = true
        guard let composer, composer.draft.areSelectorsEmpty else { return }
        guard let memory = try? await repository.lastSelected() else {
            // Memory is an optimization, not a requirement; a failed read
            // leaves the empty draft untouched.
            return
        }
        let sanitized = Self.sanitizeLastSelected(
            memory: memory, providers: composer.providers, templates: composer.templates
        )
        if sanitized != Self.emptySelectors {
            composer.draft.template = sanitized.template
            composer.draft.provider = sanitized.provider
            composer.draft.agent = sanitized.agent
            composer.draft.thoughtLevel = sanitized.thoughtLevel
            composer.draft.model = sanitized.model
        }
    }

    /// Validity check of the memory against the current lists (the web
    /// composer's `sanitizeLastSelected`): a missing template, provider,
    /// agent, thought level or model is dropped; a dropped provider drops
    /// the three values that depend on it. Providers are matched only when
    /// currently usable (`ok`) — the picker never offers a failed provider.
    static func sanitizeLastSelected(
        memory: LastSelected,
        providers: [ProviderMetadata],
        templates: [TemplateSummary]
    ) -> (template: String?, provider: String?, agent: String?, thoughtLevel: String?, model: String?) {
        let template = memory.template.flatMap { name in
            templates.contains(where: { $0.name == name }) ? name : nil
        }
        let entry = providers.first { $0.provider == memory.provider && $0.ok }
        let provider = memory.provider.flatMap { (name: String) -> String? in
            entry != nil ? name : nil
        }
        let agent = memory.agent.flatMap { (agentID: String) -> String? in
            guard let entry, provider != nil else { return nil }
            return entry.primaryAgents.contains(where: { $0.id == agentID }) ? agentID : nil
        }
        let thoughtLevel = memory.thoughtLevel.flatMap { (value: String) -> String? in
            guard let entry, provider != nil else { return nil }
            return (entry.thoughtLevels ?? []).contains(where: { $0.value == value }) ? value : nil
        }
        let model = memory.model.flatMap { (modelID: String) -> String? in
            guard let entry, provider != nil else { return nil }
            return (entry.models ?? []).contains(where: { $0.id == modelID }) ? modelID : nil
        }
        return (template, provider, agent, thoughtLevel, model)
    }

    private static let emptySelectors = (
        template: String?.none, provider: String?.none, agent: String?.none,
        thoughtLevel: String?.none, model: String?.none
    )

    // MARK: - Send (create the session)

    /// Creates the session with the first turn from the composer's draft
    /// (api.md §4.1). On success the blank draft is removed entirely
    /// ("首次发送成功后删除空白草稿记录") and the created session id is
    /// returned for navigation. Failure keeps the complete draft.
    ///
    /// A timeout cannot be correlated afterwards: the response carries the
    /// created session id, and without it no lookup can identify the
    /// session. The design therefore forbids an automatic retry — the user
    /// checks the home list first and decides (design §5).
    @discardableResult
    func send() async -> String? {
        guard !isSending, let composer else { return nil }
        isSending = true
        defer { isSending = false }
        do {
            let body = try PublishBodyBuilder.buildForNewSession(composer.draft)
            composer.persistNow()
            let response = try await repository.createSession(body)
            guard let sessionID = response.sessionID else {
                sendError = "The server accepted the task but did not report the session id."
                return nil
            }
            draftStore.clear(serverID: server.id, sessionKey: DraftStore.blankKey)
            sendError = nil
            return sessionID
        } catch let error as PodiumAPIError where error.isTimeout {
            sendError = "The server did not answer in time and the result is unknown — the session may still have been created. Check the home list before creating it again."
            return nil
        } catch {
            sendError = (error as? LocalizedError)?.errorDescription ?? "Creating the session failed."
            return nil
        }
    }
}

/// Server directory browser for the workdir picker (api.md §13.5): one
/// level per request, directories only. The chosen value is the server
/// normalized path, so what gets saved matches what creation will use.
@MainActor
final class WorkdirBrowserModel: ObservableObject {
    @Published private(set) var currentPath: String
    @Published private(set) var parentPath: String?
    @Published private(set) var entries: [FSDirectoryResponse.Entry] = []
    @Published private(set) var isLoading = false
    @Published private(set) var error: String?

    private let repository: SessionRepository

    init(repository: SessionRepository) {
        self.repository = repository
        // Empty path = the server user's home directory (api.md §13.5).
        self.currentPath = ""
    }

    func load(path: String) async {
        isLoading = true
        defer { isLoading = false }
        do {
            let response = try await repository.listDirectory(path: path)
            currentPath = response.path
            parentPath = response.parent
            entries = response.entries
            error = nil
        } catch {
            self.error = (error as? LocalizedError)?.errorDescription ?? "Listing the directory failed."
        }
    }

    /// POSIX-joins a child entry onto the current directory. The server
    /// resolves relative paths against its own process directory, so the
    /// client always sends the absolute path it received.
    func path(forChild entry: FSDirectoryResponse.Entry) -> String {
        if currentPath.isEmpty || currentPath == "/" {
            return "/" + entry.name
        }
        return currentPath.hasSuffix("/") ? currentPath + entry.name : currentPath + "/" + entry.name
    }
}
