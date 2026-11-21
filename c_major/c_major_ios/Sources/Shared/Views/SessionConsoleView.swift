import SwiftUI

/// How the console's drawer-equivalent entries open (design §3.2/§3.3):
/// iPhone pushes them as pages; iPad routes them to the shell's overlays
/// (720 pt file drawer, bottom terminal panel, FILES tab).
struct ConsoleOverlayRouting {
    /// Opens one file target; the diff text accompanies edit-tool entries.
    let openFile: (FileRequest, String?) -> Void
    /// Opens the session's FILES summary.
    let openFilesSummary: () -> Void
    /// Opens the server terminal.
    let openTerminal: () -> Void
}

/// The message console (design §3.2 "消息执行台"): session header, timeline,
/// human-request banner, queue rows and the input area. iPhone owns its
/// model pair and pushes detail pages; iPad receives the shell-owned pair
/// and hands file/terminal entries to the shell overlays. Both devices use
/// the same body view below.
struct SessionConsoleView: View {
    let server: ServerConnection
    let sessionID: String
    private let credential: PodiumCredential

    @StateObject private var model: SessionConsoleModel
    @StateObject private var composer: ComposerModel

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        sessionID: String,
        draftStore: DraftStore,
        uploader: AttachmentUploader
    ) {
        self.server = server
        self.sessionID = sessionID
        self.credential = credential
        let console = SessionConsoleModel(server: server, credential: credential, sessionID: sessionID)
        _model = StateObject(wrappedValue: console)
        _composer = StateObject(wrappedValue: ComposerModel(
            server: server,
            credential: credential,
            sessionKey: sessionID,
            draftStore: draftStore,
            uploader: uploader,
            console: console
        ))
    }

    var body: some View {
        ConsoleBodyView(
            server: server,
            sessionID: sessionID,
            credential: credential,
            model: model,
            composer: composer
        )
    }
}

/// The console content shared by both page containers. The model pair comes
/// from the caller (the iPhone page or the iPad shell) so the shell's right
/// column can read the same timeline state.
struct ConsoleBodyView: View {
    let server: ServerConnection
    let sessionID: String
    private let credential: PodiumCredential
    @ObservedObject var model: SessionConsoleModel
    @ObservedObject var composer: ComposerModel

    /// Drawer-equivalent routing (iPad). Nil = push pages (iPhone).
    var overlayRouting: ConsoleOverlayRouting?
    /// The position to restore on the first fill (iPad window switch).
    var savedReadingPosition: TimelineReadingPosition? = nil
    /// Reports the reader's position while scrolling (iPad keeps it per
    /// session; nil on iPhone).
    var onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil

    init(
        server: ServerConnection,
        sessionID: String,
        credential: PodiumCredential,
        model: SessionConsoleModel,
        composer: ComposerModel,
        overlayRouting: ConsoleOverlayRouting? = nil,
        savedReadingPosition: TimelineReadingPosition? = nil,
        onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil
    ) {
        self.server = server
        self.sessionID = sessionID
        self.credential = credential
        self.model = model
        self.composer = composer
        self.overlayRouting = overlayRouting
        self.savedReadingPosition = savedReadingPosition
        self.onReadingPositionChanged = onReadingPositionChanged
    }

    @State private var showingHumanSheet = false
    /// The pushed file content page (iPhone). Nil = not showing.
    @State private var openFile: OpenFile?
    @State private var showingFiles = false
    @State private var showingTerminal = false

    /// One file the console wants to open in the content page: the request
    /// plus the diff when the entry was an edit tool call (design §3.5).
    struct OpenFile: Equatable {
        let request: FileRequest
        let diffText: String?
    }

    var body: some View {
        VStack(spacing: 0) {
            connectionBar
            // The timeline owns the only scroll container on this screen.
            // The queue and the human-request banner sit pinned above the
            // input area (design §3.2: the waiting request belongs to the
            // input area, not to the reading flow) — nesting another
            // ScrollView here would make the timeline's bottom detection
            // measure the wrong viewport.
            MessageTimelineView(
                state: model.state,
                collapsedGroups: model.collapsedGroups,
                onToggleGroup: { key in
                    if model.collapsedGroups.contains(key) {
                        model.collapsedGroups.remove(key)
                    } else {
                        model.collapsedGroups.insert(key)
                    }
                },
                onOpenFile: { action in
                    handleFileAction(action)
                },
                savedReadingPosition: savedReadingPosition,
                onReadingPositionChanged: onReadingPositionChanged
            )
            if let error = model.loadError {
                loadErrorView(error)
                    .padding(.horizontal)
                    .padding(.bottom, 4)
            }
            if !model.state.queue.isEmpty {
                QueueListView(
                    items: model.state.queue,
                    busyQueueIDs: Set(model.busyActions.compactMap { action in
                        if case .queueAction(let id) = action { return id }
                        return nil
                    }),
                    onRun: { item in Task { await model.runQueuedNow(item) } },
                    onEdit: { item in Task { await model.withdrawQueued(item, refill: true) } },
                    onRemove: { item in Task { await model.withdrawQueued(item, refill: false) } }
                )
                .padding(.horizontal)
                .padding(.bottom, 4)
            }
            if let waiting = model.waiting {
                HumanRequestBanner(
                    turn: waiting.turn,
                    request: waiting.request,
                    busy: model.busyActions.contains(.answering),
                    onVerdict: { option in
                        Task {
                            _ = await model.submitHumanAnswer(.verdict(option), turnID: waiting.turn.turnID)
                        }
                    },
                    onOpenSheet: { showingHumanSheet = true }
                )
                .padding(.horizontal)
                .padding(.bottom, 4)
            }
            composerArea
        }
        .navigationTitle(model.title ?? "Session")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        // Drawer-equivalent entries become pushed pages on iPhone (design
        // §3.2/§3.5); iPad routes them through the shell overlays instead,
        // so the push destinations and the toolbar buttons only exist for
        // the push routing.
        .toolbar {
            if overlayRouting == nil {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button {
                        showingFiles = true
                    } label: {
                        Image(systemName: "folder")
                    }
                    .accessibilityLabel("Files changed in this session")
                    Button {
                        showingTerminal = true
                    } label: {
                        Image(systemName: "terminal")
                    }
                    .accessibilityLabel("Open the server terminal")
                }
            }
        }
        .navigationDestination(isPresented: Binding(
            get: { overlayRouting == nil && openFile != nil },
            set: { if !$0 { openFile = nil } }
        )) {
            if let file = openFile {
                FileContentView(
                    server: server,
                    credential: credential,
                    request: file.request,
                    diffText: file.diffText,
                    onOpenAbsolutePath: openAbsolutePath
                )
            }
        }
        .navigationDestination(isPresented: Binding(
            get: { overlayRouting == nil && showingFiles },
            set: { if !$0 { showingFiles = false } }
        )) {
            FileSummaryPage(
                server: server,
                credential: credential,
                state: model.state,
                onOpenAbsolutePath: openAbsolutePath
            )
        }
        .navigationDestination(isPresented: Binding(
            get: { overlayRouting == nil && showingTerminal },
            set: { if !$0 { showingTerminal = false } }
        )) {
            TerminalPage(server: server, credential: credential)
        }
        .task {
            model.start()
            composer.syncTakeOver(with: model)
        }
        .onDisappear {
            composer.persistNow()
        }
        .onChange(of: model.waiting?.request.requestID ?? "") {
            composer.syncTakeOver(with: model)
        }
        .onChange(of: model.refillCandidate) { candidate in
            guard let candidate else { return }
            composer.consumeRefill(candidate)
            model.refillCandidate = nil
        }
        .sheet(isPresented: $showingHumanSheet) {
            if let waiting = model.waiting {
                HumanRequestSheet(
                    turn: waiting.turn,
                    request: waiting.request,
                    onSubmit: { body in
                        await model.submitHumanAnswer(body, turnID: waiting.turn.turnID)
                    },
                    onDecline: {
                        await model.submitHumanAnswer(.decline, turnID: waiting.turn.turnID)
                    }
                )
            }
        }
    }

    /// The composer, device-selected. The Pad container hosts it in the
    /// central column; the Phone one sits above the keyboard.
    @ViewBuilder
    private var composerArea: some View {
        if UIDevice.current.userInterfaceIdiom == .pad {
            PadComposerView(model: composer)
        } else {
            PhoneComposerView(model: composer)
        }
    }

    // MARK: - File opening (tool chips, FILES rows, message links)

    /// Routes one row's file request: through the shell overlay when the
    /// container provides one, otherwise to the pushed content page.
    private func handleFileAction(_ action: FileOpenAction) {
        switch action {
        case .absolutePath(let path, let workdir):
            openAbsolutePath(path, workdirContext: workdir)
        case .toolTarget(let path, let tool):
            openToolTarget(path, tool: tool)
        case .attachment(let name, let attachmentSessionID):
            openFileTarget(
                FileRequest.uploaded(name: name, sessionID: attachmentSessionID),
                diffText: nil
            )
        }
    }

    /// Opens an absolute server path in the content page (api.md §13.4):
    /// inside the turn workdir → session endpoints, outside → the file's
    /// own directory as the browse root. `workdirContext` is the opening
    /// row's turn workdir when known; the session's first workdir fills in
    /// for links without one.
    private func openAbsolutePath(_ path: String, workdirContext: String?) {
        let workdir = workdirContext ?? sessionWorkdir ?? ""
        openFileTarget(FileRequest.path(path, workdir: workdir, sessionID: sessionID), diffText: nil)
    }

    /// Opens a tool call's file target: an edit call also carries its diff
    /// for the DIFF view (web S2.8 parity).
    private func openToolTarget(_ path: String, tool: ToolCallRecord) {
        let workdir = model.state.turns[tool.turnID]?.turn.workdir ?? sessionWorkdir ?? ""
        openFileTarget(
            FileRequest.path(path, workdir: workdir, sessionID: sessionID),
            diffText: FileSummary.diffText(for: tool)
        )
    }

    private func openFileTarget(_ request: FileRequest, diffText: String?) {
        if let routing = overlayRouting {
            routing.openFile(request, diffText)
        } else {
            openFile = OpenFile(request: request, diffText: diffText)
        }
    }

    /// The first turn's workdir — the fallback context for paths opened
    /// from places without their own turn (message links, FILES rows).
    private var sessionWorkdir: String? {
        model.state.order.compactMap { model.state.turns[$0]?.turn.workdir }.first
    }

    private var connectionBar: some View {
        HStack(spacing: 8) {
            Circle()
                .fill(phaseColor)
                .frame(width: 8, height: 8)
            Text(phaseText)
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            if let error = model.actionError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(.red)
                    .lineLimit(2)
                    .frame(maxWidth: 280, alignment: .trailing)
            }
        }
        .padding(.horizontal)
        .padding(.vertical, 6)
    }

    private var phaseColor: Color {
        switch model.phase {
        case .live: return .green
        case .connecting, .loading: return .orange
        case .offline: return .red
        }
    }

    private var phaseText: String {
        switch model.phase {
        case .live: return "Live"
        case .connecting: return "Connecting"
        case .loading: return "Loading history"
        case .offline: return "Offline — reconnecting"
        }
    }

    private func loadErrorView(_ error: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(error, systemImage: "exclamationmark.triangle")
                .font(.footnote)
                .foregroundStyle(.red)
            Button("Retry") {
                model.retryLoad()
            }
            .buttonStyle(.bordered)
        }
        .padding(10)
        .background(Color.red.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }
}
