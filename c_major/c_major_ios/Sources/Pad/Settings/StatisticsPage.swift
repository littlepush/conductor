import SwiftUI

struct StatisticsChartLayout: Equatable {
    let barWidth: CGFloat
    let spacing: CGFloat

    func width(for dayCount: Int) -> CGFloat {
        guard dayCount > 0 else { return 0 }
        return CGFloat(dayCount) * barWidth + CGFloat(dayCount - 1) * spacing
    }

    static func measured(for dayCount: Int) -> StatisticsChartLayout {
        if dayCount <= 7 {
            return StatisticsChartLayout(barWidth: 30, spacing: 90.5)
        }
        return StatisticsChartLayout(barWidth: 14, spacing: 14)
    }
}

/// The Statistics section (settings/27–28 of the 2026-11 boards): the
/// server name with the 7/30-day window switch, the three summary cards,
/// the provider share bars, the turn outcomes and the daily activity
/// columns. Every number comes from `GET /api/stats` (design §6.2) — the
/// client computes nothing beyond the bar scaling it needs to draw.
struct StatisticsPage: View {
    @ObservedObject var manager: ConnectionManager

    private struct DayWindow: Identifiable, Hashable {
        let days: Int
        var id: Int { days }
        var label: String { "\(days) days" }
    }

    private static let windows = [DayWindow(days: 7), DayWindow(days: 30)]

    @State private var window: DayWindow = Self.windows[0]
    @State private var stats: StatsResponse?
    @State private var isLoading = false
    @State private var loadingRequestID: UUID?
    @State private var failureText: String?

    @Environment(\.skinPalette) private var palette

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                header
                if let failureText {
                    GlassErrorBanner(title: failureText)
                }
                if let stats {
                    statsView(stats)
                } else if isLoading {
                    ProgressView().frame(maxWidth: .infinity, minHeight: 120)
                } else if failureText == nil {
                    Text(manager.activeServer == nil
                            ? "Connect a server to read its statistics."
                            : "No statistics loaded yet.")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
            .padding(.top, 8)
            .frame(maxWidth: SettingsLayoutMetrics.statisticsWidth, alignment: .leading)
        }
        .task(id: window.days) {
            await load(days: window.days)
        }
    }

    private var header: some View {
        HStack(alignment: .center) {
            GlassSectionHeader(title: manager.activeServer?.displayName ?? "Server")
            Spacer()
            GlassSegmentedControl(
                options: Self.windows,
                title: { $0.label },
                selection: Binding(
                    get: { window },
                    set: { newValue in
                        window = newValue
                    }
                )
            )
            .frame(width: 248)
            .offset(y: 17)
            .disabled(manager.activeServer == nil)
        }
    }

    @ViewBuilder
    private func statsView(_ stats: StatsResponse) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            // The three summary cards (settings/27).
            HStack(spacing: 21) {
                metricCard(title: "Tokens", value: stats.tokens.available ? shortNumber(stats.tokens.total) : "—")
                metricCard(title: "Turns", value: shortNumber(stats.turns.count))
                metricCard(title: "Sessions now", value: shortNumber(stats.sessions.active))
            }
            HStack(alignment: .top, spacing: 40) {
                if !stats.providerShare.isEmpty {
                    VStack(alignment: .leading, spacing: 27) {
                        GlassSectionHeader(title: "Provider share")
                        VStack(alignment: .leading, spacing: 26) {
                            ForEach(Array(stats.providerShare.enumerated()), id: \.element.provider) { index, share in
                                shareRow(share, highlighted: index == 0)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.top, 35)
                    }
                    .frame(width: 436, alignment: .leading)
                }
                if !stats.outcomes.isEmpty {
                    VStack(alignment: .leading, spacing: 27) {
                        GlassSectionHeader(title: "Turn outcomes")
                        VStack(alignment: .leading, spacing: 26) {
                            ForEach(stats.outcomes, id: \.status) { outcome in
                                HStack {
                                    Text(outcome.status.capitalized)
                                        .font(.system(size: 14))
                                        .foregroundStyle(palette.color(.textPrimary))
                                    Spacer()
                                    Text("\(outcome.count)")
                                        .font(.system(size: 13.5, design: .monospaced))
                                        .foregroundStyle(palette.color(.textSecondary))
                                }
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.top, 35)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if !stats.dailyTurns.isEmpty {
                VStack(alignment: .leading, spacing: 16) {
                    GlassSectionHeader(title: "Daily activity")
                    dailyChart(stats.dailyTurns)
                }
                .padding(.top, 65)
            }
        }
        .frame(width: 852, alignment: .leading)
        .padding(.top, 32)
        .offset(x: -1, y: 10)
    }

    private func metricCard(title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.textSecondary))
            Text(value)
                .font(.system(size: 26, weight: .bold, design: .rounded))
                .foregroundStyle(palette.color(.textPrimary))
        }
        .padding(16)
        .frame(
            maxWidth: .infinity,
            minHeight: SettingsLayoutMetrics.statisticsCardHeight,
            maxHeight: SettingsLayoutMetrics.statisticsCardHeight,
            alignment: .topLeading
        )
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(palette.color(.appearanceCardBackground))
        )
    }

    private func shareRow(_ share: StatsResponse.ProviderShare, highlighted: Bool) -> some View {
        HStack(spacing: 12) {
            Text(share.provider)
                .font(.system(size: 13.5, design: .monospaced))
                .foregroundStyle(palette.color(.textPrimary))
                .frame(width: 103, alignment: .leading)
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    // The full-width track keeps every row the same width,
                    // so the percentages compare at a glance (settings/27).
                    Rectangle()
                        .fill(palette.color(.selectedBackground))
                        .frame(height: 2)
                    Rectangle()
                        .fill(
                            palette.color(
                                highlighted
                                    ? .appearancePreviewAccent
                                    : .messageOptionsDragIndicator
                            )
                        )
                        .frame(width: geo.size.width * CGFloat(share.pct) / 100, height: 3)
                }
            }
            .frame(height: 8)
            Text("\(share.pct)%")
                .font(.system(size: 13, design: .monospaced))
                .foregroundStyle(palette.color(.textPrimary))
                .frame(width: 44, alignment: .trailing)
        }
        .frame(width: 407, alignment: .leading)
    }

    /// The daily columns (settings/27): equal-width bars, the most recent
    /// day highlighted with the selected fill, the others in metadata gray.
    private func dailyChart(_ days: [StatsResponse.DailyTurn]) -> some View {
        let maxCount = max(days.map { $0.count }.max() ?? 1, 1)
        let layout = StatisticsChartLayout.measured(for: days.count)
        return HStack(alignment: .bottom, spacing: layout.spacing) {
            ForEach(Array(days.enumerated()), id: \.element.date) { index, day in
                VStack {
                    RoundedRectangle(cornerRadius: 2)
                        .fill(index == days.count - 1
                            ? palette.color(.selectedBackground)
                            : palette.color(.messageOptionsSecondaryText))
                        .frame(
                            width: layout.barWidth,
                            height: max(8, CGFloat(day.count) / CGFloat(maxCount) * 60)
                        )
                }
            }
        }
        .frame(width: layout.width(for: days.count), alignment: .leading)
        .frame(height: 130, alignment: .bottom)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Daily turns, most recent day \(days.last?.count ?? 0)")
    }

    private func shortNumber(_ value: Int) -> String {
        if value >= 1_000_000 {
            return String(format: "%.1fM", Double(value) / 1_000_000)
        }
        if value >= 1_000 {
            return String(format: "%.1fk", Double(value) / 1_000)
        }
        return String(value)
    }

    private func load(days: Int) async {
        guard let server = manager.activeServer else { return }
        if SettingsVisualFixture.isEnabled {
            failureText = nil
            isLoading = false
            stats = visualFixtureStats(days: days)
            return
        }
        let requestID = UUID()
        loadingRequestID = requestID
        isLoading = true
        failureText = nil
        defer {
            if loadingRequestID == requestID {
                isLoading = false
                loadingRequestID = nil
            }
        }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        let repository = SettingsRepository(
            client: PodiumClient(baseURL: base, auth: credential, timeout: 15)
        )
        do {
            let response = try await repository.stats(dailyDays: days)
            guard !Task.isCancelled,
                  loadingRequestID == requestID,
                  window.days == days else { return }
            stats = response
        } catch {
            guard !Task.isCancelled,
                  loadingRequestID == requestID,
                  window.days == days else { return }
            failureText = error.requestMessage
        }
    }

    private func visualFixtureStats(days: Int) -> StatsResponse {
        let thirtyDayCounts = [
            8, 15, 12, 5, 22, 7, 25, 34, 13, 25,
            16, 19, 6, 17, 9, 37, 18, 24, 32, 14,
            19, 4, 18, 34, 21, 14, 28, 6, 18, 23,
        ]
        let counts = days == 30 ? thirtyDayCounts : Array(thirtyDayCounts.suffix(7))
        let dailyTurns = counts.enumerated().map { index, count in
            StatsResponse.DailyTurn(date: "day-\(index + 1)", count: count)
        }
        return StatsResponse(
            turns: StatsResponse.Counter(count: 312, prevCount: nil, deltaPct: nil, formatterCount: nil),
            jobs: StatsResponse.Counter(count: 428, prevCount: nil, deltaPct: nil, formatterCount: nil),
            tokens: StatsResponse.Tokens(
                input: 1_100_000,
                output: 420_000,
                cacheRead: 90_000,
                cacheWrite: 20_000,
                reasoningOutput: 10_000,
                total: 1_640_000,
                available: true
            ),
            sessions: StatsResponse.Sessions(total: 96, active: 24, waiting: 3),
            dailyTurns: dailyTurns,
            providerShare: [
                StatsResponse.ProviderShare(provider: "opencode", tokens: 1_049_600, pct: 64),
                StatsResponse.ProviderShare(provider: "claude", tokens: 393_600, pct: 24),
                StatsResponse.ProviderShare(provider: "kimi", tokens: 196_800, pct: 12),
            ],
            outcomes: [
                StatsResponse.Outcome(status: "completed", count: 280, pct: 90),
                StatsResponse.Outcome(status: "waiting", count: 20, pct: 6),
                StatsResponse.Outcome(status: "failed", count: 12, pct: 4),
            ],
            providerTokens: []
        )
    }
}
