import Combine
import Foundation

/// The session home's data: the opened-session list (server-side, api.md
/// §4.6), the paged session list with the server-side search (§4.3), and
/// the server-scope subscription that refreshes both when another client
/// changes sessions (`sessions_changed` / `opened_sessions_changed`, §7).
///
/// Reads go through the repository only; frames never mutate list content —
/// they trigger a refetch (the notification frames carry no snapshot).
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

    private let server: ServerConnection
    private let credential: PodiumCredential
    private let repository: SessionRepository
    private var channel: SessionChannel?
    private var consumeTask: Task<Void, Never>?
    private var searchTask: Task<Void, Never>?

    init(server: ServerConnection, credential: PodiumCredential, session: URLSession = .shared) {
        self.server = server
        self.credential = credential
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        self.repository = SessionRepository(client: PodiumClient(baseURL: base, auth: credential, timeout: 10, session: session))
    }

    deinit {
        consumeTask?.cancel()
        channel?.stop()
        searchTask?.cancel()
    }

    /// Starts the server-scope subscription and loads the lists.
    func start() {
        guard channel == nil else { return }
        let channel = SessionChannel(server: server, credential: credential, target: .server)
        self.channel = channel
        consumeTask = Task { [weak self] in
            let stream = channel.events()
            for await event in stream {
                await self?.handle(event)
            }
        }
    }

    func stop() {
        consumeTask?.cancel()
        consumeTask = nil
        channel?.stop()
        channel = nil
        searchTask?.cancel()
    }

    private func handle(_ event: SessionChannelEvent) async {
        switch event {
        case .subscribed:
            connected = true
            await reload()
        case .frame(let frame):
            switch frame {
            case .sessionsChanged, .openedSessionsChanged:
                // List notifications carry no snapshot — refetch (§7).
                await reload()
            default:
                break
            }
        case .serverError, .disconnected:
            connected = false
        }
    }

    /// Pull-to-refresh and notification-driven reload: page one plus the
    /// opened list.
    /// Monotonic version for list loads. The search debounce, the
    /// notification-triggered refetch and pull-to-refresh can overlap; only
    /// the newest-started load may apply its result — an older response
    /// finishing late must never overwrite fresher rows.
    private var loadGeneration = 0
    /// Sessions loaded through pagination only (opened-session extras that
    /// arrived via detail fetches do not count toward it).
    private var loadedFromPages = 0

    func reload() async {
        loadGeneration += 1
        let generation = loadGeneration
        isLoading = true
        defer { isLoading = false }
        do {
            let sessions = try await repository.listSessions(
                limit: Self.pageSize, offset: 0, query: effectiveQuery()
            )
            let opened: OpenedSessionsResponse
            do {
                opened = try await repository.openedSessions()
            } catch {
                guard generation == loadGeneration else { return }
                // The sessions read succeeded but the opened list failed.
                // Dropping the marks would render opened sessions as
                // unopened and, on an opened-only sidebar, as an empty
                // list — keep the previous rows and show the reason.
                self.error = (error as? LocalizedError)?.errorDescription
                    ?? "Loading the opened sessions failed."
                return
            }
            // Opened sessions are authoritative server state (api.md §4.6)
            // and the home shows every one of them; sessions outside the
            // fetched page are pulled individually by id.
            let extras = await detailsForOpenedNotInPage(
                opened: opened, loadedIDs: Set(sessions.items.map { $0.sessionID })
            )
            guard generation == loadGeneration else { return }
            apply(sessions: sessions.items + extras, opened: opened, append: false)
            total = sessions.total
            loadedFromPages = sessions.items.count
            error = nil
        } catch {
            guard generation == loadGeneration else { return }
            // Keep the displayed list; show the reason (design: errors do
            // not clear content).
            self.error = (error as? LocalizedError)?.errorDescription ?? "Loading the sessions failed."
        }
    }

    /// Loads the next page for the "load more" control at the list bottom.
    func loadMore() async {
        guard !isLoading, !loadedAll else { return }
        loadGeneration += 1
        let generation = loadGeneration
        isLoading = true
        defer { isLoading = false }
        do {
            let sessions = try await repository.listSessions(
                limit: Self.pageSize, offset: loadedFromPages, query: effectiveQuery()
            )
            guard generation == loadGeneration else { return }
            apply(sessions: sessions.items, opened: nil, append: true)
            total = sessions.total
            loadedFromPages += sessions.items.count
            error = nil
        } catch {
            guard generation == loadGeneration else { return }
            self.error = (error as? LocalizedError)?.errorDescription ?? "Loading more sessions failed."
        }
    }

    private var loadedAll: Bool {
        loadedFromPages >= total
    }

    /// Fetches the detail of every opened session the current page does not
    /// carry. The server's opened list has no size limit (api.md §4.6) and
    /// the home must show all of it, so there is no cap here either; the
    /// per-item fetch is one small request each and runs sequentially.
    private func detailsForOpenedNotInPage(
        opened: OpenedSessionsResponse?, loadedIDs: Set<String>
    ) async -> [SessionItem] {
        guard let opened, !opened.items.isEmpty else { return [] }
        var details: [SessionItem] = []
        for item in opened.items where !loadedIDs.contains(item.sessionID) {
            if let detail = try? await repository.sessionDetail(sessionID: item.sessionID) {
                details.append(detail)
            }
        }
        return details
    }

    private func effectiveQuery() -> String? {
        let trimmed = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    private func apply(
        sessions: [SessionItem], opened: OpenedSessionsResponse?, append: Bool
    ) {
        var openedAtByID = [String: String]()
        var openedOrder = [String]()
        if let opened {
            // The server returns the list newest-open first (api.md §4.6);
            // keep that order for the opened section.
            for item in opened.items {
                openedAtByID[item.sessionID] = item.openedAt
                if !openedOrder.contains(item.sessionID) {
                    openedOrder.append(item.sessionID)
                }
            }
        }
        var byID = [String: SessionItem]()
        var order = [String]()
        if append {
            for row in rows {
                byID[row.session.sessionID] = row.session
                order.append(row.session.sessionID)
                // Carry the previous opened marks over: loadMore refetches
                // no opened list, and dropping the marks would demote
                // opened rows into the plain section.
                if row.openedAt != nil, openedAtByID[row.session.sessionID] == nil {
                    openedAtByID[row.session.sessionID] = row.openedAt
                    if !openedOrder.contains(row.session.sessionID) {
                        openedOrder.append(row.session.sessionID)
                    }
                }
            }
        }
        for session in sessions {
            if byID[session.sessionID] == nil {
                order.append(session.sessionID)
            }
            byID[session.sessionID] = session
        }
        // Opened sessions first (server order), then the rest (insertion
        // order, newest session first as the server returns them).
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

    /// Removes one entry from the opened list (api.md §4.6: the session
    /// itself is untouched) and refreshes.
    func removeFromOpened(_ sessionID: String) async {
        try? await repository.removeOpened(sessionID: sessionID)
        await reload()
    }

    private func scheduleSearchReload() {
        searchTask?.cancel()
        searchTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard !Task.isCancelled else { return }
            await self?.reload()
        }
    }
}

/// Status readout for a session row — the server's authoritative fields
/// (api.md §4.3): an active turn wins, then the latest turn's status.
enum SessionRowStatus: Equatable {
    case waitingHuman
    case running
    case failed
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
            return .idle
        }
        return .noTurns
    }
}
