import Combine
import SwiftUI

/// The session home (design §3.2 "会话首页", mobile M2.14): opened sessions
/// first, then the full history with server-side search (`?q=`), status
/// badges straight from the server fields, pull-to-refresh and the
/// new-session entry. The connection management entry stays here.
struct SessionHomeView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    @StateObject private var listModelHolder = SessionListModelHolder()
    @State private var showingServers = false
    @State private var showingNewSession = false
    /// The console session pushed from a row tap (programmatic navigation —
    /// a `NavigationLink` would push without the container ever learning
    /// which session opened).
    @State private var consoleSessionID: String?
    /// Reports every row-tapped session upward (iPhone: unused; iPad narrow
    /// window: the shell follows the session so widening reopens it).
    var onOpenSession: ((String) -> Void)? = nil

    @Environment(\.skinPalette) private var palette

    private var listModel: SessionListModel? { listModelHolder.model }

    var body: some View {
        Group {
            if let server = manager.activeServer, let listModel {
                content(server: server, listModel: listModel)
            } else {
                Text("No connection selected. Open Servers to pick one.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .navigationDestination(item: $consoleSessionID) { sessionID in
            if let server = manager.activeServer {
                SessionConsoleView(
                    server: server,
                    credential: manager.credential(for: server),
                    sessionID: sessionID,
                    draftStore: services.draftStore,
                    uploader: services.uploader
                )
            }
        }
        .navigationTitle(manager.activeServer?.name ?? "Conductor")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button {
                    if manager.activeServer != nil {
                        showingNewSession = true
                    }
                } label: {
                    Label("New session", systemImage: "plus")
                }
                .disabled(manager.activeServer == nil)
            }
            ToolbarItem(placement: .secondaryAction) {
                Button {
                    showingServers = true
                } label: {
                    Label("Servers", systemImage: "server.rack")
                }
            }
        }
        .sheet(isPresented: $showingServers) {
            NavigationStack {
                ConnectionListView(manager: manager, conductor: services.conductor)
            }
        }
        .navigationDestination(isPresented: $showingNewSession) {
            if let server = manager.activeServer {
                NewSessionView(
                    server: server,
                    credential: manager.credential(for: server),
                    draftStore: services.draftStore,
                    uploader: services.uploader
                )
            }
        }
        .onAppear {
            listModelHolder.bind(manager: manager)
        }
    }

    @ViewBuilder
    private func content(server: ServerConnection, listModel: SessionListModel) -> some View {
        List {
            Section {
                TextField("Search all sessions", text: listModelHolder.searchBinding)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
            }
            if let error = listModel.error {
                Section {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.err))
                }
            }
            let opened = listModel.rows.filter { $0.openedAt != nil }
            let rest = listModel.rows.filter { $0.openedAt == nil }
            if !opened.isEmpty {
                Section("Opened") {
                    ForEach(opened) { row in
                        rowView(row)
                    }
                }
            }
            Section(opened.isEmpty ? "Sessions" : "All sessions") {
                if listModel.rows.isEmpty && !listModel.isLoading {
                    Text(searchIsEmpty ? "No sessions match the search." : "No sessions yet. Create the first one.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
                ForEach(rest) { row in
                    rowView(row)
                }
                // Keyed off the paging progress, not the row count: rows
                // also carry the opened sessions pulled outside the pages,
                // which do not count toward `total` — comparing counts
                // would hide the button while unopened pages remain.
                if listModel.canLoadMore {
                    Button("Load more") {
                        Task { await listModel.loadMore() }
                    }
                }
            }
            Section {
                serverSummary(server, listModel: listModel)
            }
        }
        .refreshable {
            await listModel.reload()
        }
        .onDisappear {
            // Keep the list model alive but stop its socket while away.
            listModel.stop()
        }
    }

    private var searchIsEmpty: Bool {
        !listModelHolder.searchBinding.wrappedValue.trimmingCharacters(in: .whitespaces).isEmpty
    }

    @ViewBuilder
    private func rowView(_ row: SessionListModel.Row) -> some View {
        if let server = manager.activeServer {
            Button {
                consoleSessionID = row.session.sessionID
                onOpenSession?(row.session.sessionID)
            } label: {
                SessionRowView(row: row)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .swipeActions(edge: .trailing) {
                if row.openedAt != nil {
                    Button(role: .destructive) {
                        Task { await listModel?.removeFromOpened(row.session.sessionID) }
                    } label: {
                        Label("Close", systemImage: "xmark.circle")
                    }
                }
            }
        }
    }

    private func serverSummary(_ server: ServerConnection, listModel: SessionListModel) -> some View {
        HStack(spacing: 8) {
            Circle()
                .fill(listModel.connected ? palette.color(.ok) : palette.color(.warn))
                .frame(width: 8, height: 8)
            VStack(alignment: .leading, spacing: 2) {
                Text(server.name)
                    .font(.footnote.weight(.medium))
                Text(server.baseURL)
                    .font(.caption2)
                    .foregroundStyle(palette.color(.textSecondary))
                    .textSelection(.enabled)
            }
            Spacer()
            Button {
                showingServers = true
            } label: {
                Text("Servers")
                    .font(.footnote)
            }
        }
    }
}

/// One session row: title, status badge and the last-input time.
struct SessionRowView: View {
    let row: SessionListModel.Row

    @Environment(\.skinPalette) private var palette

    var body: some View {
        HStack(spacing: 10) {
            statusDot
            VStack(alignment: .leading, spacing: 2) {
                Text(row.session.title.isEmpty ? "(untitled)" : row.session.title)
                    .font(.subheadline.weight(.medium))
                    .lineLimit(1)
                HStack(spacing: 4) {
                    if let provider = row.session.defaultProvider {
                        Text(provider)
                    } else if let template = row.session.firstTemplateName {
                        Text(template)
                    } else {
                        Text("—")
                    }
                    Text("·")
                    Text(lastInputText)
                }
                .font(.caption2)
                .foregroundStyle(palette.color(.textSecondary))
            }
            Spacer()
            if row.openedAt != nil {
                Image(systemName: "pin.fill")
                    .font(.caption2)
                    .foregroundStyle(palette.color(.textSecondary))
                    .accessibilityLabel("Opened")
            }
        }
        .padding(.vertical, 2)
    }

    @ViewBuilder
    private var statusDot: some View {
        let status = SessionRowStatus.of(row.session)
        Circle()
            .fill(color(of: status))
            .frame(width: 9, height: 9)
            .overlay {
                if status == .waitingHuman {
                    Circle().stroke(color(of: status), lineWidth: 1).opacity(0.6)
                }
            }
            .accessibilityLabel(accessibility(of: status))
    }

    private func color(of status: SessionRowStatus) -> Color {
        switch status {
        case .waitingHuman: return palette.color(.warn)
        case .running: return palette.color(.info)
        case .failed: return palette.color(.err)
        case .idle: return palette.color(.ok)
        case .noTurns: return palette.color(.textSecondary)
        }
    }

    private func accessibility(of status: SessionRowStatus) -> String {
        switch status {
        case .waitingHuman: return "Waiting for you"
        case .running: return "Running"
        case .failed: return "Failed"
        case .idle: return "Idle"
        case .noTurns: return "No turns yet"
        }
    }

    private var lastInputText: String {
        let time = row.session.lastTurnCreatedAt ?? row.session.createdAt
        // Show the date part only; exact times live in the console.
        return String(time.prefix(10))
    }
}

/// Holds the `SessionListModel` for the home screen across renders, bound
/// to the active server. A class wrapper keeps `@StateObject` semantics
/// while the server can change.
///
/// The holder owns the binding lifecycle: it follows the manager's own
/// change notifications (so a server switch rebinds even when no view
/// re-enters `onAppear`), forwards the list model's change notifications
/// (so the views see row and error updates), starts plus reloads every
/// freshly bound model (so a rebound model connects without waiting for a
/// view-level `.task` that only runs once), and restarts a model the page
/// stopped on disappearing when the user comes back.
@MainActor
final class SessionListModelHolder: ObservableObject {
    @Published private(set) var model: SessionListModel?
    @Published var search = ""
    private var boundServerID: UUID?
    private var managerSubscription: AnyCancellable?
    private var modelSubscription: AnyCancellable?
    /// Injectable so tests route requests through a mock protocol.
    private let session: URLSession

    init(session: URLSession = .shared) {
        self.session = session
    }

    /// The search field binding: writes flow into the list model, which
    /// debounces and reloads with the server-side `q` filter.
    var searchBinding: Binding<String> {
        Binding(
            get: { self.search },
            set: { newValue in
                self.search = newValue
                self.model?.searchText = newValue
            }
        )
    }

    func bind(manager: ConnectionManager) {
        if managerSubscription == nil {
            // `objectWillChange` fires before the manager's properties land,
            // so the callback still reads the previous active server; the
            // rebind therefore runs on the next tick, after the write.
            managerSubscription = manager.objectWillChange.sink { [weak self, weak manager] _ in
                guard let self, let manager else { return }
                DispatchQueue.main.async { [weak self] in
                    self?.bind(manager: manager)
                }
            }
        }
        rebindIfNeeded(manager: manager)
    }

    private func rebindIfNeeded(manager: ConnectionManager) {
        guard let server = manager.activeServer else { return }
        if model == nil || boundServerID != server.id {
            model?.stop()
            let newModel = SessionListModel(
                server: server, credential: manager.credential(for: server), session: session
            )
            model = newModel
            boundServerID = server.id
            // Row, error and status updates reach the views through this
            // forwarding — the model is nested, so SwiftUI alone never sees it.
            modelSubscription = newModel.objectWillChange.sink { [weak self] _ in
                self?.objectWillChange.send()
            }
            newModel.start()
            Task { await newModel.reload() }
            return
        }
        // Same server as before: make sure the model is live again. The
        // home page stops its model on disappear, and returning must
        // restart the subscription — otherwise list changes that happened
        // while away never show up. `start()` is a no-op when the
        // subscription is already running; the reload refreshes the rows.
        model?.start()
        Task { await model?.reload() }
    }
}
