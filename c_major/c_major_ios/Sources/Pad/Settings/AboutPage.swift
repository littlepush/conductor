import SwiftUI

/// The About section (web S3.10): the connected server's version card from
/// the health endpoint.
struct AboutPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var health: HealthResponse?
    @State private var failureText: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("ABOUT")
                .font(.system(size: 15, weight: .bold))
                .kerning(2)
            if let health {
                VStack(spacing: 14) {
                    Text("CONDUCTOR · podium")
                        .font(.system(size: 15, weight: .bold))
                        .kerning(2)
                    Text("v\(health.version ?? "unknown") · protocol \(health.protocolValue)")
                        .font(.system(.footnote, design: .monospaced))
                        .foregroundStyle(.secondary)
                    if let baton = health.batonVersion {
                        Text("baton v\(baton)")
                            .font(.system(.footnote, design: .monospaced))
                            .foregroundStyle(.secondary)
                    }
                }
                .frame(maxWidth: .infinity)
                .padding(24)
                .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 12))
            } else if let failureText {
                Label(failureText, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            } else {
                ProgressView().frame(maxWidth: .infinity, minHeight: 80)
            }
            Text("The native iPhone and iPad client for Conductor. Sessions, templates and statistics live on the podium server; this device keeps only connection records, credentials, drafts and appearance choices.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .task {
            await loadHealth()
        }
    }

    private func loadHealth() async {
        guard let server = manager.activeServer else {
            failureText = "Connect a server to read its version."
            return
        }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        let client = PodiumClient(baseURL: base, auth: credential, timeout: 5)
        do {
            health = try await client.get("/api/health")
            failureText = nil
        } catch {
            failureText = error.requestMessage
        }
    }
}
