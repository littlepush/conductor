import SwiftUI

enum PadInspectorTab: String, CaseIterable {
    case turns
    case files
}

struct PadInspectorSelection: Equatable {
    var tab: PadInspectorTab = .turns
    /// Nil follows the current turn. A value records an explicit timeline
    /// selection until that turn is no longer present.
    var selectedTurnID: String?
}

/// The right iPad column. TURN follows the active turn and shows the same
/// facts as the iPhone details page; selecting another turn in the timeline
/// moves it here. FILES remains the session file-change summary.
struct PadInspectorPanel: View {
    let state: TimelineState
    let turnCount: Int
    let fileCount: Int
    let artifactsByTurn: [String: [ArtifactItem]]
    let artifactsLoadKey: (TurnEntry) -> String
    let onLoadArtifacts: (String, String) async -> Void
    let onOpenArtifact: (String, String) -> Void
    let onOpenAbsolutePath: (String) -> Void
    @Binding var selection: PadInspectorSelection

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            tabRow
            Divider()
            switch selection.tab {
            case .turns: turnList
            case .files: fileList
            }
        }
    }

    private var tabRow: some View {
        HStack(spacing: 0) {
            ForEach(PadInspectorTab.allCases, id: \.self) { candidate in
                Button {
                    selection.tab = candidate
                } label: {
                    Text(candidate == .turns ? "Turn" : "Files")
                        .campusTextStyle(.caption)
                        .frame(maxWidth: .infinity)
                        .frame(height: 28)
                        .background(selection.tab == candidate
                            ? palette.color(.selectedBackground)
                            : Color.clear)
                }
                .buttonStyle(.plain)
                .foregroundStyle(selection.tab == candidate
                    ? palette.color(.textPrimary)
                    : palette.color(.textSecondary))
            }
        }
        .padding(3)
        .background(palette.color(.controlBackground), in: RoundedRectangle(cornerRadius: 8))
        .padding(.horizontal, 16)
        .frame(minHeight: PadShellMetrics.columnHeaderHeight)
    }

    // MARK: - TURN

    private var turnList: some View {
        Group {
            if let turnID = TurnPresentation.selectedTurnID(
                in: state,
                requested: selection.selectedTurnID
            ), let entry = state.turns[turnID] {
                TurnDetailsView(
                    entry: entry,
                    turnNumber: TurnPresentation.number(for: turnID, in: state),
                    artifacts: artifactsByTurn[turnID] ?? [],
                    showsExecution: true,
                    showsNavigationHeader: false,
                    onOpenArtifact: { name in onOpenArtifact(turnID, name) }
                )
                .task(id: "inspector-artifacts-\(turnID)-\(artifactsLoadKey(entry))") {
                    await onLoadArtifacts(turnID, artifactsLoadKey(entry))
                }
            } else {
                Text("Select a turn to see its details.")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                    .padding(16)
            }
        }
    }

    // MARK: - FILES

    private var fileList: some View {
        let rows = FileSummary.sessionRows(from: state)
        return List {
            if rows.isEmpty {
                Text("No file changes yet. Files the agent writes, edits or moves show up here.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(rows) { row in
                    Button {
                        onOpenAbsolutePath(row.path)
                    } label: {
                        HStack(spacing: 8) {
                            Image(systemName: FSImages.isImageFile(row.path) ? "photo" : "doc.text")
                                .foregroundStyle(.secondary)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(FileTargets.basename(row.display))
                                    .font(.subheadline)
                                    .lineLimit(1)
                                Text(row.outsideRoot ? row.path : row.display)
                                    .font(.caption2.monospaced())
                                    .foregroundStyle(row.outsideRoot ? .orange : .secondary)
                                    .lineLimit(1)
                                    .truncationMode(.head)
                            }
                            Spacer()
                            countsLabel(row)
                        }
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .listStyle(.plain)
    }

    @ViewBuilder
    private func countsLabel(_ row: FileSummary.Row) -> some View {
        switch (row.added, row.removed) {
        case (.some(let added), .some(let removed)):
            Text("+\(added) −\(removed)")
                .font(.caption2.monospaced())
                .foregroundStyle(.secondary)
        case (.some(let added), nil):
            Text("+\(added)")
                .font(.caption2.monospaced())
                .foregroundStyle(.secondary)
        case (nil, .some(let removed)):
            Text("−\(removed)")
                .font(.caption2.monospaced())
                .foregroundStyle(.secondary)
        case (nil, nil):
            EmptyView()
        }
    }
}
