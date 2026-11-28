import SwiftUI

struct SettingsIdentityBlock: View {
    let markName: String
    let title: String
    let subtitle: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        HStack(alignment: .top, spacing: SettingsLayoutMetrics.identityMarkTextSpacing) {
            Image(markName)
                .renderingMode(.original)
                .resizable()
                .scaledToFit()
                .frame(
                    width: SettingsLayoutMetrics.identityMarkSize,
                    height: SettingsLayoutMetrics.identityMarkSize
                )
                .accessibilityHidden(true)
            VStack(
                alignment: .leading,
                spacing: SettingsLayoutMetrics.identityTitleSubtitleSpacing
            ) {
                Text(title)
                    .settingsTextStyle(.identityTitle)
                    .foregroundStyle(palette.color(.identityText))
                Text(subtitle)
                    .settingsTextStyle(.detailBody)
                    .foregroundStyle(palette.color(.messageOptionsSecondaryText))
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.top, 11)
        }
        .accessibilityElement(children: .combine)
    }
}

struct SettingsDetailFootnote: View {
    let text: String
    let wideText: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        ViewThatFits(in: .horizontal) {
            styledText(wideText)
                .frame(width: SettingsLayoutMetrics.detailFootnoteWidth, alignment: .leading)
            styledText(text)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func styledText(_ text: String) -> some View {
        Text(text)
            .settingsTextStyle(.detailFootnote)
            .lineSpacing(SettingsLayoutMetrics.detailFootnoteLineSpacing)
            .foregroundStyle(palette.color(.messageOptionsSecondaryText))
    }
}

struct SettingsKeyValueRow: View {
    let label: String
    let value: String

    @Environment(\.skinPalette) private var palette
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: CampusLayoutMetrics.sectionContentSpacing) {
                    labelText
                    valueText
                }
            } else {
                HStack {
                    labelText
                    Spacer()
                    valueText
                }
            }
        }
        .padding(.vertical, SettingsLayoutMetrics.keyValueRowVerticalPadding)
    }

    private var labelText: some View {
        Text(label)
            .settingsTextStyle(.keyValueLabel)
            .foregroundStyle(palette.color(.choiceText))
    }

    private var valueText: some View {
        Text(value)
            .settingsTextStyle(.keyValueValue)
            .foregroundStyle(palette.color(.messageOptionsSecondaryText))
            .fixedSize(horizontal: false, vertical: true)
            .multilineTextAlignment(dynamicTypeSize.isAccessibilitySize ? .leading : .trailing)
    }
}

/// The About section (settings/29 of the 2026-11 boards): the app identity
/// block, the connected server's versions from `GET /api/health`, and the
/// data-placement footnote. Data sources (design §6.2): the server name
/// from the connection record, plus the server and baton versions from the
/// health endpoint.
struct AboutPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var health: HealthResponse?
    @State private var failureText: String?
    @State private var isLoading = false

    @Environment(\.skinPalette) private var palette
    var body: some View {
        GeometryReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    SettingsIdentityBlock(
                        markName: "SettingsAboutMark",
                        title: "Conductor",
                        subtitle: "Native client for iPhone and iPad"
                    )
                    connectedServer
                        .padding(.top, SettingsLayoutMetrics.detailPrimarySectionSpacing)
                    SettingsDetailFootnote(
                        text: "Sessions, templates and statistics live on the server. The device keeps connections, credentials, drafts and appearance choices.",
                        wideText: "Sessions, templates and statistics live on the server. The device keeps connections, credentials, drafts and appearance\nchoices."
                    )
                        .padding(.top, SettingsLayoutMetrics.detailFootnoteTopSpacing)
                }
                .frame(width: proxy.size.width, alignment: .leading)
            }
        }
        .padding(.top, SettingsLayoutMetrics.detailIdentityTopInset)
        .task {
            await loadHealth()
        }
    }

    @ViewBuilder
    private var connectedServer: some View {
        VStack(alignment: .leading, spacing: SettingsLayoutMetrics.detailSectionSpacing) {
            Text("Connected server")
                .settingsTextStyle(.detailSectionTitle)
                .foregroundStyle(palette.color(.choiceText))
            if let server = manager.activeServer {
                VStack(alignment: .leading, spacing: 0) {
                    SettingsKeyValueRow(label: "Server", value: server.displayName)
                    SettingsKeyValueRow(label: "Service", value: "podium")
                    SettingsKeyValueRow(label: "Server version", value: health?.version ?? "—")
                    SettingsKeyValueRow(label: "Component", value: health?.batonVersion ?? "—")
                }
                if let failureText {
                    Text(failureText)
                        .settingsTextStyle(.detailBody)
                        .foregroundStyle(palette.color(.warn))
                }
            } else {
                Text("No server is currently active.")
                    .settingsTextStyle(.detailBody)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .frame(maxWidth: SettingsLayoutMetrics.detailContentWidth, alignment: .leading)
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
