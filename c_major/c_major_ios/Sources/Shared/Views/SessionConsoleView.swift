import SwiftUI

/// The message console (design §3.2 "消息执行台"): session header, timeline,
/// human-request banner, queue rows and the input area. Both devices use
/// this screen; only the composer view differs (Phone above the keyboard,
/// Pad in the central column once Phase 4 builds the three-column layout).
struct SessionConsoleView: View {
    let server: ServerConnection
    let sessionID: String
    private let credential: PodiumCredential

    @Environment(\.dismiss) private var dismiss
    @StateObject private var model: SessionConsoleModel
    @StateObject private var composer: ComposerModel
    @State private var showingHumanSheet = false

    /// One file the console wants to open in the content page: the request
    /// plus the diff when the entry was an edit tool call (design §3.5).
    struct OpenFile: Equatable {
        let request: FileRequest
        let diffText: String?
    }

    /// The pushed file content page (Web drawer entries become push pages —
    /// design §3.2). Nil = not showing.
    @State private var openFile: OpenFile?
    @State private var showingFiles = false
    @State private var showingTerminal = false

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
                }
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
        // Drawer-equivalent entries become pushed pages (design §3.2/§3.5):
        // the FILES summary, the terminal and every file content page live
        // one push away from the console.
        .toolbar {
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
        .navigationDestination(isPresented: Binding(
            get: { openFile != nil },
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
        .navigationDestination(isPresented: $showingFiles) {
            FileSummaryPage(
                server: server,
                credential: credential,
                state: model.state,
                onOpenAbsolutePath: openAbsolutePath
            )
        }
        .navigationDestination(isPresented: $showingTerminal) {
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

    /// The composer, device-selected. The Pad container swaps in its own
    /// layout in Phase 4; the composer model stays the same object.
    @ViewBuilder
    private var composerArea: some View {
        if UIDevice.current.userInterfaceIdiom == .pad {
            PadComposerView(model: composer)
        } else {
            PhoneComposerView(model: composer)
        }
    }

    // MARK: - File opening (tool chips, FILES rows, message links)

    /// Routes one row's file request to the content page.
    private func handleFileAction(_ action: FileOpenAction) {
        switch action {
        case .absolutePath(let path, let workdir):
            openAbsolutePath(path, workdirContext: workdir)
        case .toolTarget(let path, let tool):
            openToolTarget(path, tool: tool)
        case .attachment(let name, let attachmentSessionID):
            openFile = OpenFile(
                request: .uploaded(name: name, sessionID: attachmentSessionID),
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
        openFile = OpenFile(
            request: .path(path, workdir: workdir, sessionID: sessionID),
            diffText: nil
        )
    }

    /// Opens a tool call's file target: an edit call also carries its diff
    /// for the DIFF view (web S2.8 parity).
    private func openToolTarget(_ path: String, tool: ToolCallRecord) {
        let workdir = model.state.turns[tool.turnID]?.turn.workdir ?? sessionWorkdir ?? ""
        openFile = OpenFile(
            request: .path(path, workdir: workdir, sessionID: sessionID),
            diffText: FileSummary.diffText(for: tool)
        )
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
