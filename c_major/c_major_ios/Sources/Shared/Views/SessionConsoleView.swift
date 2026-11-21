import SwiftUI

/// The message console (design §3.2 "消息执行台"): session header, timeline,
/// human-request banner, queue rows and the input area. Both devices use
/// this screen; only the composer view differs (Phone above the keyboard,
/// Pad in the central column once Phase 4 builds the three-column layout).
struct SessionConsoleView: View {
    let server: ServerConnection
    let sessionID: String

    @Environment(\.dismiss) private var dismiss
    @StateObject private var model: SessionConsoleModel
    @StateObject private var composer: ComposerModel
    @State private var showingHumanSheet = false

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        sessionID: String,
        draftStore: DraftStore,
        uploader: AttachmentUploader
    ) {
        self.server = server
        self.sessionID = sessionID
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
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let error = model.loadError {
                        loadErrorView(error)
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
                    }
                    MessageTimelineView(
                        state: model.state,
                        collapsedGroups: model.collapsedGroups,
                        onToggleGroup: { key in
                            if model.collapsedGroups.contains(key) {
                                model.collapsedGroups.remove(key)
                            } else {
                                model.collapsedGroups.insert(key)
                            }
                        }
                    )
                }
                .padding(.horizontal)
                .padding(.bottom, 8)
            }
            composerArea
        }
        .navigationTitle(model.title ?? "Session")
        .navigationBarTitleDisplayModeOnPhone(.inline)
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
                    busy: model.busyActions.contains(.answering),
                    onSubmit: { body in
                        Task {
                            _ = await model.submitHumanAnswer(body, turnID: waiting.turn.turnID)
                        }
                    },
                    onDecline: {
                        Task {
                            _ = await model.submitHumanAnswer(.decline, turnID: waiting.turn.turnID)
                        }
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
