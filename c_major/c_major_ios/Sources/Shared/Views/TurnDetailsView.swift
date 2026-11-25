import Foundation
import SwiftUI

/// Shared formatting for the session timeline, the iPhone turn details
/// page, and the iPad inspector. Keeping these rules together ensures both
/// devices show the same duration, usage, and status for one turn.
enum TurnPresentation {
    static func selectedTurnID(in state: TimelineState, requested: String?) -> String? {
        if let requested, state.turns[requested] != nil {
            return requested
        }
        return state.activeTurnEntry?.turn.turnID ?? state.order.last
    }

    static func number(for turnID: String, in state: TimelineState) -> Int {
        (state.order.firstIndex(of: turnID) ?? 0) + 1
    }

    static func turnLabel(for turnID: String, in state: TimelineState) -> String {
        String(format: "Turn %02d", number(for: turnID, in: state))
    }

    static func elapsedSeconds(
        startedAt: String?, createdAt: String, finishedAt: String?, now: Date
    ) -> TimeInterval? {
        guard let start = PodiumTimestamp.parse(startedAt ?? createdAt) else { return nil }
        let end = finishedAt.flatMap(PodiumTimestamp.parse) ?? now
        return max(0, end.timeIntervalSince(start))
    }

    static func clockDuration(_ seconds: TimeInterval?) -> String {
        guard let seconds else { return "—" }
        let whole = Int(seconds.rounded(.down))
        return String(format: "%02d:%02d", whole / 60, whole % 60)
    }

    static func shortDuration(_ seconds: TimeInterval?) -> String {
        guard let seconds else { return "—" }
        if seconds < 10, seconds.rounded() != seconds {
            return String(format: "%.1fs", seconds)
        }
        let whole = Int(seconds.rounded(.down))
        if whole < 60 { return "\(whole)s" }
        return "\(whole / 60)m \(whole % 60)s"
    }

    static func duration(
        startedAt: String?, createdAt: String, finishedAt: String?, now: Date
    ) -> String {
        shortDuration(elapsedSeconds(
            startedAt: startedAt,
            createdAt: createdAt,
            finishedAt: finishedAt,
            now: now
        ))
    }

    static func inputUsage(_ usage: TurnUsage?) -> String {
        usageValue(usage, keys: ["input", "input_tokens", "prompt_tokens"])
    }

    static func outputUsage(_ usage: TurnUsage?) -> String {
        usageValue(usage, keys: ["output", "output_tokens", "completion_tokens"])
    }

    static func statusLabel(_ status: String) -> String {
        switch status {
        case "pending": return "Pending"
        case "running": return "Running"
        case "completed": return "Completed"
        case "failed", "error": return "Failed"
        case "cancelled": return "Cancelled"
        case "incomplete": return "Incomplete"
        case "terminated": return "Terminated"
        case "waiting_human": return "Waiting"
        default: return status.capitalized
        }
    }

    static func statusSymbol(_ status: String) -> String {
        switch status {
        case "completed", "success": return "checkmark"
        case "failed", "error", "timeout": return "xmark"
        case "cancelled", "aborted", "incomplete", "terminated": return "minus"
        case "running", "pending": return "circle.fill"
        case "waiting_human": return "person.badge.clock"
        default: return "circle"
        }
    }

    /// Jobs use the stored step path as their identity. The list number and
    /// iteration are separate values and must not be inferred from that path.
    static func jobTitle(_ job: Job, number: Int) -> String {
        let path = job.stepID.flatMap { $0.isEmpty ? nil : $0 } ?? job.jobID
        let iteration = job.iteration.flatMap { $0 > 1 ? " · i\($0)" : nil } ?? ""
        return "#\(number) \(path)\(iteration)"
    }

    private static func usageValue(_ usage: TurnUsage?, keys: [String]) -> String {
        guard let values = usage?.values else { return "—" }
        guard let value = keys.compactMap({ values[$0] }).first else { return "—" }
        if value >= 1_000_000 {
            return compactNumber(value / 1_000_000, suffix: "m")
        }
        if value >= 10_000 {
            return compactNumber(value / 1_000, suffix: "k")
        }
        return String(Int(value.rounded()))
    }

    private static func compactNumber(_ value: Double, suffix: String) -> String {
        let rounded = value.rounded()
        if abs(value - rounded) < 0.05 {
            return "\(Int(rounded))\(suffix)"
        }
        return String(format: "%.1f%@", value, suffix)
    }
}

/// The turn facts shown as a pushed iPhone page and inside the iPad
/// inspector. The containing device decides whether execution options are
/// included; jobs, artifacts, and usage always use the same rows.
struct TurnDetailsView: View {
    let entry: TurnEntry
    let turnNumber: Int
    let artifacts: [ArtifactItem]
    var showsExecution = false
    var showsNavigationHeader = true
    var onOpenArtifact: ((String) -> Void)?

    @Environment(\.skinPalette) private var palette
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 0) {
            if showsNavigationHeader {
                navigationHeader
            }
            TimelineView(.periodic(from: .now, by: 1)) { context in
                ScrollView {
                    VStack(alignment: .leading, spacing: 28) {
                        summary(now: context.date)
                        jobs(now: context.date)
                        artifactsSection
                        usageSection
                        if showsExecution {
                            executionSection
                        }
                    }
                    .padding(.horizontal, detailsInset)
                    .padding(.top, showsNavigationHeader ? 14 : 22)
                    .padding(.bottom, 22)
                }
                .scrollIndicators(.hidden)
                .background(palette.color(.inspectorBackground))
            }
        }
        .background(palette.color(.inspectorBackground))
        .navigationBarBackButtonHidden(showsNavigationHeader)
        .navigationBarHidden(showsNavigationHeader)
    }

    private var detailsInset: CGFloat {
        showsNavigationHeader
            ? CampusSessionLayoutMetrics.phoneDetailsInset
            : CampusSessionLayoutMetrics.padInspectorInset
    }

    private var navigationHeader: some View {
        HStack {
            Button {
                dismiss()
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: "chevron.left")
                    Text("Session")
                }
                .campusTextStyle(.body)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .foregroundStyle(palette.color(.activeText))
            Spacer()
        }
        .padding(.horizontal, 20)
        .padding(.top, 2)
    }

    private func summary(now: Date) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(String(format: "Turn %02d", turnNumber))
                .campusTextStyle(.control)
                .foregroundStyle(palette.color(.textPrimary))
            HStack(alignment: .firstTextBaseline) {
                Text(TurnPresentation.clockDuration(TurnPresentation.elapsedSeconds(
                    startedAt: entry.turn.startedAt,
                    createdAt: entry.turn.createdAt,
                    finishedAt: entry.turn.finishedAt,
                    now: now
                )))
                .font(.system(size: 30, weight: .regular, design: .rounded))
                .monospacedDigit()
                Spacer()
                Label(
                    TurnPresentation.statusLabel(entry.turn.status),
                    systemImage: TurnPresentation.statusSymbol(entry.turn.status)
                )
                .labelStyle(.titleOnly)
                .campusTextStyle(.caption)
                .foregroundStyle(statusColor(entry.turn.status))
            }
        }
    }

    private func jobs(now: Date) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Jobs", count: entry.jobs.count)
            if entry.jobs.isEmpty {
                Text("—")
                    .campusTextStyle(.metadata)
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                ForEach(Array(entry.jobs.enumerated()), id: \.element.id) { index, job in
                    HStack(alignment: .top, spacing: 10) {
                        Image(systemName: TurnPresentation.statusSymbol(job.status))
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(statusColor(job.status))
                            .frame(width: 10)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(TurnPresentation.jobTitle(job, number: index + 1))
                                .campusTextStyle(.command)
                                .multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                            Text(job.kind)
                                .campusTextStyle(.metadata)
                                .foregroundStyle(palette.color(.textDim))
                        }
                        .layoutPriority(1)
                        Spacer(minLength: 4)
                        Text(job.status == "running" || job.status == "pending"
                            ? TurnPresentation.statusLabel(job.status)
                            : TurnPresentation.duration(
                                startedAt: job.startedAt,
                                createdAt: job.createdAt,
                                finishedAt: job.finishedAt,
                                now: now
                            ))
                            .campusTextStyle(.metadata)
                            .foregroundStyle(job.status == "running"
                                ? statusColor(job.status)
                                : palette.color(.textSecondary))
                    }
                }
            }
        }
    }

    private var artifactsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Artifacts", count: artifacts.count)
            if artifacts.isEmpty {
                Text("—")
                    .campusTextStyle(.metadata)
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                ForEach(artifacts) { artifact in
                    Button {
                        onOpenArtifact?(artifact.name)
                    } label: {
                        HStack(spacing: 10) {
                            Image(systemName: "square.fill")
                                .font(.system(size: 6))
                                .foregroundStyle(palette.color(.textDim))
                            Text(artifact.name)
                                .campusTextStyle(.command)
                                .lineLimit(1)
                            Spacer(minLength: 4)
                            Text("Ready")
                                .campusTextStyle(.metadata)
                                .foregroundStyle(palette.color(.activeText))
                        }
                    }
                    .buttonStyle(.plain)
                    .disabled(onOpenArtifact == nil)
                    .accessibilityLabel("Open artifact \(artifact.name)")
                }
            }
        }
    }

    private var usageSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Token usage")
            HStack(spacing: 30) {
                usageValue(TurnPresentation.inputUsage(entry.turn.usage), label: "Input")
                usageValue(TurnPresentation.outputUsage(entry.turn.usage), label: "Output")
            }
        }
    }

    private var executionSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Execution")
            executionRow("Provider", value: entry.turn.provider)
            executionRow("Agent", value: entry.turn.agent)
            executionRow("Thought", value: entry.turn.thoughtLevel)
            executionRow("Model", value: entry.turn.model)
            executionRow("Template", value: entry.turn.templateName)
        }
    }

    private func sectionTitle(_ title: String, count: Int? = nil) -> some View {
        HStack(spacing: 6) {
            Text(title)
                .font(.subheadline.weight(.semibold))
            if let count {
                Text(String(format: "%02d", count))
                    .campusTextStyle(.metadata)
                    .foregroundStyle(palette.color(.textDim))
            }
        }
        .foregroundStyle(palette.color(.textPrimary))
    }

    private func usageValue(_ value: String, label: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(value)
                .font(.title3)
                .monospacedDigit()
                .foregroundStyle(palette.color(.textPrimary))
            Text(label)
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.textSecondary))
        }
        .frame(minWidth: 54, alignment: .leading)
    }

    private func executionRow(_ label: String, value: String?) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(label)
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.textSecondary))
            Spacer(minLength: 8)
            Text(value ?? "—")
                .campusTextStyle(.metadata)
                .foregroundStyle(palette.color(.textPrimary))
                .multilineTextAlignment(.trailing)
        }
    }

    private func statusColor(_ status: String) -> Color {
        switch status {
        case "completed", "success": return palette.color(.success)
        case "failed", "error", "timeout": return palette.color(.failure)
        case "waiting_human": return palette.color(.waiting)
        case "running", "pending": return palette.color(.activeText)
        default: return palette.color(.textSecondary)
        }
    }
}
