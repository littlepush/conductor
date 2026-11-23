import SwiftUI

/// The iPad three-column shell (web S2): top bar, left session column
/// (264 pt / 52 pt collapsed), central message and input column (max
/// 800 pt), right TURN/FILES column (296 pt / 48 pt collapsed). The two
/// collapse buttons animate in 180 ms; the state survives on this device
/// across sessions and launches. Files open in the 720 pt drawer, the
/// terminal in the bottom panel, and Settings as the full-screen S3
/// overlay. With "Reduce Motion" on, the bar switches are instant.
struct PadShellView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    /// The custom-skin list model, shared with the Settings Appearance page.
    @ObservedObject var appearanceModel: AppearanceModel
    /// The console pair, owned by the page container: the width switch
    /// replaces the shell view, and the holder living above it keeps the
    /// live channel, the timeline state and the reading position alive.
    @ObservedObject var consoleHolder: PadConsoleHolder
    /// The shell's width from the root geometry reader — the layout policy
    /// and the drawer width read it.
    let shellWidth: CGFloat
    let onSelectSession: (String?) -> Void
    let selectedSessionID: String?

    @ObservedObject private var preferences: PadPreferencesStore
    @StateObject private var listModelHolder = SessionListModelHolder()

    @State private var showingNewSession = false
    @State private var showingServersSheet = false
    @State private var showingSettings = false
    /// The artifact page the console routed to the shell (nil = none).
    @State private var artifactSheet: ArtifactSheet?

    /// The artifact previews the shell presents as sheets (the console's
    /// overlay routing target — the console column has no NavigationStack).
    enum ArtifactSheet: Identifiable {
        case list(turnID: String)
        case preview(turnID: String, name: String)

        var id: String {
            switch self {
            case .list(let turnID): return "artifacts-\(turnID)"
            case .preview(let turnID, let name): return "artifact-\(turnID)/\(name)"
            }
        }
    }
    /// Detail overlays owned by the page container (see PadRootView): they
    /// survive the width switch instead of closing with the shell. Drawer
    /// targets are per session — switching sessions keeps each session's
    /// own open file and never shows another session's file (design §3.3).
    @Binding var fileDrawerTargets: [String: PadFileDrawerTarget]
    @Binding var showingTerminalPanel: Bool
    @FocusState private var searchFocused: Bool

    /// The current session's drawer target (nil = no drawer for it).
    private var activeDrawerTarget: PadFileDrawerTarget? {
        fileDrawerTargets[selectedSessionID ?? ""]
    }

    init(
        manager: ConnectionManager,
        appearanceModel: AppearanceModel,
        preferences: PadPreferencesStore,
        consoleHolder: PadConsoleHolder,
        shellWidth: CGFloat,
        selectedSessionID: String?,
        onSelectSession: @escaping (String?) -> Void,
        fileDrawerTargets: Binding<[String: PadFileDrawerTarget]>,
        showingTerminalPanel: Binding<Bool>
    ) {
        self.manager = manager
        self.appearanceModel = appearanceModel
        self.consoleHolder = consoleHolder
        self.shellWidth = shellWidth
        self.selectedSessionID = selectedSessionID
        self.onSelectSession = onSelectSession
        self._fileDrawerTargets = fileDrawerTargets
        self._showingTerminalPanel = showingTerminalPanel
        // The store comes from the app-wide services, so the shell and the
        // Settings pages observe the same object.
        _preferences = ObservedObject(wrappedValue: preferences)
    }

    /// Opens the drawer for the current session.
    private func openDrawer(_ target: PadFileDrawerTarget) {
        fileDrawerTargets[selectedSessionID ?? ""] = target
    }

    /// Closes the current session's drawer.
    private func closeDrawer() {
        fileDrawerTargets[selectedSessionID ?? ""] = nil
    }

    var body: some View {
        VStack(spacing: 0) {
            topBar
            ZStack(alignment: .bottom) {
                columns
                if showingTerminalPanel, let server = manager.activeServer {
                    terminalPanel(server: server)
                }
            }
        }
        .background(palette.color(.bgBase))
        // The skin governs the whole Pad surface: chrome paints with the
        // palette, and the matching scheme keeps system-adaptive content
        // readable on it (design §3.3 — the eight built-ins cover the iPad
        // pages, not only the bars). Overlay content (the file drawer) and
        // the terminal panel receive the palette explicitly — an
        // `.overlay` attached after this point would not inherit a
        // `.environment` value set here.
        .preferredColorScheme(palette.preferredColorScheme)
        .tint(palette.color(.accent))
        .overlay {
            if let target = activeDrawerTarget, let server = manager.activeServer {
                PadFileDrawer(
                    server: server,
                    credential: manager.credential(for: server),
                    target: target,
                    palette: palette,
                    shellWidth: shellWidth,
                    onClose: { closeDrawer() }
                )
                .zIndex(10)
            }
        }
        .fullScreenCover(isPresented: $showingSettings) {
            SettingsShellView(
                manager: manager,
                services: services,
                preferences: preferences,
                appearanceModel: appearanceModel,
                palette: palette
            )
        }
        .sheet(isPresented: $showingServersSheet) {
            NavigationStack {
                ConnectionListView(manager: manager)
            }
        }
        .sheet(item: $artifactSheet) { sheet in
            NavigationStack {
                Group {
                    switch sheet {
                    case .list(let turnID):
                        ArtifactsPage(
                            server: activeServerOrCrash,
                            credential: activeCredential,
                            sessionID: selectedSessionID ?? "",
                            turnID: turnID,
                            artifacts: consoleHolder.model?.artifacts(forTurn: turnID) ?? [],
                            jobStatus: { jobID in
                                consoleHolder.model?.jobStatus(jobID: jobID, turnID: turnID)
                            }
                        )
                    case .preview(let turnID, let name):
                        ArtifactPreviewPage(
                            server: activeServerOrCrash,
                            credential: activeCredential,
                            sessionID: selectedSessionID ?? "",
                            turnID: turnID,
                            name: name
                        )
                    }
                }
            }
            .presentationDetents([.large, .medium])
        }
        .sheet(isPresented: $showingNewSession) {
            // The web's S1 open-session modal: NEW SESSION (creation) and
            // OPEN HISTORY (every server session — the sidebar lists only
            // opened ones) side by side as tabs.
            PadOpenSessionSheet(
                manager: manager,
                palette: palette,
                onOpenSession: { sessionID in
                    onSelectSession(sessionID)
                }
            )
        }
        .onReceive(NotificationCenter.default.publisher(for: .openCreatedSession)) { notification in
            guard let sessionID = notification.userInfo?["sessionID"] as? String else { return }
            onSelectSession(sessionID)
        }
        .onAppear {
            // The holder starts and reloads the model it binds, and follows
            // later server switches on its own.
            listModelHolder.bind(manager: manager)
            // Bind for a session the shell was created with (the narrow
            // window switch keeps the selection; a fresh shell instance
            // must adopt it — onChange alone never fires here).
            consoleHolder.bind(
                server: manager.activeServer,
                sessionID: selectedSessionID,
                services: services
            )
        }
        .onChange(of: selectedSessionID) { sessionID in
            consoleHolder.bind(
                server: manager.activeServer,
                sessionID: sessionID,
                services: services
            )
        }
        .onChange(of: manager.activeServer?.id) {
            // Switching servers closes the session (the session belongs to
            // the server) and stops the old console pair. The drawer targets
            // belonged to that server's sessions — drop them with it.
            onSelectSession(nil)
            consoleHolder.bind(server: manager.activeServer, sessionID: nil, services: services)
            fileDrawerTargets.removeAll()
            listModelHolder.bind(manager: manager)
        }
    }

    // MARK: - Top bar

    private var topBar: some View {
        HStack(spacing: 10) {
            // The brand mark follows the web top bar (AppTopBar): the
            // dedicated 17 px mark converted from LogoMark17, tinted with
            // the skin accent like the web's currentColor — no letter badge.
            BrandMark17(color: palette.color(.accent))
                .accessibilityLabel("Conductor")
            Text("CONDUCTOR")
                .font(WebFont.mono(14, weight: .bold))
                .tracking(2.5)
                .foregroundStyle(palette.color(.textPrimary))
            if let server = manager.activeServer {
                Text("/ \(server.name)")
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(palette.color(.textSecondary))
                    .lineLimit(1)
            }
            Spacer()
            topBarButton(
                systemImage: "terminal",
                label: "Toggle the terminal panel",
                active: showingTerminalPanel
            ) {
                showingTerminalPanel.toggle()
            }
            appearanceMenu
            topBarButton(
                systemImage: "gearshape",
                label: "Open Settings",
                active: false
            ) {
                showingSettings = true
            }
        }
        .padding(.horizontal, 12)
        .frame(height: PadShellMetrics.topBarHeight)
        .background(palette.color(.bgPanel))
        .overlay(alignment: .bottom) {
            Divider()
        }
    }

    private func topBarButton(
        systemImage: String,
        label: String,
        active: Bool,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.system(size: 13))
                .frame(width: 36, height: 36)
                .foregroundStyle(active ? palette.color(.accent) : palette.color(.textSecondary))
                .background(
                    active ? palette.color(.accentSoft) : Color.clear,
                    in: RoundedRectangle(cornerRadius: 6)
                )
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }

    /// The quick appearance menu (web top bar's palette dropdown): the eight
    /// built-ins plus any stored custom skins.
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
            Divider()
            Button("More…") {
                showingSettings = true
            }
        } label: {
            Image(systemName: "paintpalette")
                .font(.system(size: 13))
                .frame(width: 36, height: 36)
                .foregroundStyle(palette.color(.textSecondary))
        }
        .accessibilityLabel("Appearance")
    }

    // MARK: - Three columns

    private var columns: some View {
        HStack(spacing: 0) {
            leftColumn
            centerColumn
            rightColumn
        }
    }

    @ViewBuilder
    private var leftColumn: some View {
        if preferences.leftBarCollapsed {
            // Collapsed rail (web `.rail`, 52 wide): the 48 head with the
            // centered expand chevron over a border-subtle line, the 31
            // NEW SESSION "+" strip over a border-strong line, then the
            // group dot and open count.
            VStack(spacing: 0) {
                Button {
                    toggleLeftBar(false)
                } label: {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 14))
                        .foregroundStyle(palette.color(.textDim))
                        .frame(width: PadShellMetrics.leftBarCollapsed, height: 48)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Expand the session list")
                .overlay(alignment: .bottom) {
                    Rectangle().fill(palette.color(.borderSubtle)).frame(height: 1)
                }
                Button {
                    if manager.activeServer != nil {
                        showingNewSession = true
                    }
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 14))
                        .foregroundStyle(palette.color(.accent))
                        .frame(width: PadShellMetrics.leftBarCollapsed, height: 31)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("New session")
                .overlay(alignment: .bottom) {
                    Rectangle().fill(palette.color(.borderStrong)).frame(height: 1)
                }
                VStack(spacing: 10) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(manager.activeServer != nil ? palette.color(.ok) : palette.color(.textDim))
                            .frame(width: 8, height: 8)
                        Text("\(listModel?.rows.count ?? 0)")
                            .font(WebFont.mono(9.5))
                            .foregroundStyle(palette.color(.textDim))
                    }
                }
                .padding(.top, 12)
                Spacer()
            }
            .frame(width: PadShellMetrics.leftBarCollapsed)
            .background(palette.color(.bgPanel))
            .overlay(alignment: .trailing) {
                Divider()
            }
        } else {
            PadSessionSidebar(
                manager: manager,
                preferences: preferences,
                appearanceModel: appearanceModel,
                onSelect: { sessionID in
                    onSelectSession(sessionID)
                },
                onNewSession: { showingNewSession = true },
                onOpenServers: { showingServersSheet = true },
                onCollapse: { toggleLeftBar(true) },
                selectedSessionID: selectedSessionID,
                searchFocus: $searchFocused
            )
            .frame(width: PadShellMetrics.leftBarExpanded)
            .background(palette.color(.bgPanel))
            .overlay(alignment: .trailing) {
                Divider()
            }
        }
    }

    @ViewBuilder
    private var centerColumn: some View {
        // The content width is fixed against both bars expanded, so
        // collapsing a bar only adds whitespace and the reading position
        // never moves (design §3.3).
        let contentWidth = PadShellMetrics.centerColumnWidth(totalWidth: shellWidth)
        ZStack {
            palette.color(.bgBase)
            if let model = consoleHolder.model, let composer = consoleHolder.composer {
                ScrollView(.horizontal) {
                    ConsoleBodyView(
                        server: activeServerOrCrash,
                        sessionID: selectedSessionID ?? "",
                        credential: activeCredential,
                        model: model,
                        composer: composer,
                        overlayRouting: routing,
                        savedReadingPosition: consoleHolder.readingPosition(for: selectedSessionID),
                        onReadingPositionChanged: { [consoleHolder] position in
                            consoleHolder.storeReadingPosition(position, for: selectedSessionID)
                        }
                    )
                    .frame(width: contentWidth)
                }
                .scrollDisabled(true)
            } else {
                VStack(spacing: 10) {
                    Image(systemName: "bubble.left.and.bubble.right")
                        .font(.largeTitle)
                        .foregroundStyle(palette.color(.textDim))
                    Text("Select a session on the left, or create a new one.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
        }
        .frame(maxWidth: .infinity)
    }

    @ViewBuilder
    private var rightColumn: some View {
        if preferences.rightBarCollapsed {
            // Collapsed rail: expand button, then the turn and file counts
            // (web: two icon+count groups under the 48 pt head).
            VStack(spacing: 14) {
                Button {
                    toggleRightBar(false)
                } label: {
                    Image(systemName: "chevron.left")
                        .frame(width: 36, height: 36)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Expand the inspector")
                .frame(height: PadShellMetrics.columnHeaderHeight)
                railStat(systemImage: "arrow.turn.up.right", value: turnCount, label: "Turns")
                railStat(systemImage: "doc.text", value: fileCount, label: "Files")
                Spacer()
            }
            .frame(width: PadShellMetrics.rightBarCollapsed)
            .background(palette.color(.bgPanel))
            .overlay(alignment: .leading) {
                Divider()
            }
        } else {
            PadInspectorPanel(
                state: consoleHolder.model?.state ?? TimelineState(),
                turnCount: turnCount,
                fileCount: fileCount,
                onOpenAbsolutePath: { path in
                    openDrawerForAbsolutePath(path)
                }
            )
            .frame(width: PadShellMetrics.rightBarExpanded)
            .background(palette.color(.bgPanel))
            .overlay(alignment: .leading) {
                Divider()
            }
            .overlay(alignment: .topLeading) {
                collapseRightButton
            }
        }
    }

    private var collapseRightButton: some View {
        Button {
            toggleRightBar(true)
        } label: {
            Image(systemName: "chevron.right")
                .frame(width: 32, height: 32)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Collapse the inspector")
        .padding(.leading, 6)
    }

    private func railStat(systemImage: String, value: Int, label: String) -> some View {
        VStack(spacing: 2) {
            Image(systemName: systemImage)
            Text("\(value)")
                .font(.caption2.monospaced())
        }
        .foregroundStyle(palette.color(.textDim))
        .font(.system(size: 11))
        .frame(width: 36, height: 36)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(label): \(value)")
    }

    // MARK: - Terminal panel

    @ViewBuilder
    private func terminalPanel(server: ServerConnection) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Image(systemName: "terminal")
                Text("Terminal — \(server.name)")
                    .font(.caption.weight(.semibold))
                Spacer()
                Button {
                    showingTerminalPanel = false
                } label: {
                    Image(systemName: "xmark")
                        .frame(width: 32, height: 32)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Close the terminal panel")
            }
            .padding(.horizontal, 10)
            .frame(height: 36)
            Divider()
            TerminalPage(server: server, credential: manager.credential(for: server))
        }
        .frame(height: PadShellMetrics.terminalPanelHeight)
        .background(palette.color(.bgElevated))
        .overlay(alignment: .top) {
            Divider()
        }
        .zIndex(5)
    }

    // MARK: - Overlay routing and helpers

    /// The console's overlay routing: file entries open the drawer, the
    /// FILES summary is the right column's tab, the terminal is the bottom
    /// panel. Files opened from FILES rows keep their session context.
    /// Artifacts are preview pages — the shell shows them as sheets.
    private var routing: ConsoleOverlayRouting {
        ConsoleOverlayRouting(
            openFile: { request, diffText in
                openDrawer(PadFileDrawerTarget(request: request, diffText: diffText))
            },
            openFilesSummary: {
                // The FILES summary lives in the right column; expanding it
                // and switching to the FILES tab is the drawer-equivalent.
                toggleRightBar(false)
            },
            openTerminal: {
                showingTerminalPanel = true
            },
            openArtifact: { turnID, name in
                artifactSheet = .preview(turnID: turnID, name: name)
            },
            openArtifacts: { turnID in
                artifactSheet = .list(turnID: turnID)
            }
        )
    }

    /// Opens the drawer for a FILES row: the row path plus the console's
    /// first workdir (same fallback as the console rows).
    private func openDrawerForAbsolutePath(_ path: String) {
        let workdir = consoleHolder.model?.state.order
            .compactMap { consoleHolder.model?.state.turns[$0]?.turn.workdir }
            .first ?? ""
        let sessionID = selectedSessionID ?? ""
        openDrawer(PadFileDrawerTarget(
            request: FileRequest.path(path, workdir: workdir, sessionID: sessionID),
            diffText: nil
        ))
    }

    private var activeServerOrCrash: ServerConnection {
        // The console pair only exists while a server is active; the guard
        // keeps the types honest without unwrapping in the view tree.
        manager.activeServer ?? ServerConnection(
            id: UUID(), name: "missing", baseURL: "http://invalid.local",
            authKind: .none, username: "", createdAt: Date()
        )
    }

    private var activeCredential: PodiumCredential {
        if let server = manager.activeServer {
            return manager.credential(for: server)
        }
        return PodiumCredential(authKind: .none, username: "", credential: nil)
    }

    private var turnCount: Int {
        consoleHolder.model?.state.order.count ?? 0
    }

    private var fileCount: Int {
        consoleHolder.model.map { FileSummary.sessionRows(from: $0.state).count } ?? 0
    }

    // MARK: - Bar toggles

    /// 180 ms animated switches (design §3.3); instant under Reduce Motion.
    /// The collapsed state persists on this device — switching sessions does
    /// not change it.
    private func toggleLeftBar(_ collapse: Bool) {
        let apply = {
            do {
                try preferences.setLeftBarCollapsed(collapse)
            } catch {
                // A failed write keeps the previous state visible; the
                // toggle simply did not happen.
            }
        }
        if reduceMotion {
            apply()
        } else {
            withAnimation(.easeInOut(duration: PadShellMetrics.barAnimationDuration)) {
                apply()
            }
        }
    }

    private func toggleRightBar(_ collapse: Bool) {
        let apply = {
            do {
                try preferences.setRightBarCollapsed(collapse)
            } catch {
                // Same as the left bar: a failed write changes nothing.
            }
        }
        if reduceMotion {
            apply()
        } else {
            withAnimation(.easeInOut(duration: PadShellMetrics.barAnimationDuration)) {
                apply()
            }
        }
    }

    /// The system Reduce Motion switch: no displacement animation then.
    private var reduceMotion: Bool {
        UIAccessibility.isReduceMotionEnabled
    }

    // MARK: - Appearance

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

    private var listModel: SessionListModel? { listModelHolder.model }
}
