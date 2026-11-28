import SwiftUI

/// The left column's session list, following the web S2 sidebar
/// (`Sidebar.module.css` / `SessionItem.module.css` / `sidebarOrder.ts`):
/// it lists only the server's opened sessions (the full history lives in
/// the NEW SESSION sheet's OPEN HISTORY tab, the web's S1 modal), sorted
/// by last input time with
/// a collapsible server group head, a visible read-error block, and rows
/// of "• title" over "provider - folder". Every row shares one horizontal
/// inset (`sidebarContentInset`) so the column keeps uniform margins. The
/// filter narrows opened rows in place (title or session id), like the
/// web's search.
/// One horizontal inset for every row of the sessions column, from the
/// header to the bottom controls, so nothing touches the panel border and
/// all leading edges line up.
private let sidebarContentInset: CGFloat = 14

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
        .background {
            CampusNavigationBackground(
                palette: palette,
                returnsToNavigationColor: true
            )
                .ignoresSafeArea()
        }
        .onAppear {
            listModelHolder.bind(manager: manager)
        }
    }

    private var palette: SkinPalette {
        if SettingsVisualFixture.isEnabled {
            return SkinPalette(.silver)
        }
        guard let server = manager.activeServer else {
            return SkinPalette(AppearanceChoice.defaultValue)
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
        .padding(.horizontal, sidebarContentInset)
        .frame(height: PadShellMetrics.sessionSidebarHeaderHeight)
    }

    /// The head's square icon entries (web IconButton: dim glyph).
    private func headButton(_ systemImage: String, _ label: String, action: @escaping () -> Void) -> some View {
        CampusIconButton(
            systemImage: systemImage,
            accessibilityLabel: label,
            fontSize: 13,
            style: .quiet,
            action: action
        )
    }

    // MARK: - Sessions and search

    private var newSessionStrip: some View {
        HStack(spacing: 8) {
            Text("Sessions")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.textPrimary))
            Spacer()
            CampusIconButton(
                systemImage: "square.and.pencil",
                accessibilityLabel: "New session",
                style: .quiet
            ) {
                if manager.activeServer != nil { onNewSession() }
            }
            .disabled(manager.activeServer == nil)
        }
        .padding(.horizontal, sidebarContentInset)
    }

    private var searchField: some View {
        CampusSearchField(
            placeholder: "Find a session",
            text: $filterText,
            focus: Binding(
                get: { searchFocus.wrappedValue },
                set: { searchFocus.wrappedValue = $0 }
            )
        )
        .padding(.horizontal, sidebarContentInset)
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
            .padding(.horizontal, sidebarContentInset)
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
                DesignIcon("DesignSymbolClock", size: 14)
                Text("Open session")
                    .campusTextStyle(.control)
                Spacer()
                DesignIcon("DesignSymbolChevronRight", size: 12)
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

            HStack(spacing: 16) {
                appearanceMenu
                    .fixedSize(horizontal: true, vertical: false)

                Button(action: onOpenSettings) {
                    compactSidebarControl(image: "DesignSymbolGearshape", title: "Settings")
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Open Settings")
                .fixedSize(horizontal: true, vertical: false)
                Spacer(minLength: 0)
            }
        }
        .padding(.horizontal, sidebarContentInset)
        .padding(.bottom, 4)
    }

    private func sidebarControl(image: String, title: String, trailing: String?) -> some View {
        CampusDataRow(title: title, systemImage: image) {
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

    private func compactSidebarControl(image: String, title: String) -> some View {
        HStack(spacing: 6) {
            DesignIcon(image, size: 14)
                .foregroundStyle(palette.color(.textSecondary))
            Text(title)
                .campusTextStyle(.control)
                .foregroundStyle(palette.color(.textPrimary))
                .fixedSize(horizontal: true, vertical: false)
        }
        .frame(minHeight: 44, alignment: .leading)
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
            compactSidebarControl(image: "DesignSymbolPaintpalette", title: "Appearance")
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
                DesignIcon(
                    groupExpanded ? "DesignSymbolChevronDown" : "DesignSymbolChevronRight",
                    size: 12
                )
                .foregroundStyle(palette.color(.textDim))
                DesignIcon("DesignSymbolServerRack", size: 14)
                    .foregroundStyle(online ? palette.color(.accent) : palette.color(.textDim))
                Text(server.name.lowercased())
                    .font(WebFont.body(13, weight: .semibold))
                    .foregroundStyle(online ? palette.color(.textPrimary) : palette.color(.textDim))
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .layoutPriority(1)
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
                    .fixedSize(horizontal: true, vertical: false)
            }
            .padding(.horizontal, 0)
            .frame(minHeight: 30)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(groupExpanded ? "Collapse the server group" : "Expand the server group")
    }

    private var emptyState: some View {
        VStack(spacing: 10) {
            DesignIcon("DesignSymbolFolder", size: 28)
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

/// One session row: the title with a status-colored "•" prefix inside the
/// same text control, then "provider - folder" underneath where folder is
/// the working directory's last component only — no absolute path and no
/// timestamp in this list. The 8 pt accent-soft fill marks the selection
/// and the row starts at 54 pt. Long-press offers "close opened session"
/// when the caller provides the action.
struct SessionListRow: View {
    let row: SessionListModel.Row
    let selected: Bool
    let palette: SkinPalette
    let onTap: () -> Void
    /// The open-history sheet keeps the relative time on the meta line;
    /// the sidebar list hides it (phase fix, task #312 follow-up).
    var showsTimestamp: Bool = false
    var onCloseOpened: (() -> Void)? = nil
    /// Trailing ✕ that deletes the session on the server (web S1 history
    /// rows). Nil hides the button.
    var onDelete: (() -> Void)? = nil

    var body: some View {
        return HStack(spacing: 0) {
            Button(action: onTap) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(titleWithStatusPrefix)
                        .font(WebFont.body(13, weight: .semibold))
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(minHeight: 22, alignment: .topLeading)
                        // VoiceOver and tests read the clean title; the
                        // status bullet stays a visual prefix only.
                        .accessibilityLabel(
                            row.session.title.isEmpty ? "(untitled)" : row.session.title
                        )

                    // "provider - folder": the folder is the working
                    // directory's last component, never the absolute path,
                    // and no timestamp shows in this list.
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(sessionProviderLabel(row.session))
                            .foregroundStyle(palette.color(.accent))
                            .fixedSize(horizontal: true, vertical: false)
                        Text("-")
                            .foregroundStyle(palette.color(.textDim))
                        Text(folderName)
                            .foregroundStyle(palette.color(.textDim))
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Spacer(minLength: 0)
                        if showsTimestamp {
                            Text(relativeTimeLabel)
                                .foregroundStyle(palette.color(.textDim))
                                .fixedSize(horizontal: true, vertical: false)
                        }
                    }
                    .font(WebFont.mono(9.5))
                    .padding(.leading, 14)
                    .frame(minHeight: 18, alignment: .topLeading)
                }
                .padding(.vertical, 5)
                .frame(minHeight: 54, alignment: .topLeading)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .frame(maxWidth: .infinity)

            if let onDelete {
                CampusIconButton(
                    systemImage: "xmark",
                    accessibilityLabel: "Delete \(row.session.title)",
                    fontSize: 12,
                    style: .quiet,
                    role: .destructive,
                    action: onDelete
                )
            }
        }
        .frame(maxWidth: .infinity, minHeight: 54, alignment: .leading)
        .campusSelectableRow(isSelected: selected, cornerRadius: 8)
        .contextMenu {
            if let onCloseOpened {
                Button(role: .destructive, action: onCloseOpened) {
                    Label("Close opened session", systemImage: "xmark.circle")
                }
            }
        }
    }

    /// The session title with the status "•" as a prefix inside the same
    /// text control; only the prefix color carries the status.
    private var titleWithStatusPrefix: AttributedString {
        var prefix = AttributedString("\u{2022}  ")
        prefix.foregroundColor = statusColor
        var name = AttributedString(
            row.session.title.isEmpty ? "(untitled)" : row.session.title
        )
        name.foregroundColor = palette.color(.textPrimary)
        return prefix + name
    }

    private var statusColor: Color {
        switch SessionDotState.of(row.session) {
        case .ok: palette.color(.ok)
        case .warn: palette.color(.warn)
        case .err: palette.color(.err)
        case .dim: palette.color(.textDim)
        case .wait: palette.color(.warn)
        }
    }

    /// Only the directory's own name, not the absolute path.
    private var folderName: String {
        guard let workdir = row.session.defaultWorkdir else { return "" }
        return (workdir as NSString).lastPathComponent
    }

    private var relativeTimeLabel: String {
        let referenceDate = SettingsVisualFixture.usesMessageData
            ? SettingsVisualFixture.messageReferenceDate
            : Date()
        return relativeDayLabel(row.session.updatedAt, now: referenceDate)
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
