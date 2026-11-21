import SwiftUI

/// The message timeline shared by both devices: turns in order, each with
/// its sub-agent groups, tool rows, human request records and the streaming
/// bubbles. Follows the reading-position rules from the design: while the
/// user is at the bottom, new content keeps the view pinned there; once the
/// user scrolls up, content stops moving and a "new messages" pill appears.
struct MessageTimelineView: View {
    let state: TimelineState
    let collapsedGroups: Set<String>
    let onToggleGroup: (String) -> Void

    /// Fires when new content arrives while the user is reading above the
    /// bottom; the view shows the pill and stops following.
    @State private var isNearBottom = true
    @State private var unreadTail = false
    @State private var lastRowCount = 0

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 16) {
                    if state.order.isEmpty {
                        Text("No messages yet. Send the first input below.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, alignment: .center)
                            .padding(.top, 40)
                    }
                    ForEach(state.order, id: \.self) { turnID in
                        if let entry = state.turns[turnID] {
                            turnSection(entry)
                        }
                    }
                    Color.clear.frame(height: 1).id("timeline-bottom")
                }
                .padding(.horizontal)
                .padding(.vertical, 8)
            }
            .coordinateSpace(name: "timeline")
            .overlay(alignment: .bottom) {
                if unreadTail {
                    Button {
                        unreadTail = false
                        isNearBottom = true
                        withAnimation {
                            proxy.scrollTo("timeline-bottom", anchor: .bottom)
                        }
                    } label: {
                        Label("New messages", systemImage: "arrow.down")
                            .font(.footnote.weight(.medium))
                            .padding(.horizontal, 12)
                            .padding(.vertical, 8)
                            .background(.thinMaterial, in: Capsule())
                    }
                    .padding(.bottom, 12)
                }
            }
            .onDisappear { unreadTail = false }
            .background(
                GeometryReader { geometry in
                    Color.clear.preference(
                        key: TimelineBottomKey.self,
                        value: geometry.frame(in: .named("timeline")).maxY
                    )
                }
            )
            .onPreferenceChange(TimelineBottomKey.self) { bottomY in
                // Distance from the viewport bottom: a small value means the
                // reader is at the tail. Above it, stop following.
                isNearBottom = bottomY < UIScreen.main.bounds.height * 1.2
                if isNearBottom {
                    unreadTail = false
                }
            }
            .onChange(of: totalRowCount) {
                if !isNearBottom {
                    unreadTail = true
                }
            }
        }
    }

    private var totalRowCount: Int {
        state.turns.values.reduce(0) { $0 + $1.messages.count + $1.liveMessages.count + $1.toolCalls.count + $1.humanRequests.count }
    }

    // MARK: - Turn section

    @ViewBuilder
    private func turnSection(_ entry: TurnEntry) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            TurnHeaderView(entry: entry)
            let groups = ConsoleRowBuilder.groups(for: entry)
            ForEach(groups) { group in
                if group.isMain {
                    ForEach(group.rows) { row in
                        rowView(row)
                    }
                } else {
                    let key = ConsoleRowBuilder.collapseKey(turnID: entry.turn.turnID, group: group)
                    VStack(alignment: .leading, spacing: 8) {
                        Button {
                            onToggleGroup(key)
                        } label: {
                            HStack(spacing: 6) {
                                Image(systemName: collapsedGroups.contains(key) ? "chevron.right" : "chevron.down")
                                    .font(.caption.weight(.semibold))
                                Text(group.subagent ?? "Sub-agent")
                                    .font(.subheadline.weight(.semibold))
                                Text("\(group.rows.count) items")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                Spacer()
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.primary)
                        if !collapsedGroups.contains(key) {
                            VStack(alignment: .leading, spacing: 8) {
                                ForEach(group.rows) { row in
                                    rowView(row)
                                }
                            }
                            .padding(.leading, 14)
                        }
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel("Sub-agent \(group.subagent ?? "")")
                }
            }
        }
        .padding(.vertical, 4)
    }

    // MARK: - Rows

    @ViewBuilder
    private func rowView(_ row: ConsoleRow) -> some View {
        switch row {
        case .message(let message):
            MessageRowView(message: message)
        case .live(let live):
            LiveMessageRowView(live: live)
        case .tool(let tool):
            ToolCallRowView(tool: tool)
        case .humanRequest(let request, let answer):
            HumanRequestRecordRowView(request: request, answer: answer)
        case .finalResponse(let turn):
            FinalResponseRowView(turn: turn)
        }
    }
}

/// Reports the y position of the timeline tail for the follow behavior.
private struct TimelineBottomKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
    }
}

/// Turn header: STEP n/m for orchestrated turns, provider or template,
/// status, and the stop/error line for failures.
struct TurnHeaderView: View {
    let entry: TurnEntry

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Circle()
                    .fill(statusColor)
                    .frame(width: 8, height: 8)
                if let template = entry.turn.templateName, entry.turn.stepsTotal ?? 1 > 1 {
                    Text(template)
                        .font(.subheadline.weight(.semibold))
                } else if let provider = entry.turn.provider {
                    Text(provider)
                        .font(.subheadline.weight(.semibold))
                }
                if let steps = entry.turn.stepsTotal, steps > 1 {
                    Text("Steps \(executedSteps)/\(steps)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Text(entry.turn.createdAt)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if entry.turn.status == "failed" || entry.turn.status == "incomplete" {
                Label {
                    Text(entry.turn.errorMessage ?? entry.turn.errorCode ?? "The turn ended with an error.")
                        .font(.footnote)
                } icon: {
                    Image(systemName: "exclamationmark.triangle.fill")
                }
                .foregroundStyle(.red)
            }
        }
    }

    /// Distinct executed step count: deduplicated `step_id` over top-level
    /// step jobs (api.md §4.2b numerator rule).
    private var executedSteps: Int {
        Set(entry.jobs.filter { $0.kind == "step" }.compactMap { $0.stepID }).count
    }

    private var statusColor: Color {
        switch entry.turn.status {
        case "completed": return .green
        case "failed", "incomplete": return .red
        case "cancelled", "terminated": return .orange
        case "pending", "running": return entry.turn.waitKind != nil ? .orange : .blue
        default: return .secondary
        }
    }
}

/// One closed message. User input reads as a highlighted card; assistant
/// text as plain text; reasoning as secondary text.
struct MessageRowView: View {
    let message: MessageItem

    var body: some View {
        switch message.role {
        case "user":
            VStack(alignment: .leading, spacing: 4) {
                if message.origin == "human" {
                    Label("Your answer", systemImage: "person.crop.circle")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Text(message.text)
                    .textSelection(.enabled)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .background(Color.accentColor.opacity(0.10), in: RoundedRectangle(cornerRadius: 10))
        case "reasoning":
            VStack(alignment: .leading, spacing: 2) {
                Label("Thinking", systemImage: "brain")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Text(message.text)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }
        default:
            VStack(alignment: .leading, spacing: 2) {
                Text(message.text)
                    .textSelection(.enabled)
            }
        }
    }
}

/// Streaming bubble: the readable text so far plus an activity marker.
struct LiveMessageRowView: View {
    let live: LiveMessage

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            if live.role == "reasoning" {
                Text(live.text)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                Text(live.text.isEmpty ? " " : live.text)
                    .textSelection(.enabled)
            }
            HStack(spacing: 4) {
                ProgressView()
                    .controlSize(.small)
                Text("Writing")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Compact tool call row: icon, name, status chip. Phase 3 adds the file
/// targets and the expanded detail.
struct ToolCallRowView: View {
    let tool: ToolCallRecord

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "wrench.and.screwdriver")
                .font(.footnote)
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 1) {
                Text(tool.title ?? tool.name ?? tool.kind ?? "Tool call")
                    .font(.subheadline)
                    .lineLimit(1)
            }
            Spacer()
            Text(tool.status)
                .font(.caption2.weight(.medium))
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(statusColor.opacity(0.15), in: Capsule())
                .foregroundStyle(statusColor)
        }
        .padding(.vertical, 6)
        .padding(.horizontal, 10)
        .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
        .accessibilityLabel("Tool \(tool.title ?? tool.name ?? "") \(tool.status)")
    }

    private var statusColor: Color {
        switch tool.status {
        case "success": return .green
        case "error", "timeout": return .red
        case "cancelled", "aborted": return .orange
        default: return .blue
        }
    }
}

/// A human request record: question + the answer that resolved it, or a
/// waiting marker when the live banner is not showing it.
struct HumanRequestRecordRowView: View {
    let request: HumanRequestRecord
    let answer: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Image(systemName: "questionmark.bubble")
                    .foregroundStyle(.orange)
                Text(request.title.isEmpty ? "Human request" : request.title)
                    .font(.subheadline.weight(.semibold))
            }
            if !request.description.isEmpty {
                Text(request.description)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            if let answer, !answer.isEmpty {
                Label(answer, systemImage: "checkmark.circle")
                    .font(.footnote)
                    .textSelection(.enabled)
            } else if request.closedAt != nil {
                Label("The agent continued on its own", systemImage: "clock.arrow.circlepath")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(10)
        .background(Color.orange.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }
}

/// The turn's final response for completed turns.
struct FinalResponseRowView: View {
    let turn: Turn

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Result", systemImage: "checkmark.seal")
                .font(.caption)
                .foregroundStyle(.green)
            Text(turn.response ?? "")
                .textSelection(.enabled)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.green.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
    }
}
