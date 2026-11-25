import SwiftUI

/// How the console's drawer-equivalent entries open (design §3.2/§3.3):
/// iPhone pushes them as pages; iPad routes them to the shell's overlays
/// (720 pt file drawer, bottom terminal panel, FILES tab). Artifacts are
/// preview pages: the shell presents them as sheets next to the drawer.
struct ConsoleOverlayRouting {
    /// Opens one file target; the diff text accompanies edit-tool entries.
    let openFile: (FileRequest, String?) -> Void
    /// Opens the session's FILES summary.
    let openFilesSummary: () -> Void
    /// Opens the server terminal.
    let openTerminal: () -> Void
    /// Opens one artifact's preview page (turn id, artifact name).
    let openArtifact: (String, String) -> Void
    /// Opens a turn's artifact list (turn id).
    let openArtifacts: (String) -> Void
    /// Selects one turn in the iPad inspector.
    let selectTurn: (String) -> Void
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
    private let savedReadingPosition: TimelineReadingPosition?
    private let onReadingPositionChanged: ((TimelineReadingPosition) -> Void)?
    private let compactPadSettingsAction: (() -> Void)?

    @StateObject private var model: SessionConsoleModel
    @StateObject private var composer: ComposerModel

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        sessionID: String,
        draftStore: DraftStore,
        uploader: AttachmentUploader,
        savedReadingPosition: TimelineReadingPosition? = nil,
        onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil,
        compactPadSettingsAction: (() -> Void)? = nil
    ) {
        self.server = server
        self.sessionID = sessionID
        self.credential = credential
        self.savedReadingPosition = savedReadingPosition
        self.onReadingPositionChanged = onReadingPositionChanged
        self.compactPadSettingsAction = compactPadSettingsAction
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
        GeometryReader { geometry in
            ConsoleBodyView(
                server: server,
                sessionID: sessionID,
                credential: credential,
                model: model,
                composer: composer,
                savedReadingPosition: savedReadingPosition,
                onReadingPositionChanged: onReadingPositionChanged,
                compactPadSettingsAction: compactPadSettingsAction,
                workspaceWidth: geometry.size.width
            )
        }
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
    /// The app-wide services — the in-app web pages live there, so the
    /// same container serves both devices from the window root (design
    /// §4.4).
    @EnvironmentObject private var services: AppServices

    @Environment(\.skinPalette) private var palette
    @Environment(\.dismiss) private var dismiss
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass

    /// Drawer-equivalent routing (iPad). Nil = push pages (iPhone).
    var overlayRouting: ConsoleOverlayRouting?
    /// The position to restore on the first fill (iPad window switch).
    var savedReadingPosition: TimelineReadingPosition? = nil
    /// Reports the reader's position while scrolling (iPad keeps it per
    /// session; nil on iPhone).
    var onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil
    /// Narrow iPad navigation adds Settings beside Files. When present,
    /// Terminal moves from the navigation bar into the iPad composer row.
    var compactPadSettingsAction: (() -> Void)? = nil
    /// The full workspace width, before the iPad shell narrows the reading
    /// column. It keeps the request banner on the shell's layout policy.
    var workspaceWidth: CGFloat

    init(
        server: ServerConnection,
        sessionID: String,
        credential: PodiumCredential,
        model: SessionConsoleModel,
        composer: ComposerModel,
        overlayRouting: ConsoleOverlayRouting? = nil,
        savedReadingPosition: TimelineReadingPosition? = nil,
        onReadingPositionChanged: ((TimelineReadingPosition) -> Void)? = nil,
        compactPadSettingsAction: (() -> Void)? = nil,
        workspaceWidth: CGFloat
    ) {
        self.server = server
        self.sessionID = sessionID
        self.credential = credential
        self.model = model
        self.composer = composer
        self.overlayRouting = overlayRouting
        self.savedReadingPosition = savedReadingPosition
        self.onReadingPositionChanged = onReadingPositionChanged
        self.compactPadSettingsAction = compactPadSettingsAction
        self.workspaceWidth = workspaceWidth
    }

    /// One file the console wants to open in the content page: the request
    /// plus the diff when the entry was an edit tool call (design §3.5).
    struct OpenFile: Equatable {
        let request: FileRequest
        let diffText: String?
    }

    @State private var showingHumanSheet = false
    /// Unsubmitted answers remain here when the answer page closes. A new
    /// waiting request gets a different key and therefore a blank draft.
    @State private var humanAnswerDraft: HumanRequestDraft?
    /// The pushed file content page (iPhone). Nil = not showing.
    @State private var openFile: OpenFile?
    @State private var showingFiles = false
    @State private var showingTerminal = false
    /// The queue deck's expansion stage (design plates 16–18, iPhone).
    @State private var deckStage: QueueDeckStage = .collapsed
    /// The pushed artifact pages (iPhone). Nil = not showing.
    @State private var openArtifactTarget: ArtifactTarget?
    @State private var artifactsTurnID: String?
    /// The iPhone turn detail page. iPad routes the same selection into its
    /// inspector instead of pushing this page.
    @State private var turnDetailsTurnID: String?

    /// One artifact the console wants to preview: the owning turn and the
    /// artifact name (the page refetches the current value).
    struct ArtifactTarget: Equatable {
        let turnID: String
        let name: String
    }

    var body: some View {
        VStack(spacing: 0) {
            if isPad, showingHumanSheet, let waiting = model.waiting {
                humanRequestAnswerView(for: waiting)
            } else {
                standardConsoleContent
            }
        }
        .navigationTitle(model.title ?? "Session")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .navigationBarBackButtonHidden(showsCustomSessionHeader)
        .navigationBarHidden(showsCustomSessionHeader)
        // The deck resets when its queue drains (the empty state hides the
        // bar entirely — design plate 52).
        .onChange(of: model.state.queue) { queue in
            if queue.isEmpty, deckStage != .collapsed {
                collapseDeck()
            }
        }
        // Drawer-equivalent entries become pushed pages on iPhone (design
        // §3.2/§3.5); iPad routes them through the shell overlays instead,
        // so the push destinations and the toolbar buttons only exist for
        // the push routing.
        .toolbar {
            if overlayRouting == nil, isPad {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button {
                        showingFiles = true
                    } label: {
                        Image(systemName: "folder")
                    }
                    .accessibilityLabel("Files changed in this session")
                    if let turnID = currentTurnID {
                        Button {
                            routeTurnDetails(turnID: turnID)
                        } label: {
                            Text("Turn details")
                                .campusTextStyle(.caption)
                        }
                        .accessibilityLabel("Open turn details")
                    }
                    if let compactPadSettingsAction {
                        Button(action: compactPadSettingsAction) {
                            Image(systemName: "gearshape")
                        }
                        .accessibilityLabel("Open Settings")
                    } else {
                        Button {
                            showingTerminal = true
                        } label: {
                            Image(systemName: "terminal")
                        }
                        .accessibilityLabel("Open the server terminal")
                    }
                }
            }
        }
        .navigationDestination(isPresented: Binding(
            get: { overlayRouting == nil && turnDetailsTurnID != nil },
            set: { if !$0 { turnDetailsTurnID = nil } }
        )) {
            if let turnID = turnDetailsTurnID,
               let entry = model.state.turns[turnID] {
                TurnDetailsView(
                    entry: entry,
                    turnNumber: TurnPresentation.number(for: turnID, in: model.state),
                    artifacts: model.artifacts(forTurn: turnID),
                    onOpenArtifact: { name in
                        openArtifactTarget = ArtifactTarget(turnID: turnID, name: name)
                    }
                )
                .task(id: "details-artifacts-\(turnID)-\(model.artifactsLoadKey(for: entry))") {
                    await model.loadArtifactsIfStale(
                        turnID: turnID,
                        loadKey: model.artifactsLoadKey(for: entry)
                    )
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
        .navigationDestination(isPresented: Binding(
            get: { overlayRouting == nil && artifactsTurnID != nil },
            set: { if !$0 { artifactsTurnID = nil } }
        )) {
            if let turnID = artifactsTurnID {
                ArtifactsPage(
                    server: server,
                    credential: credential,
                    sessionID: sessionID,
                    turnID: turnID,
                    artifacts: model.artifacts(forTurn: turnID),
                    jobStatus: { model.jobStatus(jobID: $0, turnID: turnID) }
                )
            }
        }
        .navigationDestination(isPresented: Binding(
            get: { overlayRouting == nil && openArtifactTarget != nil },
            set: { if !$0 { openArtifactTarget = nil } }
        )) {
            if let target = openArtifactTarget {
                ArtifactPreviewPage(
                    server: server,
                    credential: credential,
                    sessionID: sessionID,
                    turnID: target.turnID,
                    name: target.name
                )
            }
        }
        .task {
            model.start()
            composer.restoreSelectorsIfNeeded(from: model.latestTurn)
            composer.syncTakeOver(with: model)
        }
        .onDisappear {
            composer.persistNow()
            // Leaving the console stops the model: the session channel and
            // the artifact re-check chains end here, and nothing keeps
            // requesting after the user moved on (the Pad shell manages
            // its own model pair — overlay routing marks it). A pushed
            // file/terminal page also fires onDisappear for this view
            // while it stays in the stack, so only a real leave (nothing
            // pushed) stops anything.
            if overlayRouting == nil, openFile == nil, !showingFiles, !showingTerminal {
                model.stop()
            }
        }
        .onChange(of: model.waitingKey) {
            composer.syncTakeOver(with: model)
        }
        .onChange(of: model.latestTurnID) {
            composer.restoreSelectorsIfNeeded(from: model.latestTurn)
        }
        .onChange(of: currentHumanRequestDraftKey) {
            handleHumanRequestChange()
        }
        .onChange(of: model.refillCandidate) { candidate in
            guard let candidate else { return }
            composer.consumeRefill(candidate)
            model.refillCandidate = nil
        }
        .fullScreenCover(isPresented: phoneHumanAnswerPresentation) {
            if let waiting = model.waiting {
                humanRequestAnswerView(for: waiting)
            }
        }
    }

    @ViewBuilder
    private var standardConsoleContent: some View {
        if showsCustomSessionHeader {
            sessionPageHeader
        }
        if !showsCompactPadSessionHeader {
            connectionBar
        }
        waitingRequestSummary
        // The timeline owns the only scroll container on this screen. The
        // waiting summary stays below the session header and above the
        // reading flow. The queue and composer remain pinned below it.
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
            onOpenFile: handleFileAction,
            onOpenWebLink: { url in services.webPages.open(url: url) },
            artifactsByTurn: model.artifactsByTurn,
            artifactsLoadKey: { entry in model.artifactsLoadKey(for: entry) },
            onLoadArtifacts: { turnID, loadKey in
                await model.loadArtifactsIfStale(turnID: turnID, loadKey: loadKey)
            },
            onOpenArtifact: routeArtifactPreview,
            onOpenArtifacts: routeArtifactsList,
            onOpenTurnDetails: routeTurnDetails,
            savedReadingPosition: savedReadingPosition,
            onReadingPositionChanged: onReadingPositionChanged
        )
        .overlay(alignment: .bottom) {
            if !isPad, !model.state.queue.isEmpty, deckStage != .collapsed {
                QueueDeckPanel(
                    items: model.state.queue,
                    busyQueueIDs: busyQueueIDs,
                    stage: deckStage,
                    onStageChange: { newStage in
                        withAnimation(.spring(response: 0.35, dampingFraction: 0.85)) {
                            deckStage = newStage
                        }
                    },
                    onCollapse: collapseDeck,
                    onRun: { item in Task { await model.runQueuedNow(item) } },
                    onEdit: { item in Task { await model.withdrawQueued(item, refill: true) } },
                    onRemove: { item in Task { await model.withdrawQueued(item, refill: false) } }
                )
                .padding(.horizontal, 12)
                .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        if let error = model.loadError {
            loadErrorView(error)
                .padding(.horizontal)
                .padding(.bottom, 4)
        }
        pinnedControls
    }

    private var phoneHumanAnswerPresentation: Binding<Bool> {
        Binding(
            get: { !isPad && showingHumanSheet },
            set: { if !$0 { showingHumanSheet = false } }
        )
    }

    private func humanRequestAnswerView(
        for waiting: (turn: Turn, request: WaitingRequest)
    ) -> some View {
        let key = humanRequestDraftKey(for: waiting)
        return HumanRequestSheet(
            turn: waiting.turn,
            request: waiting.request,
            draft: humanAnswerDraftBinding(for: waiting),
            onSubmit: { body in
                let accepted = await model.submitHumanAnswer(
                    body, turnID: waiting.turn.turnID
                )
                if accepted { humanAnswerDraft = nil }
                return accepted
            },
            onDecline: {
                let accepted = await model.submitHumanAnswer(
                    .decline, turnID: waiting.turn.turnID
                )
                if accepted { humanAnswerDraft = nil }
                return accepted
            },
            onClose: { showingHumanSheet = false }
        )
        .id(key)
    }

    // MARK: - Queue deck area

    private var busyQueueIDs: Set<String> {
        Set(model.busyActions.compactMap { action in
            if case .queueAction(let id) = action { return id }
            return nil
        })
    }

    private var currentHumanRequestDraftKey: HumanRequestDraftKey? {
        model.waiting.map(humanRequestDraftKey(for:))
    }

    private func humanRequestDraftKey(
        for waiting: (turn: Turn, request: WaitingRequest)
    ) -> HumanRequestDraftKey {
        HumanRequestDraftKey(
            turnID: waiting.turn.turnID,
            waitKind: waiting.turn.waitKind,
            request: waiting.request
        )
    }

    private func preparedHumanAnswerDraft(
        for waiting: (turn: Turn, request: WaitingRequest)
    ) -> HumanRequestDraft {
        let questions = HumanRequestAnswer.questions(of: waiting.request)
        return HumanRequestDraft.prepared(
            key: humanRequestDraftKey(for: waiting),
            questions: questions,
            existing: humanAnswerDraft
        )
    }

    private func humanAnswerDraftBinding(
        for waiting: (turn: Turn, request: WaitingRequest)
    ) -> Binding<HumanRequestDraft> {
        let questions = HumanRequestAnswer.questions(of: waiting.request)
        let key = humanRequestDraftKey(for: waiting)
        return Binding(
            get: {
                HumanRequestDraft.prepared(
                    key: key,
                    questions: questions,
                    existing: humanAnswerDraft
                )
            },
            set: { humanAnswerDraft = $0 }
        )
    }

    private func openHumanRequestSheet() {
        guard let waiting = model.waiting else { return }
        humanAnswerDraft = preparedHumanAnswerDraft(for: waiting)
        showingHumanSheet = true
    }

    private func handleHumanRequestChange() {
        guard let waiting = model.waiting else {
            humanAnswerDraft = nil
            showingHumanSheet = false
            return
        }
        let prepared = preparedHumanAnswerDraft(for: waiting)
        if humanAnswerDraft?.key != prepared.key || showingHumanSheet {
            humanAnswerDraft = prepared
        }
    }

    private func collapseDeck() {
        withAnimation(.spring(response: 0.35, dampingFraction: 0.85)) {
            deckStage = .collapsed
        }
    }

    /// The queue's flow section above the human-request banner: the run
    /// status line, the withdrawn toast and the collapsed bar (plates
    /// 48–53). When the panel is expanded the bar steps aside — the panel
    /// replaces it visually.
    @ViewBuilder
    private var queueArea: some View {
        if !model.state.queue.isEmpty {
            VStack(spacing: 6) {
                QueueRunStatusLine(status: model.queueRunStatus)
                    .padding(.horizontal)
                if let withdrawn = model.withdrawnPrompt {
                    QueueWithdrawnToast(prompt: withdrawn)
                        .padding(.horizontal)
                }
                if isPad {
                    PadQueueInlineList(
                        items: model.state.queue,
                        busyQueueIDs: busyQueueIDs,
                        runStatus: model.queueRunStatus,
                        expanded: deckStage != .collapsed,
                        onToggle: {
                            withAnimation(.easeInOut(duration: 0.18)) {
                                deckStage = deckStage == .collapsed ? .open : .collapsed
                            }
                        },
                        onRetry: { Task { await model.retryFailedQueueRun() } },
                        onRun: { item in Task { await model.runQueuedNow(item) } },
                        onEdit: { item in Task { await model.withdrawQueued(item, refill: true) } },
                        onRemove: { item in Task { await model.withdrawQueued(item, refill: false) } }
                    )
                    .padding(.horizontal, 12)
                } else if deckStage == .collapsed {
                    QueueDeckBar(
                        items: model.state.queue,
                        busyQueueIDs: busyQueueIDs,
                        runStatus: model.queueRunStatus,
                        editingPrompt: model.editingQueuePrompt,
                        chevronDown: false,
                        onExpand: {
                            withAnimation(.spring(response: 0.35, dampingFraction: 0.85)) {
                                deckStage = .open
                            }
                        },
                        onRetry: { Task { await model.retryFailedQueueRun() } }
                    )
                    .padding(.horizontal, 12)
                    .padding(.bottom, 4)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
                }
            }
        }
    }

    /// The controls pinned to the bottom of the console: the queue area and
    /// the composer (design §3.2). Their measured height feeds the web
    /// floating button's keep-clear band —
    /// a fixed band cannot guarantee the collapsed page's button stays
    /// clear of sending and human answering when this stack grows taller
    /// (design §4.4).
    private var pinnedControls: some View {
        VStack(spacing: 0) {
            queueArea
            composerArea
        }
        .background(
            GeometryReader { geo in
                Color.clear
                    .onAppear {
                        services.webPages.reportPinnedBottomControlsHeight(geo.size.height)
                    }
                    .onChange(of: geo.size.height) { height in
                        services.webPages.reportPinnedBottomControlsHeight(height)
                    }
            }
        )
    }

    /// The current waiting request belongs directly below the session
    /// header, before the timeline starts (design §4.4).
    @ViewBuilder
    private var waitingRequestSummary: some View {
        if let waiting = model.waiting, composer.inputState.humanEntryWaiting {
            let inlineVerdict = HumanRequestBannerLayout.usesInlineVerdictSummary(
                isPad: isPad,
                totalWidth: workspaceWidth,
                horizontalSizeClassIsCompact: horizontalSizeClass == .compact,
                isVerdictPhase: waiting.request.kind == "verdict"
                    && waiting.request.isVerdictPhase
            )
            HumanRequestBanner(
                turn: waiting.turn,
                request: waiting.request,
                busy: model.busyActions.contains(.answering),
                workspaceWidth: workspaceWidth,
                onVerdict: { option in
                    Task {
                        _ = await model.submitHumanAnswer(
                            .verdict(option), turnID: waiting.turn.turnID
                        )
                    }
                },
                onOpenSheet: openHumanRequestSheet
            )
            .padding(.top, showsCompactPadSessionHeader
                ? CampusSessionLayoutMetrics.compactPadBannerTopInset
                : 0)
            .padding(.horizontal, bannerHorizontalInset(inlineVerdict: inlineVerdict))
            .padding(.bottom, bannerBottomInset(inlineVerdict: inlineVerdict))
        }
    }

    private func bannerHorizontalInset(inlineVerdict: Bool) -> CGFloat {
        if inlineVerdict { return 0 }
        if showsCompactPadSessionHeader {
            return CampusSessionLayoutMetrics.compactPadBannerHorizontalInset
        }
        return 16
    }

    private func bannerBottomInset(inlineVerdict: Bool) -> CGFloat {
        if inlineVerdict { return 0 }
        return showsCompactPadSessionHeader ? 12 : 4
    }

    // MARK: - Artifact routing

    private func routeArtifactPreview(turnID: String, name: String) {
        if let routing = overlayRouting {
            routing.openArtifact(turnID, name)
        } else {
            openArtifactTarget = ArtifactTarget(turnID: turnID, name: name)
        }
    }

    private func routeArtifactsList(turnID: String) {
        if let routing = overlayRouting {
            routing.openArtifacts(turnID)
        } else {
            artifactsTurnID = turnID
        }
    }

    private func routeTurnDetails(turnID: String) {
        if let routing = overlayRouting {
            routing.selectTurn(turnID)
        } else {
            turnDetailsTurnID = turnID
        }
    }

    private var currentTurnID: String? {
        TurnPresentation.selectedTurnID(in: model.state, requested: nil)
    }

    /// The composer, device-selected. The Pad container hosts it in the
    /// central column; the Phone one sits above the keyboard.
    @ViewBuilder
    private var composerArea: some View {
        if UIDevice.current.userInterfaceIdiom == .pad {
            PadComposerView(
                model: composer,
                onOpenTerminal: compactPadSettingsAction == nil ? nil : { showingTerminal = true }
            )
        } else {
            PhoneComposerView(model: composer)
        }
    }

    private var isPad: Bool {
        UIDevice.current.userInterfaceIdiom == .pad
    }

    private var showsCustomSessionHeader: Bool {
        overlayRouting == nil && (!isPad || compactPadSettingsAction != nil)
    }

    private var showsCompactPadSessionHeader: Bool {
        isPad && overlayRouting == nil && compactPadSettingsAction != nil
    }

    @ViewBuilder
    private var sessionPageHeader: some View {
        if showsCompactPadSessionHeader {
            compactPadSessionHeader
        } else {
            phoneSessionHeader
        }
    }

    private var compactPadSessionHeader: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 0) {
                Button {
                    dismiss()
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "chevron.left")
                        Text("Sessions")
                    }
                    .campusTextStyle(.body)
                    .frame(minHeight: CampusControlMetrics.touchTarget)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.textPrimary))

                Spacer(minLength: 8)

                Button {
                    showingFiles = true
                } label: {
                    Image(systemName: "folder")
                        .frame(
                            width: CampusControlMetrics.touchTarget,
                            height: CampusControlMetrics.touchTarget
                        )
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Files changed in this session")

                if let compactPadSettingsAction {
                    Button(action: compactPadSettingsAction) {
                        Image(systemName: "gearshape")
                            .frame(
                                width: CampusControlMetrics.touchTarget,
                                height: CampusControlMetrics.touchTarget
                            )
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open Settings")
                }
            }

            Text(model.title ?? "Session")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.textPrimary))
                .lineLimit(1)
        }
        .padding(.horizontal, CampusSessionLayoutMetrics.compactPadHeaderHorizontalInset)
        .padding(.top, CampusSessionLayoutMetrics.compactPadWindowTopInset)
    }

    private var phoneSessionHeader: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 0) {
                Button {
                    dismiss()
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "chevron.left")
                        Text("Sessions")
                    }
                    .campusTextStyle(.body)
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.textPrimary))

                Spacer(minLength: 8)

                Button {
                    showingFiles = true
                } label: {
                    Image(systemName: "folder")
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Files changed in this session")

                Button {
                    showingTerminal = true
                } label: {
                    Image(systemName: "terminal")
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Open the server terminal")

                if let turnID = currentTurnID {
                    Button {
                        routeTurnDetails(turnID: turnID)
                    } label: {
                        HStack(spacing: 3) {
                            Text("Turn details")
                            Image(systemName: "chevron.right")
                                .font(.system(size: 9, weight: .semibold))
                        }
                        .campusTextStyle(.body)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.color(.activeText))
                    .accessibilityLabel("Open turn details")
                }
            }

            VStack(alignment: .leading, spacing: 4) {
                if let location = sessionLocation {
                    Text(location)
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.textSecondary))
                        .lineLimit(1)
                }
                Text(model.title ?? "Session")
                    .campusTextStyle(.sessionTitle)
                    .foregroundStyle(palette.color(.textPrimary))
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, CampusSessionLayoutMetrics.phoneTimelineInset)
        .padding(.top, 2)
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
        let workdir = tool.turnID.flatMap { model.state.turns[$0]?.turn.workdir } ?? sessionWorkdir ?? ""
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

    private var sessionLocation: String? {
        guard let workdir = sessionWorkdir else { return nil }
        return "\(server.name.lowercased()) / \(FileTargets.basename(workdir))"
    }

    private var connectionBar: some View {
        HStack(spacing: 8) {
            Circle()
                .fill(displayedStatusColor)
                .frame(width: 8, height: 8)
            Text(displayedStatusText)
                .font(.caption)
                .foregroundStyle(displayedStatusColor)
            Spacer()
            if let error = model.actionError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
                    .lineLimit(2)
                    .frame(maxWidth: 280, alignment: .trailing)
            }
        }
        .padding(.horizontal, isPad ? 24 : CampusSessionLayoutMetrics.phoneTimelineInset)
        .padding(.vertical, 6)
    }

    private var displayedStatusText: String {
        if model.phase == .live,
           let turnID = currentTurnID,
           let turn = model.state.turns[turnID]?.turn {
            return TurnPresentation.statusLabel(turn.status)
        }
        return phaseText
    }

    private var displayedStatusColor: Color {
        if model.phase == .live,
           let turnID = currentTurnID,
           let turn = model.state.turns[turnID]?.turn {
            switch turn.status {
            case "completed", "success": return palette.color(.success)
            case "failed", "error", "incomplete": return palette.color(.failure)
            case "waiting_human": return palette.color(.waiting)
            case "running", "pending": return palette.color(.activeText)
            default: return palette.color(.textSecondary)
            }
        }
        return phaseColor
    }

    private var phaseColor: Color {
        switch model.phase {
        case .live: return palette.color(.ok)
        case .connecting, .loading: return palette.color(.warn)
        case .offline: return palette.color(.err)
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
                .foregroundStyle(palette.color(.err))
            Button("Retry") {
                model.retryLoad()
            }
            .buttonStyle(.bordered)
        }
        .padding(10)
        .background(palette.color(.errSoft), in: RoundedRectangle(cornerRadius: 10))
    }
}
