import Combine
import SwiftUI
import UIKit

/// The compact session entry page used by iPhone and narrow iPad windows.
/// It shows only sessions currently opened on the server. Full history and
/// server-side search live on the separate Open session page.
struct SessionHomeView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    @StateObject private var listModelHolder = SessionListModelHolder()
    @State private var showingServers = false
    @State private var showingNewSession = false
    @State private var showingHistory = false
    @State private var consoleSessionID: String?
    var onOpenSession: ((String) -> Void)? = nil
    var compactPadSettingsAction: (() -> Void)? = nil
    var readingPositionForSession: ((String) -> TimelineReadingPosition?)? = nil
    var onReadingPositionChanged: ((String, TimelineReadingPosition) -> Void)? = nil

    @Environment(\.skinPalette) private var palette

    private var listModel: SessionListModel? { listModelHolder.model }

    private var openedRows: [SessionListModel.Row] {
        sortOpenedByLastInputDesc(listModel?.rows.filter { $0.openedAt != nil } ?? [])
    }

    var body: some View {
        Group {
            if let server = manager.activeServer, let listModel {
                content(server: server, listModel: listModel)
            } else {
                Text("No connection selected. Open Servers to pick one.")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button {
                    showingServers = true
                } label: {
                    Image(systemName: "chevron.left")
                        .frame(width: 44, height: 44)
                }
                .accessibilityLabel("Manage servers")
            }
            ToolbarItem(placement: .primaryAction) {
                Button {
                    if manager.activeServer != nil {
                        showingNewSession = true
                    }
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 21, weight: .regular))
                        .frame(width: 40, height: 40)
                        .overlay(Circle().stroke(palette.color(.metadataText), lineWidth: 1))
                }
                .disabled(manager.activeServer == nil)
                .accessibilityLabel("New session")
            }
        }
        .sheet(isPresented: $showingServers) {
            NavigationStack {
                ConnectionListView(manager: manager, conductor: services.conductor)
            }
            .environment(\.skinPalette, palette)
            .preferredColorScheme(palette.preferredColorScheme)
        }
        .navigationDestination(isPresented: $showingNewSession) {
            if let server = manager.activeServer {
                NewSessionView(
                    server: server,
                    credential: manager.credential(for: server),
                    draftStore: services.draftStore,
                    recentWorkdirs: services.recentWorkdirs,
                    uploader: services.uploader
                )
            }
        }
        .navigationDestination(isPresented: $showingHistory) {
            OpenSessionView(manager: manager) { sessionID in
                showingHistory = false
                DispatchQueue.main.async {
                    openConsole(sessionID)
                }
            }
        }
        .navigationDestination(item: $consoleSessionID) { sessionID in
            if let server = manager.activeServer {
                SessionConsoleView(
                    server: server,
                    credential: manager.credential(for: server),
                    sessionID: sessionID,
                    draftStore: services.draftStore,
                    uploader: services.uploader,
                    savedReadingPosition: readingPositionForSession?(sessionID),
                    onReadingPositionChanged: { position in
                        onReadingPositionChanged?(sessionID, position)
                    },
                    compactPadSettingsAction: compactPadSettingsAction
                )
            }
        }
        .onAppear {
            listModelHolder.bind(manager: manager)
        }
        .onDisappear {
            listModelHolder.stop()
        }
    }

    @ViewBuilder
    private func content(server: ServerConnection, listModel: SessionListModel) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Sessions")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.primaryText))
                .padding(.horizontal, 16)

            if openedRows.isEmpty && !listModel.isLoading && listModel.error == nil {
                emptyState
            } else {
                openedContent(listModel: listModel)
            }
        }
        .safeAreaInset(edge: .bottom) {
            connectionBar(server: server, listModel: listModel)
        }
    }

    private func openedContent(listModel: SessionListModel) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                findSessionButton
                    .padding(.top, 16)
                    .padding(.bottom, 28)

                if let error = listModel.error {
                    CampusErrorBanner(title: error)
                        .padding(.bottom, 20)
                }

                if !openedRows.isEmpty {
                    CampusSectionHeader(title: "Opened")
                        .padding(.bottom, 10)
                    VStack(spacing: 2) {
                        ForEach(openedRows) { row in
                            SessionEntryRow(row: row, showsStatus: true) {
                                openConsole(row.session.sessionID)
                            }
                        }
                    }
                }

                Button {
                    showingHistory = true
                } label: {
                    HStack(spacing: 12) {
                        Image(systemName: "archivebox")
                            .font(.system(size: 15))
                            .frame(width: 18)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Open session")
                                .campusTextStyle(.body)
                            Text("Browse all sessions on \(manager.activeServer?.name ?? "the server")")
                                .campusTextStyle(.caption)
                                .foregroundStyle(palette.color(.secondaryText))
                        }
                        Spacer()
                        Image(systemName: "chevron.right")
                            .font(.caption)
                            .foregroundStyle(palette.color(.metadataText))
                    }
                    .foregroundStyle(palette.color(.primaryText))
                    .frame(minHeight: 54)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.top, 10)
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 40)
        }
        .scrollIndicators(.hidden)
        .refreshable {
            await listModel.reload()
        }
    }

    private var emptyState: some View {
        VStack(spacing: 12) {
            Spacer()
            Image(systemName: "archivebox")
                .font(.system(size: 52, weight: .light))
                .foregroundStyle(palette.color(.metadataText))
            Text("No open sessions")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.primaryText))
            Text("Start a session in a working directory, or reopen one from history.")
                .campusTextStyle(.body)
                .foregroundStyle(palette.color(.secondaryText))
                .multilineTextAlignment(.center)
                .frame(maxWidth: 300)
                .padding(.bottom, 22)
            CampusButton(title: "New session", systemImage: "plus", style: .secondary) {
                showingNewSession = true
            }
            .frame(maxWidth: 260)
            CampusButton(title: "Open session", systemImage: "folder", style: .secondary) {
                showingHistory = true
            }
            .frame(maxWidth: 260)
            Spacer()
        }
        .padding(.horizontal, 16)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var findSessionButton: some View {
        Button {
            showingHistory = true
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "magnifyingglass")
                Text("Find a session")
                Spacer()
            }
            .campusTextStyle(.caption)
            .foregroundStyle(palette.color(.secondaryText))
            .padding(.horizontal, 12)
            .frame(minHeight: 44)
            .background(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(palette.color(.fieldBackground))
            )
        }
        .buttonStyle(.plain)
    }

    private func connectionBar(
        server: ServerConnection,
        listModel: SessionListModel
    ) -> some View {
        HStack(spacing: 12) {
            Image(systemName: "server.rack")
                .foregroundStyle(palette.color(.secondaryText))
            VStack(alignment: .leading, spacing: 2) {
                Text(server.name)
                    .campusTextStyle(.control)
                    .foregroundStyle(palette.color(.primaryText))
                Text(listModel.connected ? "Connected" : "Connecting")
                    .campusTextStyle(.caption)
                    .foregroundStyle(
                        listModel.connected ? palette.color(.success) : palette.color(.waiting)
                    )
            }
            Spacer()
            Text("Pull to refresh")
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.secondaryText))
        }
        .padding(.horizontal, 24)
        .frame(height: 98)
        .background(palette.color(.navigationBackground))
    }

    private func openConsole(_ sessionID: String) {
        consoleSessionID = sessionID
        onOpenSession?(sessionID)
    }
}

/// Full session history and server-side search. It is a separate page so
/// returning restores the compact page's opened list and position.
private struct OpenSessionView: View {
    @ObservedObject var manager: ConnectionManager
    let onOpen: (String) -> Void

    @StateObject private var holder = SessionListModelHolder()
    @Environment(\.skinPalette) private var palette
    @Environment(\.dismiss) private var dismiss
    @FocusState private var searchFocused: Bool

    private var model: SessionListModel? { holder.model }
    private var historyRows: [SessionListModel.Row] {
        sessionRowsForOpenPage(model?.rows ?? [], isSearching: isSearching)
    }
    private var isSearching: Bool {
        !holder.search.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if isPhone {
                        Color.clear.frame(height: 135)
                    } else {
                        Text("Open session")
                            .campusTextStyle(.sessionTitle)
                            .foregroundStyle(palette.color(.primaryText))
                            .padding(.bottom, 28)
                    }

                searchField
                    .padding(.bottom, 34)

                CampusSectionHeader(title: isSearching ? "Search results" : "Recent sessions")
                    .padding(.bottom, 12)

                if let error = model?.error {
                    CampusErrorBanner(title: error)
                        .padding(.bottom, 18)
                }

                if historyRows.isEmpty && model?.isLoading == false && model?.error == nil {
                    emptySearchState
                } else {
                    VStack(spacing: 2) {
                        ForEach(historyRows) { row in
                            SessionEntryRow(
                                row: row,
                                showsStatus: false,
                                selected: row.id == historyRows.first?.id
                            ) {
                                onOpen(row.session.sessionID)
                            }
                        }
                    }
                }

                if model?.canLoadMore == true {
                    CampusButton(title: "Load more", systemImage: "arrow.down", style: .quiet) {
                        Task { await model?.loadMore() }
                    }
                    .padding(.top, 12)
                }
                }
                .frame(maxWidth: 640, alignment: .leading)
                .padding(.horizontal, 16)
                .padding(.bottom, 48)
                .frame(maxWidth: .infinity)
            }
            .scrollIndicators(.hidden)

            if isPhone {
                CampusPhonePageHeader(title: "Open session") {
                    dismiss()
                }
            }
        }
        .ignoresSafeArea(.container, edges: isPhone ? .top : [])
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .campusNavigationBarHidden(isPhone)
        .onAppear {
            holder.bind(manager: manager)
        }
        .onDisappear {
            holder.clearSearch()
            holder.stop()
        }
    }

    private var isPhone: Bool {
        UIDevice.current.userInterfaceIdiom == .phone
    }

    private var searchField: some View {
        HStack(spacing: 10) {
            Image(systemName: "magnifyingglass")
                .foregroundStyle(palette.color(.secondaryText))
            TextField("Search all sessions", text: holder.searchBinding)
                .textFieldStyle(.plain)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                .focused($searchFocused)
            if isSearching {
                Button {
                    holder.searchBinding.wrappedValue = ""
                } label: {
                    Image(systemName: "xmark")
                        .frame(width: 32, height: 32)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear search")
            }
        }
        .campusTextStyle(.body)
        .foregroundStyle(palette.color(.primaryText))
        .padding(.horizontal, 12)
        .frame(minHeight: 44)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(palette.color(.fieldBackground))
        )
    }

    private var emptySearchState: some View {
        VStack(alignment: .leading, spacing: 26) {
            Text(isSearching ? "No sessions match “\(holder.search)”." : "No session history yet.")
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.secondaryText))
                .frame(maxWidth: .infinity)
                .padding(.vertical, 32)
            if isSearching {
                CampusButton(title: "Clear search", systemImage: "trash", style: .secondary) {
                    holder.searchBinding.wrappedValue = ""
                }
            }
        }
    }
}

/// The recent list excludes sessions already open on the server. Search
/// results include every server match because the field promises to
/// search all sessions.
func sessionRowsForOpenPage(
    _ rows: [SessionListModel.Row],
    isSearching: Bool
) -> [SessionListModel.Row] {
    isSearching ? rows : rows.filter { $0.openedAt == nil }
}

/// One entry row shared by the opened list and the history page.
private struct SessionEntryRow: View {
    let row: SessionListModel.Row
    let showsStatus: Bool
    var selected = false
    let action: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Button(action: action) {
            HStack(spacing: 10) {
                Image(systemName: "archivebox")
                    .font(.system(size: 14))
                    .foregroundStyle(palette.color(.secondaryText))
                    .frame(width: 16)
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.session.title.isEmpty ? "(untitled)" : row.session.title)
                        .campusTextStyle(.body)
                        .foregroundStyle(palette.color(.primaryText))
                        .lineLimit(1)
                    Text(metadata)
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.secondaryText))
                        .lineLimit(1)
                }
                Spacer(minLength: 8)
                Text(showsStatus ? statusText : historyDate)
                    .campusTextStyle(.caption)
                    .foregroundStyle(showsStatus ? statusColor : palette.color(.secondaryText))
            }
            .frame(minHeight: 54)
            .contentShape(Rectangle())
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(selected ? palette.color(.selectedBackground) : .clear)
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Open session \(row.session.title)")
    }

    private var metadata: String {
        let provider = sessionProviderLabel(row.session)
        let directory = workdirShortName(row.session.defaultWorkdir ?? "")
        return directory.isEmpty ? provider : "\(provider) / \(directory)"
    }

    private var statusText: String {
        switch SessionRowStatus.of(row.session) {
        case .waitingHuman: "Waiting"
        case .running: "Running"
        case .failed: "Failed"
        case .idle: "Completed"
        case .noTurns: "Ready"
        }
    }

    private var statusColor: Color {
        switch SessionRowStatus.of(row.session) {
        case .waitingHuman: palette.color(.waiting)
        case .running: palette.color(.activeText)
        case .failed: palette.color(.failure)
        case .idle, .noTurns: palette.color(.success)
        }
    }

    private var historyDate: String {
        let timestamp = row.session.lastTurnCreatedAt ?? row.session.updatedAt
        guard let date = PodiumTimestamp.parse(timestamp) else { return "" }
        return date.formatted(.dateTime.month(.abbreviated).day())
    }
}

/// Keeps the session list model alive while compact pages are pushed and
/// rebinds it when the active server changes.
@MainActor
final class SessionListModelHolder: ObservableObject {
    @Published private(set) var model: SessionListModel?
    @Published var search = ""
    private var boundServerID: UUID?
    private var managerSubscription: AnyCancellable?
    private var modelSubscription: AnyCancellable?
    private let session: URLSession

    init(session: URLSession = .shared) {
        self.session = session
    }

    var searchBinding: Binding<String> {
        Binding(
            get: { self.search },
            set: { newValue in
                self.search = newValue
                self.model?.searchText = newValue
            }
        )
    }

    func clearSearch() {
        search = ""
        model?.searchText = ""
    }

    func stop() {
        model?.stop()
    }

    func bind(manager: ConnectionManager) {
        if managerSubscription == nil {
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
                server: server,
                credential: manager.credential(for: server),
                session: session
            )
            model = newModel
            boundServerID = server.id
            search = ""
            modelSubscription = newModel.objectWillChange.sink { [weak self] _ in
                self?.objectWillChange.send()
            }
            newModel.start()
            Task { await newModel.reload() }
            return
        }
        model?.start()
        Task { await model?.reload() }
    }
}
