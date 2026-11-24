import SwiftUI

enum PadInspectorTab: String, CaseIterable {
    case turns
    case files
}

struct PadInspectorSelection: Equatable {
    var tab: PadInspectorTab = .turns
    var expandedTurnIDs: Set<String> = []
}

/// The right column (web S2 inspector): TURN and FILES tabs. TURN is the
/// turn accordion, newest first, each turn expandable into its step jobs;
/// FILES is the session's file-change summary. Rows that name a file open
/// the shell's file drawer. Collapsed, the column becomes a 48 pt rail with
/// the expand button and the two counts (web: icon + count groups).
struct PadInspectorPanel: View {
    let state: TimelineState
    let turnCount: Int
    let fileCount: Int
    let onOpenAbsolutePath: (String) -> Void
    @Binding var selection: PadInspectorSelection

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
        HStack(spacing: 4) {
            ForEach(PadInspectorTab.allCases, id: \.self) { candidate in
                Button {
                    selection.tab = candidate
                } label: {
                    Text(candidate == .turns ? "TURN" : "FILES")
                        .font(.caption.weight(selection.tab == candidate ? .bold : .regular))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(
                            selection.tab == candidate
                                ? Color.accentColor.opacity(0.15)
                                : Color.clear,
                            in: RoundedRectangle(cornerRadius: 6)
                        )
                }
                .buttonStyle(.plain)
                .foregroundStyle(selection.tab == candidate ? Color.accentColor : Color.secondary)
            }
            Spacer()
        }
        .frame(minHeight: PadShellMetrics.columnHeaderHeight)
        .padding(.horizontal, 10)
    }

    // MARK: - TURN

    private var turnList: some View {
        List {
            if state.order.isEmpty {
                Text("No turns yet.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            // Newest first (web parity); `order` is oldest first.
            ForEach(state.order.reversed(), id: \.self) { turnID in
                if let entry = state.turns[turnID] {
                    turnRow(entry)
                }
            }
        }
        .listStyle(.plain)
    }

    @ViewBuilder
    private func turnRow(_ entry: TurnEntry) -> some View {
        let expanded = selection.expandedTurnIDs.contains(entry.turn.turnID)
        VStack(alignment: .leading, spacing: 6) {
            Button {
                if expanded {
                    selection.expandedTurnIDs.remove(entry.turn.turnID)
                } else {
                    selection.expandedTurnIDs.insert(entry.turn.turnID)
                }
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: expanded ? "chevron.down" : "chevron.right")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .frame(width: 14)
                    Circle()
                        .fill(statusColor(entry.turn.status))
                        .frame(width: 8, height: 8)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(turnTitle(entry))
                            .font(.subheadline)
                            .lineLimit(1)
                        Text(turnSubtitle(entry))
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                    Spacer()
                    if entry.turn.waitingRequest != nil || entry.turn.waitKind != nil {
                        Image(systemName: "person.badge.clock")
                            .font(.caption)
                            .foregroundStyle(.orange)
                    }
                }
            }
            .buttonStyle(.plain)
            if expanded {
                // Step jobs in run order, each with its status.
                ForEach(entry.jobs) { job in
                    HStack(spacing: 8) {
                        Circle()
                            .fill(statusColor(job.status))
                            .frame(width: 7, height: 7)
                        Text(jobTitle(job, entry: entry))
                            .font(.caption)
                            .lineLimit(1)
                        Spacer()
                        Text(job.status)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    .padding(.leading, 22)
                }
                if entry.jobs.isEmpty {
                    Text("No step jobs recorded.")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .padding(.leading, 22)
                }
            }
        }
        .padding(.vertical, 2)
    }

    private func turnTitle(_ entry: TurnEntry) -> String {
        if let template = entry.turn.templateName {
            return template
        }
        if let provider = entry.turn.provider {
            return provider
        }
        return "Turn"
    }

    private func turnSubtitle(_ entry: TurnEntry) -> String {
        var parts: [String] = []
        if let stepTotal = entry.turn.stepsTotal, stepTotal > 0 {
            parts.append("\(entry.jobs.count)/\(stepTotal) steps")
        } else if !entry.jobs.isEmpty {
            parts.append("\(entry.jobs.count) step\(entry.jobs.count == 1 ? "" : "s")")
        }
        if let agent = entry.turn.agent {
            parts.append(agent)
        }
        parts.append(String(entry.turn.createdAt.prefix(16).replacingOccurrences(of: "T", with: " ")))
        return parts.joined(separator: " · ")
    }

    private func jobTitle(_ job: Job, entry: TurnEntry) -> String {
        if let stepID = job.stepID {
            return stepID
        }
        return job.kind
    }

    private func statusColor(_ status: String) -> Color {
        switch status {
        case "completed": return .green
        case "running", "pending": return .blue
        case "waiting_human": return .orange
        case "failed", "error": return .red
        case "cancelled", "incomplete", "terminated": return .secondary
        default: return .secondary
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
