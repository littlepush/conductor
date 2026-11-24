import SwiftUI

/// The Campus iPad workspace: a 200 pt session column, a centered reading
/// column and a 238 pt inspector. Each column owns its header and tools.
/// The side columns collapse to 52 pt and 48 pt without changing the reading
/// width. Files, terminal and Settings keep their existing presentation.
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
    let onOpenSettings: () -> Void
    let selectedSessionID: String?

    @ObservedObject private var preferences: PadPreferencesStore
    @StateObject private var listModelHolder = SessionListModelHolder()

    @State private var showingNewSession = false
    @State private var showingSessionHistory = false
    @State private var showingServersSheet = false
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
    @Binding var inspectorSelection: PadInspectorSelection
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
        onOpenSettings: @escaping () -> Void,
        fileDrawerTargets: Binding<[String: PadFileDrawerTarget]>,
        showingTerminalPanel: Binding<Bool>,
        inspectorSelection: Binding<PadInspectorSelection>
    ) {
        self.manager = manager
        self.appearanceModel = appearanceModel
        self.consoleHolder = consoleHolder
        self.shellWidth = shellWidth
        self.selectedSessionID = selectedSessionID
        self.onSelectSession = onSelectSession
        self.onOpenSettings = onOpenSettings
        self._fileDrawerTargets = fileDrawerTargets
        self._showingTerminalPanel = showingTerminalPanel
        self._inspectorSelection = inspectorSelection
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
        ZStack(alignment: .bottom) {
            columns
            if showingTerminalPanel, let server = manager.activeServer {
                terminalPanel(server: server)
            }
        }
        .background(palette.color(.bgBase))
        // The skin governs the whole Pad surface: chrome paints with the
        // palette, and the matching scheme keeps system-adaptive content
        // readable on it (design §3.3 — the built-ins cover the iPad
        // pages, not only the bars). The palette also travels through the
        // environment, so the shared console, composer and list views
        // render the same Graphite/Silver chrome without each view
        // resolving the store. Overlay content (the file drawer) and
        // the terminal panel receive the palette explicitly — an
        // `.overlay` attached after this point would not inherit a
        // `.environment` value set here.
        .preferredColorScheme(palette.preferredColorScheme)
        .tint(palette.color(.accent))
        .environment(\.skinPalette, palette)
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
        .sheet(isPresented: $showingServersSheet) {
            NavigationStack {
                ConnectionListView(manager: manager, conductor: services.conductor)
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
        .sheet(isPresented: $showingSessionHistory) {
            NavigationStack {
                if let server = manager.activeServer {
                    PadHistoryListView(
                        server: server,
                        credential: manager.credential(for: server),
                        palette: palette,
                        onOpen: { sessionID in
                            showingSessionHistory = false
                            onSelectSession(sessionID)
                        }
                    )
                    .navigationTitle("Open session")
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button("Cancel") { showingSessionHistory = false }
                        }
                    }
                }
            }
            .preferredColorScheme(palette.preferredColorScheme)
            .tint(palette.color(.accent))
        }
        .onReceive(NotificationCenter.default.publisher(for: .openCreatedSession)) { notification in
            guard let sessionID = notification.userInfo?["sessionID"] as? String else { return }
            showingNewSession = false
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

    // MARK: - Three columns

    private var columns: some View {
        HStack(spacing: 0) {
            leftColumn
            if showingNewSession, let server = manager.activeServer {
                NewSessionView(
                    server: server,
                    credential: manager.credential(for: server),
                    draftStore: services.draftStore,
                    uploader: services.uploader,
                    onCancel: { showingNewSession = false }
                )
            } else {
                centerColumn
                rightColumn
            }
        }
    }

    @ViewBuilder
    private var leftColumn: some View {
        if preferences.leftBarCollapsed {
            VStack(spacing: 6) {
                ConductorMark(size: 20)
                    .padding(.bottom, 4)
                railButton("sidebar.left", "Expand the session list") {
                    toggleLeftBar(false)
                }
                railButton("plus", "New session") {
                    if manager.activeServer != nil { showingNewSession = true }
                }
                railButton("magnifyingglass", "Find a session") {
                    toggleLeftBar(false)
                    searchFocused = true
                }
                railButton("archivebox", "Open session") {
                    showingSessionHistory = true
                }
                Spacer()
                railButton("terminal", "Toggle the terminal panel") {
                    showingTerminalPanel.toggle()
                }
                railButton("gearshape", "Open Settings") {
                    onOpenSettings()
                }
            }
            .padding(.vertical, 12)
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
                    showingNewSession = false
                    onSelectSession(sessionID)
                },
                onNewSession: { showingNewSession = true },
                onOpenSession: { showingSessionHistory = true },
                onOpenServers: { showingServersSheet = true },
                onToggleTerminal: { showingTerminalPanel.toggle() },
                onOpenSettings: onOpenSettings,
                onCollapse: { toggleLeftBar(true) },
                terminalOpen: showingTerminalPanel,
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

    private func railButton(
        _ systemImage: String,
        _ label: String,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.system(size: 15))
                .foregroundStyle(palette.color(.textSecondary))
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }

    @ViewBuilder
    private var centerColumn: some View {
        // Side-column collapse changes the free space around this view, not
        // its width. ZStack keeps it centered between the current edges.
        let contentWidth = PadShellMetrics.centerColumnWidth(totalWidth: shellWidth)
        ZStack {
            palette.color(.contentBackground)
            if let model = consoleHolder.model, let composer = consoleHolder.composer {
                VStack(spacing: 0) {
                    centerHeader(model: model)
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
                }
                .frame(width: contentWidth)
            } else {
                VStack(spacing: 10) {
                    Image(systemName: "bubble.left.and.bubble.right")
                        .font(.largeTitle)
                        .foregroundStyle(palette.color(.textDim))
                    Text("Select a session on the left, or create a new one.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .overlay(alignment: .topTrailing) {
                    inspectorToggleButton
                        .padding(.trailing, 8)
                }
            }
        }
        .frame(maxWidth: .infinity)
    }

    private func centerHeader(model: SessionConsoleModel) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                if let workdir = currentWorkdir {
                    Label(workdir, systemImage: "folder")
                        .font(.caption.monospaced())
                        .foregroundStyle(palette.color(.textSecondary))
                        .lineLimit(1)
                }
                Text(model.title ?? "Session")
                    .campusTextStyle(.sessionTitle)
                    .foregroundStyle(palette.color(.textPrimary))
                    .lineLimit(1)
            }
            Spacer(minLength: 8)
            inspectorToggleButton
        }
        .padding(.leading, 24)
        .padding(.trailing, 8)
        .frame(minHeight: 68)
    }

    private var currentWorkdir: String? {
        consoleHolder.model?.state.order
            .compactMap { consoleHolder.model?.state.turns[$0]?.turn.workdir }
            .first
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
                artifactsByTurn: consoleHolder.model?.artifactsByTurn ?? [:],
                artifactsLoadKey: { entry in
                    consoleHolder.model?.artifactsLoadKey(for: entry) ?? entry.turn.status
                },
                onLoadArtifacts: { turnID, loadKey in
                    await consoleHolder.model?.loadArtifactsIfStale(
                        turnID: turnID,
                        loadKey: loadKey
                    )
                },
                onOpenArtifact: { turnID, name in
                    artifactSheet = .preview(turnID: turnID, name: name)
                },
                onOpenAbsolutePath: { path in
                    openDrawerForAbsolutePath(path)
                },
                selection: $inspectorSelection
            )
            .frame(width: PadShellMetrics.rightBarExpanded)
            .background(palette.color(.bgPanel))
            .overlay(alignment: .leading) {
                Divider()
            }
        }
    }

    private var inspectorToggleButton: some View {
        Button {
            toggleRightBar(!preferences.rightBarCollapsed)
        } label: {
            Image(systemName: "sidebar.right")
                .frame(width: 44, height: 44)
        }
        .buttonStyle(.plain)
        .foregroundStyle(palette.color(.textSecondary))
        .accessibilityLabel(
            preferences.rightBarCollapsed ? "Expand the inspector" : "Collapse the inspector"
        )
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
            },
            selectTurn: { turnID in
                inspectorSelection.tab = .turns
                inspectorSelection.selectedTurnID = turnID
                toggleRightBar(false)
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
        preferences.palette(for: manager.activeServer?.id, customSkins: appearanceModel.skins)
    }

    private var listModel: SessionListModel? { listModelHolder.model }
}
