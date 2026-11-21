import SwiftUI

/// The left column's session list, following the web S2 sidebar
/// (`Sidebar.module.css` / `SessionItem.module.css` / `sidebarOrder.ts`):
/// it lists only the server's opened sessions (the full history lives in
/// the OPEN HISTORY sheet, web's S1 modal), sorted by last input time with
/// a collapsible server group head, a visible read-error block, and 54 pt
/// rows with the status dot and the provider · workdir · relative-time
/// meta row. The filter narrows opened rows in place (title or session
/// id), like the web's search.
struct PadSessionSidebar: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var appearanceModel: AppearanceModel
    let onSelect: (String) -> Void
    let onNewSession: () -> Void
    let onOpenServers: () -> Void
    /// Collapses the column (web: the head's chevrons-left entry). The
    /// shell owns the animated switch and the persistence.
    let onCollapse: () -> Void
    /// The shell's selected session (nil = none open in the center column).
    let selectedSessionID: String?
    /// Raised to focus the filter field (Command+F).
    let searchFocus: FocusState<Bool>.Binding

    @StateObject private var listModelHolder = SessionListModelHolder()
    /// The web's search icon swaps the SESSIONS title for the filter input.
    @State private var filterOpen = false
    @State private var filterText = ""
    /// Web `expandOverride`: the user's expand/collapse choice for the
    /// server group. Nil = follow the connection (online expands).
    @State private var groupExpandedOverride: Bool?
    @State private var showingHistory = false

    private var listModel: SessionListModel? { listModelHolder.model }

    /// The opened sessions, optionally narrowed by the in-place filter
    /// (title or session id contains, like the web), sorted by last input.
    private var openedRows: [SessionListModel.Row] {
        guard let listModel else { return [] }
        let opened = listModel.rows.filter { $0.openedAt != nil }
        let query = filterText.trimmingCharacters(in: .whitespaces).lowercased()
        let narrowed = query.isEmpty ? opened : opened.filter {
            $0.session.title.lowercased().contains(query)
                || $0.session.sessionID.lowercased().contains(query)
        }
        return sortOpenedByLastInputDesc(narrowed)
    }

    private var openedCount: Int {
        listModel?.rows.filter { $0.openedAt != nil }.count ?? 0
    }

    /// Web: the group starts expanded while the server is online and
    /// collapsed while offline; the user's toggle wins afterwards.
    private var groupExpanded: Bool {
        groupExpandedOverride ?? (listModel?.connected ?? false)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            newSessionStrip
            openHistoryStrip
            if let server = manager.activeServer, let listModel {
                groupsArea(server: server, listModel: listModel)
            } else {
                noConnection
                Spacer()
            }
        }
        .background(palette.color(.bgPanel))
        .onAppear {
            listModelHolder.bind(manager: manager)
        }
        .onChange(of: searchFocus.wrappedValue) { focused in
            // Command+F opens the in-place filter when it is still closed.
            if focused { filterOpen = true }
        }
        .sheet(isPresented: $showingHistory) {
            historySheet
        }
        .onChange(of: showingHistory) { showing in
            if !showing {
                // The sheet's server-side search must not keep narrowing
                // the sidebar's opened list after it closes.
                listModelHolder.searchBinding.wrappedValue = ""
            }
        }
    }

    private var palette: SkinPalette {
        guard let server = manager.activeServer else {
            return SkinPalette(.terminal)
        }
        let choice = preferences.appearance(for: server.id)
        if choice == .custom, let skinID = preferences.skinID(for: server.id),
           let skin = appearanceModel.skins.first(where: { $0.id == skinID }) {
            return SkinPalette(colors: skin.colors)
        }
        return SkinPalette(choice)
    }

    // MARK: - Head (48, web `.head`)

    private var head: some View {
        HStack(spacing: 8) {
            if filterOpen {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textDim))
                TextField("Filter sessions…", text: $filterText)
                    .focused(searchFocus)
                    .font(WebFont.mono(11))
                    .foregroundStyle(palette.color(.textPrimary))
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.search)
                Spacer(minLength: 0)
                headButton("xmark", "Close search") {
                    filterText = ""
                    filterOpen = false
                    searchFocus.wrappedValue = false
                }
            } else {
                Text("SESSIONS")
                    .font(WebFont.mono(11, weight: .bold))
                    .tracking(2)
                    .foregroundStyle(palette.color(.textSecondary))
                Text("\(openedCount)")
                    .font(WebFont.mono(10.5))
                    .foregroundStyle(palette.color(.textDim))
                Spacer(minLength: 0)
                headButton("magnifyingglass", "Filter sessions") {
                    filterOpen = true
                }
                headButton("chevron.left", "Collapse the session list") {
                    onCollapse()
                }
                headButton("server.rack", "Manage servers") {
                    onOpenServers()
                }
            }
        }
        .padding(.horizontal, 14)
        .frame(height: 48)
        .overlay(alignment: .bottom) {
            Rectangle().fill(palette.color(.borderSubtle)).frame(height: 1)
        }
    }

    /// The head's square icon entries (web IconButton: dim glyph).
    private func headButton(_ systemImage: String, _ label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.textDim))
                .frame(width: 22, height: 22)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }

    // MARK: - NEW SESSION strip (web `.newSession`)

    private var newSessionStrip: some View {
        Button {
            if manager.activeServer != nil {
                onNewSession()
            }
        } label: {
            HStack(spacing: 8) {
                Image(systemName: "plus")
                    .font(.system(size: 12, weight: .medium))
                Text("NEW SESSION")
                    .font(WebFont.mono(11, weight: .semibold))
                    .tracking(2)
            }
            .foregroundStyle(palette.color(.accent))
            .frame(maxWidth: .infinity)
            .padding(.vertical, 9)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(manager.activeServer == nil)
        .overlay(alignment: .bottom) {
            Rectangle().fill(palette.color(.borderStrong)).frame(height: 1)
        }
        .accessibilityLabel("New session")
    }

    /// The web keeps the full history inside the S1 open-session modal; the
    /// sheet below is its native form, so the sidebar itself can stay
    /// opened-only.
    private var openHistoryStrip: some View {
        Button {
            showingHistory = true
        } label: {
            Text("OPEN HISTORY")
                .font(WebFont.mono(11, weight: .semibold))
                .tracking(2)
                .foregroundStyle(palette.color(.textSecondary))
                .frame(maxWidth: .infinity)
                .padding(.vertical, 9)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(manager.activeServer == nil)
        .overlay(alignment: .bottom) {
            Rectangle().fill(palette.color(.borderSubtle)).frame(height: 1)
        }
        .accessibilityLabel("Open history")
    }

    // MARK: - Groups area (web `.groups`)

    private func groupsArea(server: ServerConnection, listModel: SessionListModel) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                loadError(listModel)
                if openedRows.isEmpty {
                    if listModel.error == nil {
                        emptyState
                    }
                } else {
                    groupHead(server: server, listModel: listModel)
                    if groupExpanded {
                        VStack(spacing: 6) {
                            ForEach(openedRows) { row in
                                SessionListRow(
                                    row: row,
                                    selected: row.session.sessionID == selectedSessionID,
                                    palette: palette,
                                    onTap: { onSelect(row.session.sessionID) },
                                    onCloseOpened: {
                                        Task { await listModel.removeFromOpened(row.session.sessionID) }
                                    }
                                )
                            }
                        }
                        .padding(.top, 2)
                    }
                }
            }
            .padding(.top, 6)
            .padding(.horizontal, 10)
            .padding(.bottom, 12)
        }
        .refreshable {
            await listModel.reload()
        }
    }

    /// A failed read stays visible; it never renders as "no sessions".
    private func loadError(_ listModel: SessionListModel) -> some View {
        Group {
            if let error = listModel.error {
                Label(error, systemImage: "exclamationmark.triangle")
                    .font(WebFont.body(12))
                    .foregroundStyle(palette.color(.err))
                    .padding(.vertical, 6)
            }
        }
    }

    // MARK: - Group head (web `.groupHead`, tap expands or collapses)

    private func groupHead(server: ServerConnection, listModel: SessionListModel) -> some View {
        let online = listModel.connected
        return Button {
            groupExpandedOverride = !groupExpanded
        } label: {
            HStack(spacing: 6) {
                Image(systemName: groupExpanded ? "chevron.down" : "chevron.right")
                    .font(.system(size: 12))
                    .foregroundStyle(palette.color(.textDim))
                Image(systemName: "server.rack")
                    .font(.system(size: 14))
                    .foregroundStyle(online ? palette.color(.accent) : palette.color(.textDim))
                Text(server.name.lowercased())
                    .font(WebFont.body(13, weight: .semibold))
                    .foregroundStyle(online ? palette.color(.textPrimary) : palette.color(.textDim))
                    .lineLimit(1)
                Circle()
                    .fill(online ? palette.color(.ok) : palette.color(.err))
                    .frame(width: 7, height: 7)
                Text("\(openedRows.count)")
                    .font(WebFont.mono(10.5))
                    .foregroundStyle(palette.color(.textDim))
                Spacer(minLength: 0)
                Text(online ? "online" : "offline")
                    .font(WebFont.mono(10.5))
                    .foregroundStyle(online ? palette.color(.textDim) : palette.color(.err))
            }
            .padding(.horizontal, 11)
            .frame(height: 30)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(groupExpanded ? "Collapse the server group" : "Expand the server group")
    }

    // MARK: - OPEN HISTORY sheet (web S1 modal's history side)

    private var historySheet: some View {
        NavigationStack {
            Group {
                if let server = manager.activeServer, let listModel {
                    ScrollView {
                        VStack(alignment: .leading, spacing: 8) {
                            TextField("Search all sessions…", text: listModelHolder.searchBinding)
                                .font(WebFont.mono(11))
                                .foregroundStyle(palette.color(.textPrimary))
                                .textInputAutocapitalization(.never)
                                .autocorrectionDisabled()
                                .textFieldStyle(.roundedBorder)
                                .padding(.horizontal, 12)
                            loadError(listModel)
                            if listModel.rows.isEmpty && !listModel.isLoading && listModel.error == nil {
                                Text("NO SESSIONS ON THE SERVER")
                                    .font(WebFont.mono(10.5, weight: .bold))
                                    .tracking(1)
                                    .foregroundStyle(palette.color(.textSecondary))
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 24)
                            }
                            ForEach(listModel.rows) { row in
                                SessionListRow(
                                    row: row,
                                    selected: row.session.sessionID == selectedSessionID,
                                    palette: palette,
                                    onTap: {
                                        showingHistory = false
                                        onSelect(row.session.sessionID)
                                    }
                                )
                            }
                            if !listModel.rows.isEmpty && listModel.rows.count < listModel.total {
                                Button {
                                    Task { await listModel.loadMore() }
                                } label: {
                                    Text("LOAD MORE")
                                        .font(WebFont.mono(10.5, weight: .semibold))
                                        .tracking(1)
                                        .foregroundStyle(palette.color(.textDim))
                                        .frame(maxWidth: .infinity)
                                        .padding(.vertical, 8)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 12)
                    }
                    .refreshable {
                        await listModel.reload()
                    }
                    .navigationTitle(server.name)
                    .navigationBarTitleDisplayMode(.inline)
                } else {
                    Text("No connection selected.")
                        .font(WebFont.body(13))
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { showingHistory = false }
                }
            }
        }
        .task {
            // The sheet reads the same list model; refresh on open so a
            // session created elsewhere is there.
            listModelHolder.bind(manager: manager)
            if let model = listModelHolder.model {
                model.start()
                await model.reload()
            }
        }
    }

    private var emptyState: some View {
        VStack(spacing: 10) {
            Image(systemName: "folder")
                .font(.system(size: 28))
                .foregroundStyle(palette.color(.textDim).opacity(0.7))
            Text("NO OPEN SESSIONS")
                .font(WebFont.mono(10.5, weight: .bold))
                .tracking(1)
                .foregroundStyle(palette.color(.textSecondary))
            Text("The sidebar lists only opened sessions. Long-press a row to remove one from the list; use OPEN HISTORY for every session on the server.")
                .font(WebFont.mono(9))
                .foregroundStyle(palette.color(.textDim))
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(24)
    }

    private var noConnection: some View {
        Text("No connection selected. Open Servers to pick one.")
            .font(WebFont.body(13))
            .foregroundStyle(palette.color(.textSecondary))
            .padding(12)
    }
}

/// One 54 pt session row (web C-Session_Item): the status dot and title on
/// top, provider · workdir · relative time underneath, the 8 pt
/// accent-soft fill when selected. Long-press offers "close opened
/// session" when the caller provides the action (touch's hover equivalent).
struct SessionListRow: View {
    let row: SessionListModel.Row
    let selected: Bool
    let palette: SkinPalette
    let onTap: () -> Void
    var onCloseOpened: (() -> Void)? = nil

    var body: some View {
        let dot = SessionDotState.of(row.session)
        return Button {
            onTap()
        } label: {
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 8) {
                    statusDot(dot)
                        .frame(width: 10, alignment: .leading)
                    Text(row.session.title.isEmpty ? "(untitled)" : row.session.title)
                        .font(WebFont.body(13, weight: .semibold))
                        .foregroundStyle(palette.color(.textPrimary))
                        .lineLimit(1)
                    Spacer(minLength: 0)
                }
                .frame(height: 22)
                HStack(spacing: 5) {
                    Text(sessionProviderLabel(row.session))
                        .font(WebFont.mono(9.5))
                        .foregroundStyle(palette.color(.accent))
                    Text("·")
                        .font(WebFont.mono(9.5))
                        .foregroundStyle(palette.color(.textDim))
                    Text(workdirShortName(row.session.defaultWorkdir ?? ""))
                        .font(WebFont.mono(9.5))
                        .foregroundStyle(palette.color(.textDim))
                        .lineLimit(1)
                    Spacer(minLength: 0)
                    Text(relativeDayLabel(row.session.updatedAt))
                        .font(WebFont.mono(9.5))
                        .foregroundStyle(palette.color(.textDim))
                }
                .padding(.leading, 21)
                .frame(height: 20)
                .padding(.top, 2)
            }
            .padding(.top, 5)
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity)
            .frame(height: 54, alignment: .top)
            .background(
                selected ? palette.color(.accentSoft) : Color.clear,
                in: RoundedRectangle(cornerRadius: 8)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            if let onCloseOpened {
                Button(role: .destructive, action: onCloseOpened) {
                    Label("Close opened session", systemImage: "xmark.circle")
                }
            }
        }
        .accessibilityLabel("Open session \(row.session.title)")
    }

    /// The status dot: solid states 8 pt, the human-wait a 10 pt warn ring
    /// that breathes like the web (static under Reduce Motion).
    @ViewBuilder
    private func statusDot(_ state: SessionDotState) -> some View {
        switch state {
        case .ok:
            Circle().fill(palette.color(.ok)).frame(width: 8, height: 8)
        case .warn:
            Circle().fill(palette.color(.warn)).frame(width: 8, height: 8)
        case .err:
            Circle().fill(palette.color(.err)).frame(width: 8, height: 8)
        case .dim:
            Circle().fill(palette.color(.textDim)).frame(width: 8, height: 8)
        case .wait:
            WaitRing(color: palette.color(.warn))
        }
    }
}

/// The human-wait dot (web `.dot-wait`): a 10 pt warn ring, 2 pt stroke,
/// transparent center, breathing between full and 0.35 opacity in 1.8 s.
/// Reduce Motion keeps the static ring.
struct WaitRing: View {
    let color: Color
    @State private var dimmed = false

    private var reduceMotion: Bool { UIAccessibility.isReduceMotionEnabled }

    var body: some View {
        Circle()
            .stroke(color, lineWidth: 2)
            .frame(width: 10, height: 10)
            .opacity(dimmed ? 0.35 : 1)
            .onAppear {
                guard !reduceMotion else { return }
                withAnimation(.easeInOut(duration: 0.9).repeatForever(autoreverses: true)) {
                    dimmed = true
                }
            }
            .accessibilityLabel("Waiting for you")
    }
}
