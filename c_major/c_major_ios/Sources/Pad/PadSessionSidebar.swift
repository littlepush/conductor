import SwiftUI

/// The left column's session list (web S2 sidebar): the server header with
/// its status, the search field, NEW SESSION, and the opened sessions ahead
/// of the full history. Selecting a row opens it in the center column —
/// rows push nothing (the shell owns the navigation).
struct PadSessionSidebar: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    @ObservedObject var preferences: PadPreferencesStore
    let onSelect: (String) -> Void
    let onNewSession: () -> Void
    let onOpenServers: () -> Void
    /// Raised to focus the search field (Command+F).
    let searchFocus: FocusState<Bool>.Binding

    @StateObject private var listModelHolder = SessionListModelHolder()

    private var listModel: SessionListModel? { listModelHolder.model }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            if let server = manager.activeServer, let listModel {
                searchField
                newSessionButton
                if let error = listModel.error {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(.red)
                        .padding(.horizontal, 12)
                }
                sessionList(server: server, listModel: listModel)
            } else {
                Text("No connection selected. Open Servers to pick one.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .padding(12)
                Spacer()
            }
        }
        .onAppear {
            listModelHolder.bind(manager: manager)
        }
        .task {
            guard let listModel else { return }
            listModel.start()
            await listModel.reload()
        }
    }

    // MARK: - Pieces

    private var header: some View {
        HStack(spacing: 8) {
            if let server = manager.activeServer {
                Circle()
                    .fill(connectedColor)
                    .frame(width: 8, height: 8)
                VStack(alignment: .leading, spacing: 0) {
                    Text(server.name)
                        .font(.subheadline.weight(.semibold))
                        .lineLimit(1)
                    Text(server.baseURL)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            } else {
                Text("Conductor")
                    .font(.subheadline.weight(.semibold))
            }
            Spacer()
            Button {
                onOpenServers()
            } label: {
                Image(systemName: "server.rack")
                    .frame(width: 32, height: 32)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Manage servers")
        }
        .padding(.horizontal, 12)
        .frame(minHeight: PadShellMetrics.columnHeaderHeight)
    }

    private var connectedColor: Color {
        switch listModel?.connected {
        case .some(true): return .green
        case .some(false): return .orange
        case nil: return .orange
        }
    }

    private var searchField: some View {
        TextField("Search all sessions", text: listModelHolder.searchBinding)
            .focused(searchFocus)
            .textFieldStyle(.roundedBorder)
            .font(.subheadline)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .padding(.horizontal, 12)
            .padding(.bottom, 8)
    }

    private var newSessionButton: some View {
        Button {
            if manager.activeServer != nil {
                onNewSession()
            }
        } label: {
            Label("New Session", systemImage: "plus")
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
        }
        .buttonStyle(.borderedProminent)
        .disabled(manager.activeServer == nil)
        .padding(.horizontal, 12)
        .padding(.bottom, 10)
    }

    private func sessionList(server: ServerConnection, listModel: SessionListModel) -> some View {
        List {
            if listModel.rows.isEmpty && !listModel.isLoading {
                Text(listModelHolder.searchBinding.wrappedValue.isEmpty
                        ? "No sessions yet. Create the first one."
                        : "No sessions match the search.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            let opened = listModel.rows.filter { $0.openedAt != nil }
            if !opened.isEmpty {
                Section("Opened") {
                    ForEach(opened) { row in
                        rowView(row)
                    }
                }
            }
            Section(opened.isEmpty ? "Sessions" : "All sessions") {
                let rest = listModel.rows.filter { $0.openedAt == nil }
                ForEach(rest) { row in
                    rowView(row)
                }
                if !listModel.rows.isEmpty && listModel.rows.count < listModel.total {
                    Button("Load more") {
                        Task { await listModel.loadMore() }
                    }
                    .font(.footnote)
                }
            }
        }
        .listStyle(.sidebar)
        .refreshable {
            await listModel.reload()
        }
    }

    private func rowView(_ row: SessionListModel.Row) -> some View {
        Button {
            onSelect(row.session.sessionID)
        } label: {
            SessionRowView(row: row)
        }
        .buttonStyle(.plain)
        .contextMenu {
            if row.openedAt != nil {
                Button(role: .destructive) {
                    Task { await listModel?.removeFromOpened(row.session.sessionID) }
                } label: {
                    Label("Close opened session", systemImage: "xmark.circle")
                }
            }
        }
    }
}
