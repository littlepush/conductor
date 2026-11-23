import SwiftUI

/// The About section (settings/29 of the 2026-11 boards): the app identity
/// block, the connected server's versions from `GET /api/health`, and the
/// data-placement footnote. Data sources (design §6.2): the app version
/// from the bundle, the server name from the connection record, the server
/// version and baton version from the health endpoint.
struct AboutPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var health: HealthResponse?
    @State private var failureText: String?
    @State private var isLoading = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            identity
            connectedServer
            Text("Sessions, templates and statistics live on the server. The device keeps connections, credentials, drafts and appearance choices.")
                .font(.system(size: 13.5))
                .foregroundStyle(palette.color(.textSecondary))
            Spacer()
        }
        .padding(.top, 8)
        .task {
            await loadHealth()
        }
    }

    private var identity: some View {
        HStack(spacing: 16) {
            BrandMark17(color: palette.color(.textPrimary))
                .frame(width: 40, height: 40)
            VStack(alignment: .leading, spacing: 4) {
                Text("Conductor")
                    .font(.system(size: 24, weight: .bold))
                    .foregroundStyle(palette.color(.textPrimary))
                Text("Native client for iPhone and iPad · version \(appVersion)")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var connectedServer: some View {
        VStack(alignment: .leading, spacing: 14) {
            GlassSectionHeader(title: "Connected server")
            if let server = manager.activeServer {
                VStack(alignment: .leading, spacing: 0) {
                    infoRow(label: "Server", value: server.displayName)
                    divider
                    infoRow(label: "Service", value: "podium")
                    divider
                    infoRow(label: "Server version", value: health?.version ?? "—")
                    divider
                    infoRow(label: "Component", value: health?.batonVersion ?? "—")
                }
                if let failureText {
                    Text(failureText)
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.warn))
                }
            } else {
                Text("No server is currently active.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
    }

    private var divider: some View {
        Rectangle()
            .fill(palette.color(.borderSubtle))
            .frame(height: 1)
    }

    private func infoRow(label: String, value: String) -> some View {
        HStack {
            Text(label)
                .font(.system(size: 14.5, weight: .medium))
                .foregroundStyle(palette.color(.textPrimary))
            Spacer()
            Text(value)
                .font(.system(size: 13.5, design: .monospaced))
                .foregroundStyle(palette.color(.textSecondary))
                .lineLimit(1)
        }
        .padding(.vertical, 12)
    }

    /// The app's own version from the bundle (design §6.2 — the About page
    /// names the app version next to the server's).
    private var appVersion: String {
        let short = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String
        switch (short, build) {
        case (let short?, let build?) where short != build:
            return "\(short) (\(build))"
        case (let short?, _):
            return short
        default:
            return "unknown"
        }
    }

    private func loadHealth() async {
        guard let server = manager.activeServer else {
            health = nil
            failureText = nil
            return
        }
        isLoading = true
        defer { isLoading = false }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        let client = PodiumClient(baseURL: base, auth: credential, timeout: 5)
        do {
            health = try await client.get("/api/health")
            failureText = nil
        } catch {
            // The page keeps the last read values; the failure explains the
            // stale rows instead of blanking them.
            failureText = error.requestMessage
        }
    }
}
