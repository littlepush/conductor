import SwiftUI

/// The turn's artifact list page (design plate 59): one row per artifact —
/// name, producing job, and the preview button. Artifacts are preview-only:
/// the page has no download or share action by design.
struct ArtifactsPage: View {
    let server: ServerConnection
    let credential: PodiumCredential
    let sessionID: String
    let turnID: String
    /// The loaded rows and the producing jobs' statuses (from the console
    /// model), so running jobs mark their artifacts "Pending".
    let artifacts: [ArtifactItem]
    let jobStatus: (String) -> String?
    var showsCloseButton = false
    var onOpenArtifact: ((String) -> Void)? = nil
    var onReturnToTurn: (() -> Void)? = nil

    @Environment(\.skinPalette) private var palette
    @Environment(\.dismiss) private var dismiss
    @State private var selectedArtifactName: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                if isPad {
                    if let onReturnToTurn {
                        Button(action: onReturnToTurn) {
                            Label(
                                "\(server.displayName)  /  Turn \(displayTurnNumber)",
                                systemImage: "chevron.backward"
                            )
                            .font(.caption2.monospaced())
                            .foregroundStyle(palette.color(.textSecondary))
                            .frame(minHeight: 44, alignment: .leading)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Return to turn \(displayTurnNumber)")
                    } else {
                        Text("\(server.displayName)  /  Turn \(displayTurnNumber)")
                            .font(.caption2.monospaced())
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
                Text("Artifacts")
                    .font(.title3.weight(.semibold))
            }
            .padding(.horizontal, isPad ? 26 : 16)
            .padding(.top, isPad ? 12 : 0)
            .padding(.bottom, 24)

            List {
                if artifacts.isEmpty {
                    Text("This turn has no artifacts yet. Template steps publish their named results here.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                } else {
                    Section {
                        ForEach(artifacts) { artifact in
                            row(artifact)
                        }
                    } header: {
                        Text("Turn \(displayTurnNumber)")
                            .font(.caption)
                    }
                }
            }
            .listStyle(.plain)
        }
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbar(isPad ? .hidden : .visible, for: .navigationBar)
        .toolbar {
            if showsCloseButton {
                ToolbarItem(placement: .cancellationAction) {
                    Button(action: dismiss.callAsFunction) {
                        Image(systemName: "xmark")
                    }
                    .accessibilityLabel("Close artifact list")
                }
            }
        }
        .navigationDestination(isPresented: Binding(
            get: { onOpenArtifact == nil && selectedArtifactName != nil },
            set: { if !$0 { selectedArtifactName = nil } }
        )) {
            if let name = selectedArtifactName {
                ArtifactPreviewPage(
                    server: server,
                    credential: credential,
                    sessionID: sessionID,
                    turnID: turnID,
                    name: name
                )
            }
        }
    }

    private func row(_ artifact: ArtifactItem) -> some View {
        Button {
            if let onOpenArtifact {
                onOpenArtifact(artifact.name)
            } else {
                selectedArtifactName = artifact.name
            }
        } label: {
            HStack(spacing: 12) {
                Image(systemName: "cylinder")
                    .foregroundStyle(palette.color(.textSecondary))
                VStack(alignment: .leading, spacing: 2) {
                    Text(artifact.name)
                        .font(.subheadline.monospaced().weight(.semibold))
                    HStack(spacing: 6) {
                        Text(artifact.jobID)
                            .font(.caption.monospaced())
                            .foregroundStyle(palette.color(.textSecondary))
                            .lineLimit(1)
                            .truncationMode(.middle)
                        if jobStatus(artifact.jobID) == "running" || artifact.previewText == nil {
                            Text("Pending")
                                .font(.caption)
                                .foregroundStyle(palette.color(.warn))
                        }
                    }
                }
                Spacer()
                Image(systemName: "eye")
                    .font(.subheadline)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Preview \(artifact.name)")
    }

    private var isPad: Bool {
        UIDevice.current.userInterfaceIdiom == .pad
    }

    /// The turn's position label ("Turn 02") when the id ends in a number;
    /// the raw id otherwise.
    private var displayTurnNumber: String {
        let digits = turnID.suffix(2)
        return digits.allSatisfy(\.isNumber) ? String(digits) : turnID
    }
}
/// One artifact's preview (design plates 57/58): the name header with the
/// turn/job line, the content (markdown rendered, otherwise verbatim), and
/// the update-mode / consume facts. No download, no share, no diff — the
/// preview is the only action. A step that has not written its value yet
/// shows the pending card.
struct ArtifactPreviewPage: View {
    let server: ServerConnection
    let credential: PodiumCredential
    let sessionID: String
    let turnID: String
    let name: String
    let showsCloseButton: Bool

    @State private var phase: LoadPhase = .loading
    @State private var artifact: ArtifactItem?

    @Environment(\.skinPalette) private var palette
    @Environment(\.dismiss) private var dismiss

    private enum LoadPhase: Equatable {
        case loading
        case loaded
        /// The artifact row does not exist (yet) — the producing step has
        /// not written a value (plate 58).
        case pending
        case failed(String)
    }

    private let client: PodiumClient

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        sessionID: String,
        turnID: String,
        name: String,
        showsCloseButton: Bool = false
    ) {
        self.server = server
        self.credential = credential
        self.sessionID = sessionID
        self.turnID = turnID
        self.name = name
        self.showsCloseButton = showsCloseButton
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        client = PodiumClient(baseURL: base, auth: credential, timeout: 30)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if !isPad {
                    Text("Artifact preview")
                        .font(.title3.weight(.semibold))
                        .padding(.bottom, 12)
                }
                HStack {
                    Label("Artifact", systemImage: "cylinder")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.color(.accent))
                    Spacer()
                    if isPad, showsCloseButton {
                        Button(action: dismiss.callAsFunction) {
                            Image(systemName: "xmark")
                        }
                        .accessibilityLabel("Close artifact preview")
                    }
                }
                Text(name)
                    .font(.title2.monospaced().weight(.semibold))
                    .textSelection(.enabled)
                if let artifact {
                    HStack(spacing: 12) {
                        Text("Turn \(displayTurnNumber)")
                        Text("/")
                        Text(artifact.jobID)
                    }
                    .font(.caption.monospaced())
                    .foregroundStyle(palette.color(.textSecondary))
                }
                content
            }
            .padding(.horizontal)
            .padding(.top, 8)
            .padding(.bottom, 24)
        }
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbar(isPad ? .hidden : .visible, for: .navigationBar)
        .toolbar {
            if showsCloseButton, !isPad {
                ToolbarItem(placement: .cancellationAction) {
                    Button(action: dismiss.callAsFunction) {
                        Image(systemName: "xmark")
                    }
                    .accessibilityLabel("Close artifact preview")
                }
            }
        }
        .task { await load() }
    }

    private var isPad: Bool {
        UIDevice.current.userInterfaceIdiom == .pad
    }

    @ViewBuilder
    private var content: some View {
        switch phase {
        case .loading:
            HStack(spacing: 8) {
                ProgressView()
                Text("Loading the artifact")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            .padding(.top, 40)
            .frame(maxWidth: .infinity)
        case .pending:
            VStack(alignment: .leading, spacing: 10) {
                Label("Pending", systemImage: "cylinder")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(palette.color(.warn))
                Text("The step has not written a value yet.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 12))
        case .failed(let message):
            VStack(alignment: .leading, spacing: 10) {
                Label(message, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.err))
                Button("Retry") {
                    Task { await load() }
                }
                .buttonStyle(.bordered)
            }
            .padding(.top, 40)
        case .loaded:
            if let artifact {
                if let text = artifact.previewText {
                    Group {
                        if artifact.rendersAsMarkdown {
                            CampusMarkdownView(text: text)
                        } else {
                            Text(text)
                                .font(.system(.footnote, design: .monospaced))
                                .textSelection(.enabled)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    factsCard(artifact)
                } else {
                    Text("This artifact has no readable value.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
        }
    }

    /// The write-behavior facts from the plates' bottom card: update mode
    /// and consume behavior.
    private func factsCard(_ artifact: ArtifactItem) -> some View {
        HStack(alignment: .top, spacing: 0) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Update mode")
                    .font(.caption2)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(artifact.updateMode)
                    .font(.caption.monospaced().weight(.semibold))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            VStack(alignment: .leading, spacing: 4) {
                Text("Consume")
                    .font(.caption2)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(artifact.consume)
                    .font(.caption.monospaced().weight(.semibold))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(12)
        .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 12))
    }

    private var displayTurnNumber: String {
        let digits = turnID.suffix(2)
        return digits.allSatisfy(\.isNumber) ? String(digits) : turnID
    }

    private func load() async {
        phase = .loading
        do {
            let loaded = try await SessionRepository(client: client).artifact(
                sessionID: sessionID, turnID: turnID, name: name
            )
            artifact = loaded
            phase = loaded.previewText == nil ? .pending : .loaded
        } catch let error as PodiumAPIError {
            if case .api(let code, _, _) = error, code == "not_found" {
                // The step has not written the artifact (yet) — the pending
                // card, not a failure (design plate 58).
                phase = .pending
            } else {
                phase = .failed(error.errorDescription ?? "Reading the artifact failed.")
            }
        } catch {
            phase = .failed((error as? LocalizedError)?.errorDescription ?? "Reading the artifact failed.")
        }
    }
}
