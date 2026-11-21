import SwiftUI

/// The Settings overlay (web S3): a full-screen page with the breadcrumb
/// top bar, a 224 pt left navigation and the section content. Sections
/// follow the web order; the web-only Debug section (web static directory)
/// has no native counterpart and is left out (design §3.3).
struct SettingsShellView: View {
    @ObservedObject var manager: ConnectionManager
    let services: AppServices
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var appearanceModel: AppearanceModel
    /// The active skin — Settings covers the whole screen, so it paints its
    /// chrome with the same palette as the shell (web S3 parity).
    let palette: SkinPalette
    @Environment(\.dismiss) private var dismiss

    enum Section: String, CaseIterable, Identifiable {
        case appearance
        case servers
        case templates
        case providers
        case storage
        case statistics
        case extensions
        case about

        var id: String { rawValue }

        var title: String {
            switch self {
            case .appearance: return "APPEARANCE"
            case .servers: return "SERVERS"
            case .templates: return "TEMPLATES"
            case .providers: return "PROVIDERS"
            case .storage: return "STORAGE"
            case .statistics: return "STATISTICS"
            case .extensions: return "EXTENSIONS"
            case .about: return "ABOUT"
            }
        }

        var systemImage: String {
            switch self {
            case .appearance: return "paintpalette"
            case .servers: return "server.rack"
            case .templates: return "flowchart"
            case .providers: return "plug"
            case .storage: return "internaldrive"
            case .statistics: return "chart.column"
            case .extensions: return "puzzlepiece.extension"
            case .about: return "info.circle"
            }
        }
    }

    @State private var section: Section = .appearance

    var body: some View {
        VStack(spacing: 0) {
            topBar
            Divider()
            HStack(spacing: 0) {
                navigation
                Divider()
                content
            }
        }
        .background(palette.color(.bgBase))
        .preferredColorScheme(palette.preferredColorScheme)
        .tint(palette.color(.accent))
    }

    private var topBar: some View {
        HStack(spacing: 10) {
            Text("CONDUCTOR")
                .font(.system(size: 14, weight: .bold))
                .kerning(2.5)
                .foregroundStyle(palette.color(.textPrimary))
            Text("/ settings" + (section == .appearance ? "" : " / \(section.rawValue)"))
                .font(.system(size: 10.5, design: .monospaced))
                .foregroundStyle(palette.color(.textSecondary))
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(palette.color(.bgInset), in: RoundedRectangle(cornerRadius: 4))
            Spacer()
            Button {
                dismiss()
            } label: {
                Image(systemName: "xmark")
                    .foregroundStyle(palette.color(.textSecondary))
                    .frame(width: 40, height: 40)
            }
            .buttonStyle(.plain)
            .keyboardShortcut(.cancelAction)
            .accessibilityLabel("Close Settings")
        }
        .padding(.horizontal, 12)
        .frame(height: PadShellMetrics.topBarHeight)
        .background(palette.color(.bgPanel))
    }

    private var navigation: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("SETTINGS")
                .font(.system(size: 9.5, weight: .bold))
                .kerning(1.5)
                .foregroundStyle(.secondary)
                .padding(.horizontal, 10)
                .padding(.top, 12)
                .padding(.bottom, 8)
            ForEach(Section.allCases) { candidate in
                Button {
                    section = candidate
                } label: {
                    HStack(spacing: 8) {
                        Image(systemName: candidate.systemImage)
                            .font(.system(size: 12))
                            .frame(width: 16)
                        Text(candidate.title)
                            .font(.system(size: 12.5))
                        Spacer()
                    }
                    .padding(.vertical, 9)
                    .padding(.horizontal, 10)
                    .background(
                        section == candidate
                            ? Color.accentColor.opacity(0.15)
                            : Color.clear,
                        in: RoundedRectangle(cornerRadius: 6)
                    )
                    .foregroundStyle(section == candidate ? Color.accentColor : Color.primary)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.horizontal, 8)
            }
            Spacer()
        }
        .frame(width: PadShellMetrics.settingsNavWidth)
        .background(palette.color(.bgPanel))
    }

    @ViewBuilder
    private var content: some View {
        ScrollView {
            Group {
                switch section {
                case .appearance:
                    AppearancePage(manager: manager, preferences: preferences, model: appearanceModel)
                case .servers:
                    ServersPage(manager: manager)
                case .templates:
                    TemplatesPage(manager: manager)
                case .providers:
                    ProvidersPage(manager: manager)
                case .storage:
                    StoragePage(services: services, preferences: preferences, manager: manager)
                case .statistics:
                    StatisticsPage(manager: manager)
                case .extensions:
                    ExtensionsPage(manager: manager)
                case .about:
                    AboutPage(manager: manager)
                }
            }
            .padding(.top, 22)
            .padding(.horizontal, 28)
            .padding(.bottom, 28)
        }
    }
}
