import SwiftUI

/// The Statistics section (web S3.6): summary cards, provider share, token
/// types and the daily trend, with the 7/30 day window switch. All numbers
/// come from `GET /api/stats` — the client computes nothing beyond totals
/// the server already provides.
struct StatisticsPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var dailyDays = 7
    @State private var stats: StatsResponse?
    @State private var isLoading = false
    @State private var failureText: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text("STATISTICS")
                    .font(.system(size: 15, weight: .bold))
                    .kerning(2)
                Spacer()
                Picker("Window", selection: $dailyDays) {
                    Text("7d").tag(7)
                    Text("30d").tag(30)
                }
                .pickerStyle(.segmented)
                .frame(width: 140)
                .onChange(of: dailyDays) { newValue in
                    Task { await load(days: newValue) }
                }
                .disabled(manager.activeServer == nil)
            }
            if let failureText {
                Label(failureText, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
            if let stats {
                statsView(stats)
            } else if isLoading {
                ProgressView().frame(maxWidth: .infinity, minHeight: 120)
            } else if failureText == nil {
                Text(manager.activeServer == nil
                        ? "Connect a server to read its statistics."
                        : "No statistics loaded yet.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .task {
            await load(days: dailyDays)
        }
    }

    @ViewBuilder
    private func statsView(_ stats: StatsResponse) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            // Summary cards (web: TOKENS · Nd, turns, sessions).
            HStack(spacing: 12) {
                statCard(
                    title: "TOKENS · \(dailyDays)d",
                    value: stats.tokens.available ? shortNumber(stats.tokens.total) : "—",
                    detail: stats.tokens.available ? nil : "No turns reported token data"
                )
                statCard(
                    title: "TURNS · \(dailyDays)d",
                    value: shortNumber(stats.turns.count),
                    detail: deltaText(stats.turns)
                )
                statCard(
                    title: "SESSIONS",
                    value: shortNumber(stats.sessions.total),
                    detail: "\(stats.sessions.active) active · \(stats.sessions.waiting) waiting"
                )
            }
            // Provider share bars.
            if !stats.providerShare.isEmpty {
                group(title: "PROVIDER SHARE · TOKENS") {
                    ForEach(stats.providerShare, id: \.provider) { share in
                        HStack(spacing: 10) {
                            Text(share.provider)
                                .font(.caption.monospaced())
                                .frame(width: 90, alignment: .leading)
                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(Color.secondary.opacity(0.15))
                                    RoundedRectangle(cornerRadius: 3)
                                        .fill(Color.accentColor)
                                        .frame(width: geo.size.width * CGFloat(share.pct) / 100)
                                }
                            }
                            .frame(height: 12)
                            Text("\(share.pct)%")
                                .font(.caption.monospaced())
                                .frame(width: 40, alignment: .trailing)
                        }
                    }
                }
            }
            // Token types per provider (horizontal bars).
            if !stats.providerTokens.isEmpty {
                group(title: "TOKEN TYPES BY PROVIDER") {
                    ForEach(stats.providerTokens, id: \.provider) { provider in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(provider.provider)
                                    .font(.caption.monospaced())
                                Spacer()
                                Text(shortNumber(provider.total))
                                    .font(.caption.monospaced())
                                    .foregroundStyle(.secondary)
                            }
                            tokenBar("input", provider.input, total: provider.total, color: .blue)
                            tokenBar("output", provider.output, total: provider.total, color: .green)
                            tokenBar("cache read", provider.cacheRead, total: provider.total, color: .orange)
                            tokenBar("cache write", provider.cacheWrite, total: provider.total, color: .yellow)
                            tokenBar("reasoning", provider.reasoningOutput, total: provider.total, color: .purple)
                        }
                    }
                }
            }
            // Outcomes (status counts over the window).
            if !stats.outcomes.isEmpty {
                group(title: "OUTCOMES · \(dailyDays)d") {
                    ForEach(stats.outcomes, id: \.status) { outcome in
                        HStack {
                            Text(outcome.status)
                                .font(.caption.monospaced())
                            Spacer()
                            Text("\(outcome.count) · \(outcome.pct)%")
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
            // Daily turn counts (compact table).
            group(title: "DAILY TURNS · \(dailyDays)d") {
                let maxCount = max(stats.dailyTurns.map { $0.count }.max() ?? 1, 1)
                ForEach(stats.dailyTurns, id: \.date) { day in
                    HStack(spacing: 10) {
                        Text(day.date)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .frame(width: 84, alignment: .leading)
                        GeometryReader { geo in
                            RoundedRectangle(cornerRadius: 2)
                                .fill(Color.accentColor.opacity(0.7))
                                .frame(width: geo.size.width * CGFloat(day.count) / CGFloat(maxCount))
                        }
                        .frame(height: 8)
                        Text("\(day.count)")
                            .font(.caption2.monospaced())
                            .frame(width: 30, alignment: .trailing)
                    }
                }
            }
            if let range = rangeText(stats) {
                Text(range)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func tokenBar(_ label: String, _ value: Int, total: Int, color: Color) -> some View {
        HStack(spacing: 8) {
            Text(label)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .frame(width: 76, alignment: .leading)
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 2)
                        .fill(Color.secondary.opacity(0.12))
                    if total > 0 {
                        RoundedRectangle(cornerRadius: 2)
                            .fill(color)
                            .frame(width: geo.size.width * CGFloat(value) / CGFloat(max(total, 1)))
                    }
                }
            }
            .frame(height: 8)
            Text(shortNumber(value))
                .font(.caption2.monospaced())
                .frame(width: 56, alignment: .trailing)
        }
    }

    private func group<Content: View>(
        title: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.system(size: 9.5, weight: .bold))
                .kerning(1.2)
                .foregroundStyle(.secondary)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
    }

    private func statCard(title: String, value: String, detail: String?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.system(size: 9.5, weight: .bold))
                .kerning(1.2)
                .foregroundStyle(.secondary)
            Text(value)
                .font(.system(size: 22, weight: .semibold, design: .rounded))
            if let detail {
                Text(detail)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
    }

    private func deltaText(_ counter: StatsResponse.Counter) -> String? {
        guard let delta = counter.deltaPct else { return nil }
        return "\(delta >= 0 ? "+" : "")\(String(format: "%.1f", delta))% vs previous window"
    }

    private func rangeText(_ stats: StatsResponse) -> String? {
        // The range rides in the response (§14); the model keeps the fields
        // it shows, so the window text comes from the first daily entry.
        if let first = stats.dailyTurns.first?.date, let last = stats.dailyTurns.last?.date {
            return "Window \(first) … \(last) (UTC)"
        }
        return nil
    }

    private func shortNumber(_ value: Int) -> String {
        let formatter = ByteCountFormatter()
        formatter.countStyle = .decimal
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
        isLoading = true
        failureText = nil
        defer { isLoading = false }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        let repository = SettingsRepository(
            client: PodiumClient(baseURL: base, auth: credential, timeout: 15)
        )
        do {
            stats = try await repository.stats(dailyDays: days)
        } catch {
            failureText = error.requestMessage
        }
    }
}
