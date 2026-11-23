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

    var body: some View {
        List {
            if artifacts.isEmpty {
                Text("This turn has no artifacts yet. Template steps publish their named results here.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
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
        .navigationTitle("Artifacts")
        .navigationBarTitleDisplayModeOnPhone(.inline)
    }

    private func row(_ artifact: ArtifactItem) -> some View {
        HStack(spacing: 12) {
            Image(systemName: "cylinder")
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 2) {
                Text(artifact.name)
                    .font(.subheadline.weight(.semibold))
                HStack(spacing: 6) {
                    Text(artifact.jobID)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    if jobStatus(artifact.jobID) == "running" || artifact.previewText == nil {
                        Text("Pending")
                            .font(.caption)
                            .foregroundStyle(.orange)
                    }
                }
            }
            Spacer()
            NavigationLink {
                ArtifactPreviewPage(
                    server: server,
                    credential: credential,
                    sessionID: sessionID,
                    turnID: turnID,
                    name: artifact.name
                )
            } label: {
                Image(systemName: "eye")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            .accessibilityLabel("Preview \(artifact.name)")
        }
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

    @State private var phase: LoadPhase = .loading
    @State private var artifact: ArtifactItem?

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
        name: String
    ) {
        self.server = server
        self.credential = credential
        self.sessionID = sessionID
        self.turnID = turnID
        self.name = name
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        client = PodiumClient(baseURL: base, auth: credential, timeout: 30)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Label("Artifact", systemImage: "cylinder")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.orange)
                Text(name)
                    .font(.title2.monospaced().weight(.semibold))
                    .textSelection(.enabled)
                content
            }
            .padding(.horizontal)
            .padding(.top, 8)
            .padding(.bottom, 24)
        }
        .navigationTitle("Artifact preview")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .task { await load() }
    }

    @ViewBuilder
    private var content: some View {
        switch phase {
        case .loading:
            HStack(spacing: 8) {
                ProgressView()
                Text("Loading the artifact")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            .padding(.top, 40)
            .frame(maxWidth: .infinity)
        case .pending:
            VStack(alignment: .leading, spacing: 10) {
                Label("Pending", systemImage: "cylinder")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.orange)
                Text("The step has not written a value yet.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 12))
        case .failed(let message):
            VStack(alignment: .leading, spacing: 10) {
                Label(message, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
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
                            MarkdownTextBlock(text: text)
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
                        .foregroundStyle(.secondary)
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
                    .foregroundStyle(.secondary)
                Text(artifact.updateMode)
                    .font(.caption.monospaced().weight(.semibold))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            VStack(alignment: .leading, spacing: 4) {
                Text("Consume")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                Text(artifact.consume)
                    .font(.caption.monospaced().weight(.semibold))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(12)
        .background(Color.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 12))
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
            if case .api(let code, _) = error, code == "not_found" {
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

/// Markdown rendered inline inside the preview page (no nested scroll
/// container — the page owns the one scroll).
struct MarkdownTextBlock: View {
    let text: String

    var body: some View {
        Group {
            if let rendered = try? AttributedString(
                markdown: text,
                options: AttributedString.MarkdownParsingOptions(
                    interpretedSyntax: .inlineOnlyPreservingWhitespace
                )
            ) {
                Text(rendered)
            } else {
                Text(text)
            }
        }
        .textSelection(.enabled)
    }
}
