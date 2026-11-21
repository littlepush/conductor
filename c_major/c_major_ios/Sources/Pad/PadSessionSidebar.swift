import SwiftUI

/// The left column's session list, rebuilt to the web S2 sidebar's spec
/// (musical `Sidebar.module.css` / `SessionItem.module.css`, U10 measured
/// geometry): the 48 pt SESSIONS head with in-place filter, the full-width
/// NEW SESSION strip, the server group head (chevron + mark + name + dot +
/// count + status), and 54 pt session rows with the status dot and the
/// provider · workdir · time meta row. No system list chrome — the rounded
/// sidebar groups and capsule button the walkthrough rejected are gone.
/// Server management stays reachable: the head keeps a rack entry, and the
/// Settings page keeps its own server list.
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

    private var listModel: SessionListModel? { listModelHolder.model }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            newSessionStrip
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
                TextField(
                    "Filter sessions…",
                    text: listModelHolder.searchBinding
                )
                .focused(searchFocus)
                .font(WebFont.mono(11))
                .foregroundStyle(palette.color(.textPrimary))
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                Spacer(minLength: 0)
                headButton("xmark", "Close search") {
                    listModelHolder.searchBinding.wrappedValue = ""
                    filterOpen = false
                    searchFocus.wrappedValue = false
                }
            } else {
                Text("SESSIONS")
                    .font(WebFont.mono(11, weight: .bold))
                    .tracking(2)
                    .foregroundStyle(palette.color(.textSecondary))
                Text("\(listModel?.total ?? 0)")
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

    // MARK: - Groups area (web `.groups`)

    private func groupsArea(server: ServerConnection, listModel: SessionListModel) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if listModel.rows.isEmpty && !listModel.isLoading {
                    emptyState
                } else {
                    groupHead(server: server, listModel: listModel)
                    VStack(spacing: 6) {
                        ForEach(listModel.rows) { row in
                            sessionRow(row, selected: row.session.sessionID == selectedSessionID)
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
                    .padding(.top, 2)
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

    // MARK: - Group head (web `.groupHead`)

    private func groupHead(server: ServerConnection, listModel: SessionListModel) -> some View {
        let online = listModel.connected
        return HStack(spacing: 6) {
            Image(systemName: "chevron.down")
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
            Text("\(listModel.rows.count)")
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

    // MARK: - Session row (web C-Session_Item, 54 pt)

    private func sessionRow(_ row: SessionListModel.Row, selected: Bool) -> some View {
        let dot = SessionDotState.of(row.session)
        return Button {
            onSelect(row.session.sessionID)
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
            if row.openedAt != nil {
                Button(role: .destructive) {
                    Task { await listModel?.removeFromOpened(row.session.sessionID) }
                } label: {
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
            solidDot(palette.color(.ok))
        case .warn:
            solidDot(palette.color(.warn))
        case .err:
            solidDot(palette.color(.err))
        case .dim:
            solidDot(palette.color(.textDim))
        case .wait:
            WaitRing(color: palette.color(.warn))
        }
    }

    private func solidDot(_ color: Color) -> some View {
        Circle().fill(color).frame(width: 8, height: 8)
    }

    private var emptyState: some View {
        VStack(spacing: 10) {
            Image(systemName: "folder")
                .font(.system(size: 28))
                .foregroundStyle(palette.color(.textDim).opacity(0.7))
            Text(listModelHolder.searchBinding.wrappedValue.isEmpty
                    ? "NO SESSIONS YET"
                    : "NO SESSIONS MATCH THE FILTER")
                .font(WebFont.mono(10.5, weight: .bold))
                .tracking(1)
                .foregroundStyle(palette.color(.textSecondary))
            Text(listModelHolder.searchBinding.wrappedValue.isEmpty
                    ? "Create the first session with NEW SESSION."
                    : "Clear the filter to see every session on the server.")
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
