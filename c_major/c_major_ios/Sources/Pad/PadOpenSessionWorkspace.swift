import Foundation
import SwiftUI

/// The wide iPad session-history page from the Campus boards. It keeps the
/// session column visible, shows history and search in the reading column,
/// and previews the selected result before it is opened.
struct PadOpenSessionWorkspace: View {
    @ObservedObject var manager: ConnectionManager
    let palette: SkinPalette
    let onOpen: (String) -> Void

    @StateObject private var holder = SessionListModelHolder()
    @StateObject private var previewModel: PadOpenSessionPreviewModel
    @State private var selectedSessionID: String?

    init(
        manager: ConnectionManager,
        server: ServerConnection,
        credential: PodiumCredential,
        palette: SkinPalette,
        onOpen: @escaping (String) -> Void
    ) {
        self.manager = manager
        self.palette = palette
        self.onOpen = onOpen
        _previewModel = StateObject(wrappedValue: PadOpenSessionPreviewModel(
            server: server,
            credential: credential
        ))
    }

    private var model: SessionListModel? { holder.model }
    private var isSearching: Bool {
        !holder.search.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
    private var rows: [SessionListModel.Row] {
        sessionRowsForOpenPage(model?.rows ?? [], isSearching: isSearching)
    }
    private var selectedRow: SessionListModel.Row? {
        if let selectedSessionID,
           let selected = rows.first(where: { $0.id == selectedSessionID }) {
            return selected
        }
        return rows.first
    }

    var body: some View {
        HStack(spacing: 0) {
            historyColumn
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(palette.color(.contentBackground))

            previewColumn
                .frame(width: PadOpenSessionMetrics.previewColumnWidth)
                .frame(maxHeight: .infinity, alignment: .top)
                .background(palette.color(.contentBackground))
        }
        .onAppear {
            holder.bind(manager: manager)
        }
        .onDisappear {
            holder.clearSearch()
            holder.stop()
        }
        .onChange(of: rows.map(\.id)) { _, ids in
            if let selectedSessionID, ids.contains(selectedSessionID) {
                return
            }
            selectedSessionID = ids.first
        }
        .task(id: selectedRow?.id) {
            guard let sessionID = selectedRow?.id else {
                previewModel.clear()
                return
            }
            await previewModel.load(sessionID: sessionID)
        }
    }

    private var historyColumn: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text("\(manager.activeServer?.name ?? "Server")  /  Session history")
                    .font(NativeFont.mono(11))
                    .foregroundStyle(palette.color(.secondaryText))

                Text("Open session")
                    .campusTextStyle(.sessionTitle)
                    .foregroundStyle(palette.color(.primaryText))
                    .padding(.top, 10)

                searchField
                    .padding(.top, 44)

                CampusSectionHeader(title: isSearching ? "Search results" : "Recent sessions")
                    .padding(.top, 34)
                    .padding(.bottom, 12)

                if let error = model?.error {
                    CampusErrorBanner(title: error)
                        .padding(.bottom, 18)
                }

                if rows.isEmpty && model?.isLoading == false && model?.error == nil {
                    emptyState
                } else {
                    VStack(spacing: 2) {
                        ForEach(rows) { row in
                            PadOpenSessionRow(
                                row: row,
                                selected: row.id == selectedRow?.id,
                                palette: palette
                            ) {
                                selectedSessionID = row.id
                            }
                        }
                    }
                }

                if model?.canLoadMore == true {
                    CampusButton(title: "Load more", systemImage: nil, style: .quiet) {
                        Task { await model?.loadMore() }
                    }
                    .padding(.top, 12)
                }
            }
            .frame(width: PadOpenSessionMetrics.historyContentWidth, alignment: .leading)
            .padding(.top, PadOpenSessionMetrics.historyTopInset)
            .padding(.bottom, 48)
            .frame(maxWidth: .infinity, alignment: .center)
        }
        .scrollIndicators(.hidden)
        .refreshable {
            await model?.reload()
        }
    }

    private var searchField: some View {
        HStack(spacing: 10) {
            Image(systemName: "magnifyingglass")
                .foregroundStyle(palette.color(.secondaryText))
            TextField("Search all sessions", text: holder.searchBinding)
                .font(NativeFont.body(14))
                .foregroundStyle(palette.color(.primaryText))
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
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
        .padding(.horizontal, 12)
        .frame(minHeight: CampusControlMetrics.touchTarget)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(palette.color(.fieldBackground))
                .frame(height: PadOpenSessionMetrics.searchSurfaceHeight)
        )
    }

    private var emptyState: some View {
        VStack(alignment: .leading, spacing: 24) {
            Text(
                isSearching
                    ? "No sessions match “\(holder.search)”."
                    : "No session history yet."
            )
            .campusTextStyle(.caption)
            .foregroundStyle(palette.color(.secondaryText))
            .padding(.vertical, 32)

            if isSearching {
                CampusButton(title: "Clear search", systemImage: nil, style: .secondary) {
                    holder.searchBinding.wrappedValue = ""
                }
            }
        }
    }

    @ViewBuilder
    private var previewColumn: some View {
        if let selectedRow {
            VStack(alignment: .leading, spacing: 0) {
                Text(selectedRow.session.title.isEmpty ? "(untitled)" : selectedRow.session.title)
                    .campusTextStyle(.sessionTitle)
                    .foregroundStyle(palette.color(.primaryText))

                Text(metadata(selectedRow.session))
                    .font(NativeFont.mono(12))
                    .foregroundStyle(palette.color(.secondaryText))
                    .padding(.top, 12)

                CampusSectionHeader(title: "Last user message")
                    .padding(.top, 62)
                Text(previewModel.messageText ?? (previewModel.isLoading ? "Loading…" : "—"))
                    .campusTextStyle(.body)
                    .foregroundStyle(palette.color(.secondaryText))
                    .padding(.top, 16)
                    .lineLimit(6)

                CampusSectionHeader(title: "Latest turn")
                    .padding(.top, 62)
                Text(latestTurnText(selectedRow.session))
                    .campusTextStyle(.body)
                    .foregroundStyle(latestTurnColor(selectedRow.session))
                    .padding(.top, 16)

                Spacer()

                CampusButton(title: "Open session", systemImage: nil, style: .primary) {
                    onOpen(selectedRow.id)
                }
            }
            .padding(24)
            .frame(
                width: PadOpenSessionMetrics.previewCardWidth,
                height: PadOpenSessionMetrics.previewCardHeight,
                alignment: .topLeading
            )
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill(palette.color(.controlBackground))
            )
            .padding(.top, PadOpenSessionMetrics.previewTopInset)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func metadata(_ session: SessionItem) -> String {
        let provider = sessionProviderLabel(session)
        let directory = workdirShortName(session.defaultWorkdir ?? "")
        return directory.isEmpty ? provider : "\(provider)  /  \(directory)"
    }

    private func latestTurnText(_ session: SessionItem) -> String {
        if session.waitingHuman == true { return "Waiting for a response from you" }
        switch session.lastTurnStatus {
        case "running": return "Running"
        case "failed": return "Failed"
        case "completed": return "Completed"
        default: return "No turns yet"
        }
    }

    private func latestTurnColor(_ session: SessionItem) -> Color {
        if session.waitingHuman == true { return palette.color(.waiting) }
        switch session.lastTurnStatus {
        case "running": return palette.color(.activeText)
        case "failed": return palette.color(.failure)
        case "completed": return palette.color(.success)
        default: return palette.color(.secondaryText)
        }
    }
}

@MainActor
final class PadOpenSessionPreviewModel: ObservableObject {
    @Published private(set) var messageText: String?
    @Published private(set) var isLoading = false

    private let repository: SessionRepository
    private var loadGeneration = 0

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        session: URLSession = .shared
    ) {
        let baseURL = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        repository = SessionRepository(client: PodiumClient(
            baseURL: baseURL,
            auth: credential,
            timeout: 10,
            session: session
        ))
    }

    func clear() {
        loadGeneration += 1
        messageText = nil
        isLoading = false
    }

    func load(sessionID: String) async {
        loadGeneration += 1
        let generation = loadGeneration
        messageText = nil
        isLoading = true
        defer {
            if generation == loadGeneration {
                isLoading = false
            }
        }
        do {
            let message = try await repository.latestUserMessage(sessionID: sessionID)
            guard generation == loadGeneration, !Task.isCancelled else { return }
            messageText = message?.text
        } catch {
            guard generation == loadGeneration, !Task.isCancelled else { return }
            messageText = nil
        }
    }
}

enum PadOpenSessionMetrics {
    static let previewColumnWidth: CGFloat = 448
    static let historyContentWidth: CGFloat = 490
    static let historyTopInset: CGFloat = 38
    static let searchSurfaceHeight: CGFloat = 40
    static let previewCardWidth: CGFloat = 416
    static let previewCardHeight: CGFloat = 490
    static let previewTopInset: CGFloat = 109
}

private struct PadOpenSessionRow: View {
    let row: SessionListModel.Row
    let selected: Bool
    let palette: SkinPalette
    let action: () -> Void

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
                Text(historyDate)
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
            }
            .padding(.horizontal, 4)
            .frame(minHeight: 58)
            .contentShape(Rectangle())
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(selected ? palette.color(.selectedBackground) : .clear)
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Select session \(row.session.title)")
    }

    private var metadata: String {
        let provider = sessionProviderLabel(row.session)
        let directory = workdirShortName(row.session.defaultWorkdir ?? "")
        return directory.isEmpty ? provider : "\(provider)  /  \(directory)"
    }

    private var historyDate: String {
        let timestamp = row.session.lastTurnCreatedAt ?? row.session.updatedAt
        guard let date = PodiumTimestamp.parse(timestamp) else { return "" }
        return date.formatted(.dateTime.month(.abbreviated).day())
    }
}
