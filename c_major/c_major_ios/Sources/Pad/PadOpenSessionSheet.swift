import SwiftUI

/// The iPad's open-session sheet, the native form of the web's S1 modal
/// (designs/web/navigation.md「S1 打开会话弹窗」): one sheet with a NEW
/// SESSION tab (the creation form) and an OPEN HISTORY tab. The sidebar
/// lists only opened sessions, so this sheet is also the way back to any
/// session on the server.
struct PadOpenSessionSheet: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    let palette: SkinPalette
    /// Opens a picked session: the sheet closes and the shell selects it.
    let onOpenSession: (String) -> Void

    enum Tab: Hashable {
        case new
        case history
    }

    @State private var tab: Tab = .new
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Picker("Mode", selection: $tab) {
                    Text("NEW SESSION").tag(Tab.new)
                    Text("OPEN HISTORY").tag(Tab.history)
                }
                .pickerStyle(.segmented)
                .font(WebFont.mono(11, weight: .semibold))
                .padding(12)
                if let server = manager.activeServer {
                    if tab == .new {
                        NewSessionView(
                            server: server,
                            credential: manager.credential(for: server),
                            draftStore: services.draftStore,
                            recentWorkdirs: services.recentWorkdirs,
                            uploader: services.uploader
                        )
                    } else {
                        PadHistoryListView(
                            server: server,
                            credential: manager.credential(for: server),
                            palette: palette,
                            onOpen: { sessionID in
                                dismiss()
                                onOpenSession(sessionID)
                            }
                        )
                    }
                } else {
                    Text("No connection selected.")
                        .font(WebFont.body(13))
                        .foregroundStyle(palette.color(.textSecondary))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            .navigationTitle("Conductor")
            .navigationBarTitleDisplayMode(.inline)
        }
        .preferredColorScheme(palette.preferredColorScheme)
        .tint(palette.color(.accent))
    }
}

/// The OPEN HISTORY tab (navigation.md S1 历史页): the five most recent
/// reopenable sessions — the request asks for 5 + openedCount rows and the
/// result excludes the sessions the server reports as opened — plus a
/// server-side debounced search, a total footnote, a row-end ✕ that
/// deletes the session on the server (an in-flight turn is rejected with a
/// 409 and surfaces as a light note), and OPEN SELECTED (Return) opening
/// the picked row — the first row when nothing is picked.
struct PadHistoryListView: View {
    let server: ServerConnection
    let credential: PodiumCredential
    let palette: SkinPalette
    let onOpen: (String) -> Void

    @State private var query = ""
    @State private var rows: [SessionItem] = []
    @State private var total = 0
    @State private var error: String?
    @State private var isLoading = false
    /// The server's opened-session ids — the history page excludes them
    /// (those sessions already sit in the sidebar).
    @State private var openedSessionIDs: Set<String> = []
    /// Monotonic load token: only the newest-started load may apply its
    /// result, so a late failure or response from an older search, a
    /// refresh or a post-delete reload never overwrites current content.
    @State private var loadGeneration = 0
    /// The query the displayed rows belong to. During the debounce wait
    /// after a keystroke the rows still belong to the previous query —
    /// OPEN SELECTED must not act on them.
    @State private var loadedQuery = ""
    /// The explicitly picked row; OPEN SELECTED falls back to the first.
    @State private var selectedID: String?
    @State private var pendingDelete: SessionItem?
    @State private var confirmingDelete = false
    /// The light note a rejected delete leaves (web: 409 → 轻提示).
    @State private var deleteError: String?

    private static let defaultLimit = 5
    /// The web's search debounce.
    private let debounceNanos: UInt64 = 250_000_000

    private var repository: SessionRepository {
        SessionRepository(client: PodiumClient(
            baseURL: URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!,
            auth: credential, timeout: 10
        ))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                searchField
                if let deleteError {
                    Label(deleteError, systemImage: "exclamationmark.triangle")
                        .font(WebFont.body(12))
                        .foregroundStyle(palette.color(.warn))
                }
                if let error {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(WebFont.body(12))
                        .foregroundStyle(palette.color(.err))
                }
                if rows.isEmpty && !isLoading && error == nil {
                    // Web: server has sessions, nothing is being searched,
                    // yet every row was filtered out — they are all open.
                    Text(emptyStateText)
                        .font(WebFont.mono(10.5, weight: .bold))
                        .tracking(1)
                        .foregroundStyle(palette.color(.textSecondary))
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 24)
                }
                ForEach(rows) { row in
                    SessionListRow(
                        row: SessionListModel.Row(session: row, openedAt: nil),
                        selected: row.sessionID == selectedID,
                        palette: palette,
                        onTap: { selectedID = row.sessionID },
                        onDelete: {
                            pendingDelete = row
                            confirmingDelete = true
                        }
                    )
                }
                // The web's footnote: the list is capped; the search
                // reaches the rest.
                Text("\(total) sessions on the server")
                    .font(WebFont.mono(9.5))
                    .foregroundStyle(palette.color(.textDim))
                    .frame(maxWidth: .infinity)
                    .padding(.top, 2)
                Button {
                    openSelected()
                } label: {
                    Text("OPEN SELECTED")
                        .font(WebFont.mono(11, weight: .semibold))
                        .tracking(2)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 9)
                        .background(
                            palette.color(.accentSoft),
                            in: RoundedRectangle(cornerRadius: 8)
                        )
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(rows.isEmpty || loadedQuery != query.trimmingCharacters(in: .whitespaces))
                .keyboardShortcut(.return)
                .accessibilityLabel("Open selected session")
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 12)
        }
        .refreshable { await load() }
        .task(id: query) {
            // The server-side search is debounced (web: 250 ms).
            try? await Task.sleep(nanoseconds: debounceNanos)
            guard !Task.isCancelled else { return }
            await load()
        }
        .confirmationDialog(
            "Delete this session?",
            isPresented: $confirmingDelete,
            titleVisibility: .visible
        ) {
            Button("Delete permanently", role: .destructive) {
                Task { await deleteConfirmed() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("\"\(pendingDelete?.title ?? "")\" will be deleted on the server. This cannot be undone.")
        }
    }

    private var searchField: some View {
        TextField("Search all sessions…", text: $query)
            .font(WebFont.mono(11))
            .foregroundStyle(palette.color(.textPrimary))
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .textFieldStyle(.roundedBorder)
            .submitLabel(.search)
    }

    private var isSearching: Bool {
        !query.trimmingCharacters(in: .whitespaces).isEmpty
    }

    private var emptyStateText: String {
        if isSearching { return "NO SESSIONS MATCH THE SEARCH" }
        if total > 0 { return "EVERY SESSION IS ALREADY OPEN" }
        return "NO SESSIONS ON THE SERVER"
    }

    private func openSelected() {
        // The displayed rows must belong to the current query: during the
        // debounce wait they still belong to the previous one, and opening
        // from them would ignore what was just typed. Refresh immediately
        // instead; the next press opens from the fresh rows.
        guard loadedQuery == query.trimmingCharacters(in: .whitespacesAndNewlines) else {
            Task { await load() }
            return
        }
        // The picked row must still be in the current results: a stale id
        // (search changed, row deleted) falls back to the first row, like
        // the web's no-explicit-selection rule.
        if let selected = selectedID, rows.contains(where: { $0.sessionID == selected }) {
            onOpen(selected)
        } else if let first = rows.first {
            onOpen(first.sessionID)
        }
    }

    private func load() async {
        loadGeneration += 1
        let generation = loadGeneration
        let requestQuery = query.trimmingCharacters(in: .whitespacesAndNewlines)
        isLoading = true
        defer {
            // Only the newest load owns the loading flag: an older load
            // exiting late has already lost its right to update anything,
            // so it must not keep the flag up either — the newer load's
            // own exit clears it.
            if generation == loadGeneration {
                isLoading = false
            }
        }
        do {
            // The opened list is fetched first so the sessions request can
            // ask for enough rows that five reopenable ones survive the
            // opened filter (web: HISTORY_LIMIT + openedCount).
            let opened = try await repository.openedSessions()
            guard generation == loadGeneration else { return }
            openedSessionIDs = Set(opened.items.map { $0.sessionID })
            let page = try await repository.listSessions(
                limit: Self.defaultLimit + openedSessionIDs.count,
                offset: 0,
                query: requestQuery.isEmpty ? nil : requestQuery
            )
            guard generation == loadGeneration else { return }
            rows = historyRows(from: page.items, openedIDs: openedSessionIDs)
            total = page.total
            loadedQuery = requestQuery
            error = nil
            // A selection that fell out of the current results (search
            // changed, row deleted) no longer drives OPEN SELECTED.
            if let selected = selectedID, !rows.contains(where: { $0.sessionID == selected }) {
                selectedID = nil
            }
        } catch {
            guard generation == loadGeneration else { return }
            // Keep the previous rows; show the reason.
            self.error = (error as? LocalizedError)?.errorDescription
                ?? "Loading the session history failed."
        }
    }

    private func deleteConfirmed() async {
        guard let target = pendingDelete else { return }
        do {
            try await repository.deleteSession(sessionID: target.sessionID)
            deleteError = nil
            if selectedID == target.sessionID {
                selectedID = nil
            }
            pendingDelete = nil
            // The server's delete notification refreshes the sidebar; this
            // list reloads here (its generation check drops stale loads).
            await load()
        } catch {
            // Light note, no dialog: an in-flight turn makes the server
            // refuse with 409, among other failures.
            deleteError = (error as? LocalizedError)?.errorDescription
                ?? "Deleting the session failed."
        }
    }
}

/// The history page's row rule (OpenSessionModal.tsx): the server page
/// still contains opened sessions, so they are excluded and the list is
/// capped at the most recent reopenable entries.
func historyRows(
    from items: [SessionItem], openedIDs: Set<String>, limit: Int = 5
) -> [SessionItem] {
    Array(items.filter { !openedIDs.contains($0.sessionID) }.prefix(limit))
}
