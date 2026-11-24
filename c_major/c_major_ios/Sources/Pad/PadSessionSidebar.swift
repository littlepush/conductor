import SwiftUI

/// The left column's session list, following the web S2 sidebar
/// (`Sidebar.module.css` / `SessionItem.module.css` / `sidebarOrder.ts`):
/// it lists only the server's opened sessions (the full history lives in
/// the NEW SESSION sheet's OPEN HISTORY tab, the web's S1 modal), sorted
/// by last input time with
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
    let onOpenSession: () -> Void
    let onOpenServers: () -> Void
    let onToggleTerminal: () -> Void
    let onOpenSettings: () -> Void
    /// Collapses the column (web: the head's chevrons-left entry). The
    /// shell owns the animated switch and the persistence.
    let onCollapse: () -> Void
    let terminalOpen: Bool
    /// The shell's selected session (nil = none open in the center column).
    let selectedSessionID: String?
    /// Raised to focus the filter field (Command+F).
    let searchFocus: FocusState<Bool>.Binding

    @StateObject private var listModelHolder = SessionListModelHolder()
    @State private var filterText = ""
    /// Web `expandOverride`: the user's expand/collapse choice for the
    /// server group. Nil = follow the connection (online expands).
    @State private var groupExpandedOverride: Bool?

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

    /// Web: the group starts expanded while the server is online and
    /// collapsed while offline; the user's toggle wins afterwards.
    private var groupExpanded: Bool {
        groupExpandedOverride ?? (listModel?.connected ?? false)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            newSessionStrip
            searchField
            if let server = manager.activeServer, let listModel {
                groupsArea(server: server, listModel: listModel)
            } else {
                noConnection
                Spacer()
            }
            bottomControls
        }
        .background(palette.color(.bgPanel))
        .onAppear {
            listModelHolder.bind(manager: manager)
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

    // MARK: - Column header

    private var head: some View {
        HStack(spacing: 8) {
            ConductorIdentity(markSize: 20)
            Spacer(minLength: 0)
            headButton("sidebar.left", "Collapse the session list") {
                onCollapse()
            }
        }
        .padding(.horizontal, 14)
        .frame(height: 64)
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

    // MARK: - Sessions and search

    private var newSessionStrip: some View {
        HStack(spacing: 8) {
            Text("Sessions")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.textPrimary))
            Spacer()
            Button {
                if manager.activeServer != nil { onNewSession() }
            } label: {
                Image(systemName: "square.and.pencil")
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(manager.activeServer == nil)
            .accessibilityLabel("New session")
        }
        .padding(.leading, 14)
        .padding(.trailing, 8)
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: 12))
                .foregroundStyle(palette.color(.textSecondary))
            TextField("Find a session", text: $filterText)
                .focused(searchFocus)
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.textPrimary))
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
            if !filterText.isEmpty {
                Button {
                    filterText = ""
                } label: {
                    Image(systemName: "xmark.circle.fill")
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Clear search")
            }
        }
        .padding(.horizontal, 10)
        .frame(height: 36)
        .background(palette.color(.fieldBackground), in: RoundedRectangle(cornerRadius: 8))
        .padding(.horizontal, 14)
        .padding(.bottom, 8)
    }

    // MARK: - Groups area (web `.groups`)

    private func groupsArea(server: ServerConnection, listModel: SessionListModel) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                loadError(listModel)
                if openedRows.isEmpty {
                    // Wait for the current read: an in-flight reload must
                    // not flash the empty state over existing sessions.
                    if listModel.error == nil && !listModel.isLoading {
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
                openSessionButton
            }
            .padding(.top, 6)
            .padding(.horizontal, 10)
            .padding(.bottom, 12)
        }
        .refreshable {
            await listModel.reload()
        }
        .scrollIndicators(.hidden)
    }

    private var openSessionButton: some View {
        Button(action: onOpenSession) {
            HStack(spacing: 8) {
                Image(systemName: "clock")
                Text("Open session")
                    .font(.system(size: 13))
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.caption)
            }
            .foregroundStyle(palette.color(.textSecondary))
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Open session history")
    }

    private var bottomControls: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button(action: onOpenServers) {
                sidebarControl(
                    image: "server.rack",
                    title: manager.activeServer?.name ?? "Servers",
                    trailing: listModel?.connected == true ? "Connected" : "Offline"
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Manage servers")

            Button(action: onToggleTerminal) {
                sidebarControl(
                    image: "terminal",
                    title: "Terminal",
                    trailing: terminalOpen ? "Open" : nil
                )
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Toggle the terminal panel")

            HStack(spacing: 0) {
                appearanceMenu
                Button(action: onOpenSettings) {
                    Label("Settings", systemImage: "gearshape")
                        .font(.system(size: 12))
                        .foregroundStyle(palette.color(.textSecondary))
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Open Settings")
            }
        }
        .padding(.horizontal, 8)
        .padding(.bottom, 4)
    }

    private func sidebarControl(image: String, title: String, trailing: String?) -> some View {
        HStack(spacing: 10) {
            Image(systemName: image)
                .frame(width: 18)
            Text(title)
                .lineLimit(1)
            Spacer(minLength: 4)
            if let trailing {
                Text(trailing)
                    .font(.caption2)
                    .foregroundStyle(palette.color(.accent))
            }
        }
        .font(.system(size: 13))
        .foregroundStyle(palette.color(.textPrimary))
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }

    private var appearanceMenu: some View {
        Menu {
            ForEach(AppearanceChoice.allCases.filter { $0 != .custom }) { choice in
                Button(choice.displayName) {
                    appearanceModel.selectBuiltIn(choice)
                }
            }
            if !appearanceModel.skins.isEmpty {
                Divider()
                ForEach(appearanceModel.skins) { skin in
                    Button(skin.name) {
                        appearanceModel.selectSkin(skin)
                    }
                }
            }
        } label: {
            Label("Appearance", systemImage: "paintpalette")
                .font(.system(size: 12))
                .foregroundStyle(palette.color(.textSecondary))
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .accessibilityLabel("Appearance")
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

    private var emptyState: some View {
        VStack(spacing: 10) {
            Image(systemName: "folder")
                .font(.system(size: 28))
                .foregroundStyle(palette.color(.textDim).opacity(0.7))
            Text("NO OPEN SESSIONS")
                .font(WebFont.mono(10.5, weight: .bold))
                .tracking(1)
                .foregroundStyle(palette.color(.textSecondary))
            Text("Opened sessions appear here. Use Open session to browse the full history.")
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
    /// Trailing ✕ that deletes the session on the server (web S1 history
    /// rows). Nil hides the button.
    var onDelete: (() -> Void)? = nil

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
                    if onDelete != nil {
                        Button {
                            onDelete!()
                        } label: {
                            Image(systemName: "xmark")
                                .font(.system(size: 12))
                                .foregroundStyle(palette.color(.textDim))
                                .frame(width: 18, height: 18)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Delete \(row.session.title)")
                    }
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
            .campusSelectableRow(isSelected: selected, cornerRadius: 8)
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
