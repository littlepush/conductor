import Combine
import Foundation

/// The session home's data: the opened-session list (server-side, api.md
/// §4.6), the paged session list with the server-side search (§4.3), and
/// the server-scope subscription (§7) that keeps both lists in step with
/// other clients.
///
/// Notification frames carry no snapshot — the design (§5) fixes what each
/// one triggers:
/// - `sessions_changed` re-reads `GET /api/sessions` under the current
///   search;
/// - `opened_sessions_changed` re-reads `GET /api/opened-sessions`;
/// - a server-scope `session_title` updates the matching row's title in
///   place (a rename needs no list refetch);
/// - the subscription confirming after entry or a reconnect re-reads both
///   lists (frames are not replayed across a disconnect).
///
/// Reads go through the repository only; frames never mutate list content
/// except the title update above.
@MainActor
final class SessionListModel: ObservableObject {
    static let pageSize = 50

    /// One row for the home screen: session metadata plus its opened-list
    /// position (nil for sessions never opened on this server).
    struct Row: Identifiable, Equatable {
        let session: SessionItem
        let openedAt: String?

        var id: String { session.sessionID }
    }

    @Published private(set) var rows: [Row] = []
    @Published private(set) var total = 0
    /// The query that produced `rows`. The view waits for this to match the
    /// field before showing results from a previous search.
    @Published private(set) var loadedQuery: String?
    @Published var searchText = "" {
        didSet {
            if oldValue != searchText {
                scheduleSearchReload()
            }
        }
    }
    @Published private(set) var isLoading = false
    @Published private(set) var error: String?
    @Published private(set) var connected = false

    /// Each read owns its failure reason; `error` publishes the one that
    /// matters to the home screen. The reads interleave, so a success of
    /// one must never wipe the other's fresh failure message.
    private var sessionsError: String?
    private var openedError: String?

    private let server: ServerConnection
    private let credential: PodiumCredential
    private let repository: SessionRepository
    /// On-disk list cache (issue #315): a reopen shows the last list with
    /// no request, the subscription refresh replaces it. Nil in tests.
    private let listCache: SessionContentCache?
    private let channelFactory: @Sendable () -> SessionChannel
    private var channel: SessionChannel?
    private var consumeTask: Task<Void, Never>?
    private var searchTask: Task<Void, Never>?
    private var statusTask: Task<Void, Never>?
    private var startupReloadTask: Task<Void, Never>?
    private var reloadGeneration = 0
    private let statusRefreshInterval: Duration

    /// Sessions read from the list pages for the current search (§4.3).
    private var pagedSessions: [SessionItem] = []
    /// Opened sessions the current pages do not carry, pulled individually
    /// by id (§4.6: the home shows the whole opened list).
    private var extraSessions: [SessionItem] = []
    /// The opened list's marks from the last successful read; a failed read
    /// keeps them (dropping the marks would demote opened rows and empty an
    /// opened-only view).
    private var openedAtByID: [String: String] = [:]
    private var openedOrder: [String] = []
    private var openedSessionsByID: [String: SessionItem] = [:]
    /// Sessions loaded through pagination only (opened-session extras that
    /// arrived via detail fetches do not count toward it).
    private var loadedFromPages = 0
    /// The sessions read and the opened read interleave (a notification for
    /// one lands while the other is in flight), so each resource applies
    /// only when it is still the newest read of its own kind.
    private var sessionsGeneration = 0
    private var openedGeneration = 0
    /// In-flight refresh count; `isLoading` stays true while either read is
    /// running.
    private var pendingRefreshes = 0

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        session: URLSession = .shared,
        transportFactory: (@Sendable () -> any WebSocketTransport)? = nil,
        listCache: SessionContentCache? = nil,
        statusRefreshInterval: Duration = .seconds(8)
    ) {
        self.server = server
        self.credential = credential
        self.listCache = listCache
        self.statusRefreshInterval = statusRefreshInterval
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        self.repository = SessionRepository(client: PodiumClient(baseURL: base, auth: credential, timeout: 10, session: session))
        if let transportFactory {
            self.channelFactory = {
                SessionChannel(server: server, credential: credential, target: .server, transportFactory: transportFactory)
            }
        } else {
            self.channelFactory = {
                SessionChannel(server: server, credential: credential, target: .server)
            }
        }
        if SettingsVisualFixture.usesMessageData {
            loadMessageVisualFixture()
        }
    }

    deinit {
        consumeTask?.cancel()
        channel?.stop()
        searchTask?.cancel()
        statusTask?.cancel()
        startupReloadTask?.cancel()
    }

    /// Starts the server-scope subscription and loads the lists.
    func start(loadImmediately: Bool = false) {
        if SettingsVisualFixture.usesMessageData {
            return
        }
        applyCachedListIfAvailable()
        guard channel == nil else { return }
        let channel = channelFactory()
        self.channel = channel
        consumeTask = Task { [weak self] in
            let stream = channel.events()
            for await event in stream {
                await self?.handle(event)
            }
        }
        statusTask = Task { [weak self] in
            guard let self else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: self.statusRefreshInterval)
                guard !Task.isCancelled else { return }
                if self.pendingRefreshes == 0 {
                    if self.effectiveQuery() == nil {
                        await self.refreshOpened(userInitiated: false, showLoading: false)
                    } else {
                        await self.refreshSessions(userInitiated: false, showLoading: false)
                    }
                }
            }
        }
        if loadImmediately {
            // Show the list without waiting for the server subscription.
            startupReloadTask = Task { [weak self] in await self?.reload() }
        }
    }

    func stop() {
        consumeTask?.cancel()
        consumeTask = nil
        channel?.stop()
        channel = nil
        searchTask?.cancel()
        statusTask?.cancel()
        statusTask = nil
        startupReloadTask?.cancel()
        startupReloadTask = nil
    }

    /// Puts the cached unfiltered list on screen before any request runs
    /// (issue #315). The network refresh then replaces it; a cache miss is
    /// a normal first open.
    private func applyCachedListIfAvailable() {
        guard rows.isEmpty, searchText.isEmpty,
              let entry = listCache?.loadList(serverID: server.id.uuidString) else { return }
        pagedSessions = entry.pagedSessions
        extraSessions = entry.extraSessions
        openedAtByID = entry.openedAtByID
        openedOrder = entry.openedOrder
        loadedFromPages = entry.loadedFromPages
        total = entry.total
        rebuildRows()
    }

    /// Saves the current unfiltered list state. Search-result states are
    /// never cached — only the default list the home shows on open.
    private func saveListCache() {
        guard let listCache, effectiveQuery() == nil else { return }
        listCache.saveList(
            SessionContentCache.ListEntry(
                schema: SessionContentCache.schemaVersion,
                savedAt: Date(),
                pagedSessions: pagedSessions,
                extraSessions: extraSessions,
                openedAtByID: openedAtByID,
                openedOrder: openedOrder,
                loadedFromPages: loadedFromPages,
                total: total
            ),
            serverID: server.id.uuidString
        )
    }

    private func handle(_ event: SessionChannelEvent) async {
        switch event {
        case .subscribed:
            connected = true
            // Let the first read publish before checking for changes made
            // while the socket connected. Waiting here would stop the
            // channel from processing incoming status and title frames.
            let startup = startupReloadTask
            Task { [weak self] in
                await startup?.value
                guard let self, self.channel != nil else { return }
                await self.reload(userInitiated: false, showLoading: false)
            }
        case .frame(let frame):
            switch frame {
            case .sessionsChanged:
                await refreshSessions(userInitiated: false)
            case .openedSessionsChanged:
                await refreshOpened(userInitiated: false)
            case .sessionTitle(let sessionID, let title, _):
                applyTitle(sessionID: sessionID, title: title)
            default:
                break
            }
        case .serverError, .disconnected:
            connected = false
        }
    }

    /// Fetch both resources at once. Each response publishes its own rows
    /// when ready, so a slow request cannot hold the other list off screen.
    func reload(userInitiated: Bool = true, showLoading: Bool = true) async {
        if SettingsVisualFixture.usesMessageData {
            return
        }
        reloadGeneration += 1
        let generation = reloadGeneration
        async let sessions: Void = refreshSessions(
            userInitiated: userInitiated, showLoading: showLoading
        )
        async let opened: Void = refreshOpened(
            userInitiated: userInitiated, showLoading: showLoading,
            loadExtraDetails: false
        )
        _ = await (sessions, opened)
        guard generation == reloadGeneration else { return }
        // If opened summaries arrived first, the later session page may
        // have replaced them. Reconcile once both reads have finished.
        if openedError == nil, !openedSessionsByID.isEmpty {
            pagedSessions = pagedSessions.map { openedSessionsByID[$0.sessionID] ?? $0 }
            extraSessions = extraSessions.map { openedSessionsByID[$0.sessionID] ?? $0 }
            rebuildRows()
            saveListCache()
        }
        if openedError == nil {
            // Missing details are known only after the session page returns.
            // Fetching them earlier would request rows already in that page.
            await syncOpenedExtras()
            guard generation == reloadGeneration else { return }
            rebuildRows()
            saveListCache()
        }
    }

    /// Re-reads the session list for the current search (§4.3).
    /// `append: true` continues the loaded pages (load more); the default
    /// replaces them (entry, notifications, search, pull-to-refresh).
    func refreshSessions(append: Bool = false, userInitiated: Bool = true, showLoading: Bool = true) async {
        sessionsGeneration += 1
        let generation = sessionsGeneration
        let requestedQuery = effectiveQuery()
        if showLoading { beginRefresh() }
        defer { if showLoading { endRefresh() } }
        do {
            let page = try await repository.listSessions(
                limit: Self.pageSize,
                offset: append ? loadedFromPages : 0,
                query: requestedQuery
            )
            guard generation == sessionsGeneration, requestedQuery == effectiveQuery() else { return }
            if append {
                var merged = pagedSessions
                let known = Set(merged.map { $0.sessionID })
                merged += page.items.filter { !known.contains($0.sessionID) }
                pagedSessions = merged
                loadedFromPages += page.items.count
            } else {
                pagedSessions = page.items
                loadedFromPages = page.items.count
            }
            total = page.total
            loadedQuery = requestedQuery
            let pageIDs = Set(pagedSessions.map { $0.sessionID })
            if effectiveQuery() == nil {
                extraSessions.removeAll { pageIDs.contains($0.sessionID) }
            } else {
                extraSessions = []
            }
            rebuildRows()
            saveListCache()
            sessionsError = nil
            publishError()
        } catch {
            guard generation == sessionsGeneration, requestedQuery == effectiveQuery() else { return }
            // Issue #315 N8: a background (WS-frame-driven) refresh keeps
            // the list and stays silent — a transient racing teardown must
            // not raise a permanent red banner. User-initiated loads keep
            // surfacing the reason.
            if userInitiated {
                sessionsError = (error as? LocalizedError)?.errorDescription ?? "Loading the sessions failed."
                publishError()
            }
        }
    }

    /// Re-reads the opened-sessions list (§4.6) and refreshes the opened
    /// marks; the session rows themselves keep whatever the pages carry.
    func refreshOpened(
        userInitiated: Bool = true,
        showLoading: Bool = true,
        loadExtraDetails: Bool = true
    ) async {
        openedGeneration += 1
        let generation = openedGeneration
        if showLoading { beginRefresh() }
        defer { if showLoading { endRefresh() } }
        do {
            let opened = try await repository.openedSessions(includeSession: true)
            guard generation == openedGeneration else { return }
            applyOpened(opened)
            let pageIDs = Set(pagedSessions.map { $0.sessionID })
            let previous = Dictionary(uniqueKeysWithValues: extraSessions.map { ($0.sessionID, $0) })
            extraSessions = effectiveQuery() == nil
                ? openedOrder.compactMap { sessionID in
                    pageIDs.contains(sessionID) ? nil : openedSessionsByID[sessionID] ?? previous[sessionID]
                } : []
            rebuildRows()
            saveListCache()
            openedError = nil
            publishError()
            if loadExtraDetails {
                await syncOpenedExtras()
                guard generation == openedGeneration else { return }
                rebuildRows()
                saveListCache()
                openedError = nil
                publishError()
            }
        } catch {
            guard generation == openedGeneration else { return }
            if userInitiated {
                openedError = (error as? LocalizedError)?.errorDescription ?? "Loading the opened sessions failed."
                publishError()
            }
        }
    }

    private func applyOpened(_ opened: OpenedSessionsResponse) {
        var byID = [String: String]()
        var order = [String]()
        var sessionsByID = [String: SessionItem]()
        for item in opened.items {
            if byID[item.sessionID] == nil {
                order.append(item.sessionID)
            }
            byID[item.sessionID] = item.openedAt
            if let session = item.session {
                sessionsByID[item.sessionID] = session
            }
        }
        openedAtByID = byID
        openedOrder = order
        openedSessionsByID = sessionsByID
        // The opened response includes current turn status. Keep the page
        // summaries in step so the displayed rows and disk list agree.
        pagedSessions = pagedSessions.map { sessionsByID[$0.sessionID] ?? $0 }
        extraSessions = extraSessions.map { sessionsByID[$0.sessionID] ?? $0 }
    }

    /// The sessions read is the home's primary read; its reason wins, and
    /// the opened read's reason shows while the sessions read is fine.
    private func publishError() {
        error = sessionsError ?? openedError
    }

    /// Loads the next page for the "load more" control at the list bottom.
    func loadMore() async {
        guard !isLoading, canLoadMore else { return }
        await refreshSessions(append: true)
    }

    /// Whether the paged query still has pages to fetch. The "load more"
    /// control keys off this paging progress, never off the row count:
    /// rows also carry the opened sessions pulled outside the pages
    /// (api.md §4.6), which do not count toward `total` — comparing row
    /// counts would hide the control while unopened pages remain.
    var canLoadMore: Bool {
        loadedFromPages < total
    }

    /// Uses the opened-list response's session summaries for rows outside
    /// the first page. Older servers omit those summaries; fetch only the
    /// missing rows, eight at a time, so network latency does not grow with
    /// every opened session. A failed detail read drops that row until a
    /// later read picks it up again.
    ///
    /// While a search is active the home shows exactly what the server
    /// matched for the query (§4.3): an opened session outside the pages
    /// did not match it, so none are pulled here and previously pulled
    /// rows are dropped — otherwise searching would list sessions whose
    /// title matches nothing.
    private func syncOpenedExtras() async {
        let generation = openedGeneration
        guard effectiveQuery() == nil else {
            extraSessions = []
            return
        }
        let knownIDs = Set(pagedSessions.map { $0.sessionID })
        var byID = Dictionary(uniqueKeysWithValues: extraSessions.map { ($0.sessionID, $0) })
        byID.merge(openedSessionsByID) { _, fresh in fresh }
        let missing = openedOrder.filter { !knownIDs.contains($0) && byID[$0] == nil }
        for start in stride(from: 0, to: missing.count, by: 8) {
            let batch = Array(missing[start..<min(start + 8, missing.count)])
            let tasks = batch.map { sessionID in
                (sessionID, Task { [repository] in
                    try? await repository.sessionDetail(sessionID: sessionID)
                })
            }
            for (sessionID, task) in tasks {
                byID[sessionID] = await task.value
            }
            guard generation == openedGeneration, effectiveQuery() == nil else { return }
            extraSessions = openedOrder.compactMap { knownIDs.contains($0) ? nil : byID[$0] }
            rebuildRows()
        }
        extraSessions = openedOrder.compactMap { knownIDs.contains($0) ? nil : byID[$0] }
    }

    private func effectiveQuery() -> String? {
        let trimmed = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    /// Rebuilds the rows from the loaded sessions and the opened marks:
    /// opened sessions first (server order), then the rest (insertion
    /// order, newest session first as the server returns them).
    private func rebuildRows() {
        var byID = [String: SessionItem]()
        var order = [String]()
        for session in pagedSessions + extraSessions {
            if byID[session.sessionID] == nil {
                order.append(session.sessionID)
                byID[session.sessionID] = session
            }
        }
        var newRows = [Row]()
        var seen = Set<String>()
        for sessionID in openedOrder {
            guard let session = byID[sessionID] else { continue }
            newRows.append(Row(session: session, openedAt: openedAtByID[sessionID]))
            seen.insert(sessionID)
        }
        for sessionID in order where !seen.contains(sessionID) {
            guard let session = byID[sessionID] else { continue }
            newRows.append(Row(session: session, openedAt: openedAtByID[sessionID]))
        }
        rows = newRows
    }

    /// A server-scope `session_title` frame: the rename lands in place —
    /// the row keeps its position and no list is refetched (design §5).
    /// A session outside the loaded pages has no row to update; the next
    /// list read brings its title.
    private func applyTitle(sessionID: String, title: String) {
        guard !title.isEmpty else { return }
        var changed = false
        func renamed(_ session: SessionItem) -> SessionItem {
            guard session.sessionID == sessionID, session.title != title else {
                return session
            }
            changed = true
            var updated = session
            updated.title = title
            return updated
        }
        pagedSessions = pagedSessions.map(renamed)
        extraSessions = extraSessions.map(renamed)
        openedSessionsByID = openedSessionsByID.mapValues(renamed)
        if changed {
            rebuildRows()
        }
    }

    /// Removes one entry from the opened list (api.md §4.6: the session
    /// itself is untouched) and refreshes.
    func removeFromOpened(_ sessionID: String) async {
        try? await repository.removeOpened(sessionID: sessionID)
        await reload()
    }

    private func beginRefresh() {
        pendingRefreshes += 1
        isLoading = true
    }

    private func endRefresh() {
        pendingRefreshes -= 1
        if pendingRefreshes <= 0 {
            pendingRefreshes = 0
            isLoading = false
        }
    }

    private func scheduleSearchReload() {
        if SettingsVisualFixture.usesMessageData {
            return
        }
        searchTask?.cancel()
        sessionsError = nil
        publishError()
        searchTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard !Task.isCancelled else { return }
            await self?.reload()
        }
    }

    /// Keeps Message screenshot tests on the board's connected Local group
    /// without replacing navigation with a test-only page.
    private func loadMessageVisualFixture() {
        if SettingsVisualFixture.usesSessionsEmptyData {
            rows = []
            total = 0
            connected = true
            isLoading = false
            error = nil
            return
        }

        func row(
            id: String,
            title: String,
            provider: String?,
            template: String? = nil,
            status: String = "completed",
            workdir: String? = nil,
            isOpened: Bool = true,
            updatedAt: String
        ) -> Row {
            let activeTurn: Turn? = if status == "running" || status == "waiting_human" {
                Turn(
                    turnID: "\(id)-active-turn",
                    sessionID: id,
                    provider: provider,
                    agent: nil,
                    thoughtLevel: nil,
                    model: nil,
                    workdir: workdir ?? "",
                    status: status,
                    stopReason: nil,
                    errorCode: nil,
                    errorMessage: nil,
                    createdAt: updatedAt,
                    startedAt: updatedAt,
                    finishedAt: nil,
                    usage: nil,
                    response: nil,
                    resumedFrom: nil,
                    waitKind: status == "waiting_human" ? "declared" : nil,
                    waitingRequest: nil,
                    stepsTotal: 1,
                    templateName: template
                )
            } else {
                nil
            }
            return Row(
                session: SessionItem(
                    sessionID: id,
                    title: title,
                    defaultProvider: provider,
                    defaultWorkdir: workdir,
                    createdAt: updatedAt,
                    updatedAt: updatedAt,
                    activeTurn: activeTurn,
                    lastTurnStatus: status,
                    lastTurnCreatedAt: updatedAt,
                    waitingHuman: status == "waiting_human",
                    firstTemplateName: template
                ),
                openedAt: isOpened ? updatedAt : nil
            )
        }

        if SettingsVisualFixture.usesOpenSessionData {
            rows = [
                row(
                    id: "campus-payment-storage-history",
                    title: "支付模块重构",
                    provider: "conductor",
                    workdir: "~/projects/dev-pipeline",
                    isOpened: false,
                    updatedAt: "2026-10-25T11:59:30Z"
                ),
                row(
                    id: "campus-migration-backup",
                    title: "迁移前备份计划",
                    provider: "conductor",
                    workdir: "~/projects/opencode",
                    isOpened: false,
                    updatedAt: "2026-10-24T11:55:00Z"
                ),
                row(
                    id: "campus-protocol-compatibility",
                    title: "协议兼容性检查",
                    provider: "baton",
                    workdir: "~/projects/claude",
                    isOpened: false,
                    updatedAt: "2026-10-22T11:55:00Z"
                ),
                row(
                    id: "campus-build-dependencies",
                    title: "同步构建依赖",
                    provider: "musical",
                    workdir: "~/projects/kimi",
                    isOpened: false,
                    updatedAt: "2026-10-18T11:55:00Z"
                ),
            ]
            total = rows.count
            connected = true
            isLoading = false
            error = nil
            return
        }
        rows = [
            row(
                id: "campus-payment-storage",
                title: "支付模块重构",
                provider: nil,
                template: "dev-pipeline",
                status: "running",
                workdir: SettingsVisualFixture.usesSessionsOpenedData
                    ? "~/projects/conductor" : nil,
                updatedAt: "2026-10-25T11:59:30Z"
            ),
            row(
                id: "campus-websocket-reconnect",
                title: "修复 podium WS 断线重连",
                provider: "opencode",
                status: SettingsVisualFixture.usesSessionsOpenedData
                    ? "waiting_human" : "completed",
                workdir: SettingsVisualFixture.usesSessionsOpenedData
                    ? "~/projects/podium" : nil,
                updatedAt: "2026-10-25T10:55:00Z"
            ),
            row(
                id: "campus-baton-reporting",
                title: "review baton 上报协议实现",
                provider: "claude",
                workdir: SettingsVisualFixture.usesSessionsOpenedData
                    ? "~/projects/baton" : nil,
                updatedAt: "2026-10-25T08:55:00Z"
            ),
            row(
                id: "campus-release-checklist",
                title: "整理发布 checklist v0.2",
                provider: "kimi",
                status: SettingsVisualFixture.usesSessionsOpenedData
                    ? "failed" : "completed",
                workdir: SettingsVisualFixture.usesSessionsOpenedData
                    ? "~/projects/conductor" : nil,
                updatedAt: "2026-10-24T11:55:00Z"
            ),
        ]
        total = rows.count
        connected = true
        isLoading = false
        error = nil
    }
}

/// Status readout for a session row — the server's authoritative fields
/// (api.md §4.3): an active turn wins, then the latest turn's status.
enum SessionRowStatus: Equatable {
    case waitingHuman
    case running
    case failed
    case cancelled
    case idle
    case noTurns

    static func of(_ session: SessionItem) -> SessionRowStatus {
        if session.waitingHuman == true, session.activeTurn != nil {
            return .waitingHuman
        }
        if let active = session.activeTurn, active.isActive {
            return .running
        }
        if let status = session.lastTurnStatus {
            if status == "failed" || status == "incomplete" {
                return .failed
            }
            // Issue #315 R4: a cancelled last turn must not render as
            // Completed; it maps to its own row state.
            if status == "cancelled" {
                return .cancelled
            }
            return .idle
        }
        return .noTurns
    }
}
