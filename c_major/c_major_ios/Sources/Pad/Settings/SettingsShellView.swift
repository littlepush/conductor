import SwiftUI

/// The Settings overlay (settings/01–29 of the 2026-11 boards): a
/// full-screen page with the identity sidebar on the left — logo, the
/// section list, the server footer and the back button — and the section
/// content on the right under the "Settings" breadcrumb and the section
/// title. The circular close button sits at the top right of the content.
/// The iPhone has no Settings entry point (design §4.2); this surface is
/// iPad only.
struct SettingsShellView: View {
    @ObservedObject var manager: ConnectionManager
    let services: AppServices
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var appearanceModel: AppearanceModel
    /// Settings covers the whole screen, so it paints its chrome with the
    /// same palette as the shell and re-injects it for its pages.
    let palette: SkinPalette
    @Environment(\.dismiss) private var dismiss

    /// Sidebar order and icons follow the finalized boards (settings/01).
    enum Section: String, CaseIterable, Identifiable {
        case appearance
        case servers
        case templates
        case providers
        case extensions
        case storage
        case statistics
        case about

        var id: String { rawValue }

        var title: String {
            switch self {
            case .appearance: return "Appearance"
            case .servers: return "Servers"
            case .templates: return "Templates"
            case .providers: return "Providers"
            case .extensions: return "Extensions"
            case .storage: return "Storage"
            case .statistics: return "Statistics"
            case .about: return "About"
            }
        }

        var systemImage: String {
            switch self {
            case .appearance: return "paintpalette"
            case .servers: return "server.rack"
            case .templates: return "doc.text"
            case .providers: return "gearshape.circle"
            case .extensions: return "square.stack.3d.up"
            case .storage: return "archivebox"
            case .statistics: return "chart.bar"
            case .about: return "message"
            }
        }
    }

    @State private var section: Section = .appearance

    var body: some View {
        HStack(spacing: 0) {
            navigation
            content
        }
        .background(palette.color(.bgBase))
        .preferredColorScheme(palette.preferredColorScheme)
        .tint(palette.color(.accent))
        .environment(\.skinPalette, palette)
    }

    // MARK: - Sidebar

    private var navigation: some View {
        VStack(alignment: .leading, spacing: 0) {
            brand
                .padding(.horizontal, 20)
                .padding(.top, 20)
            Text("Settings")
                .font(.system(size: 20, weight: .bold))
                .foregroundStyle(palette.color(.textPrimary))
                .padding(.horizontal, 20)
                .padding(.top, 28)
                .padding(.bottom, 12)
            VStack(spacing: 2) {
                ForEach(Section.allCases) { candidate in
                    row(candidate)
                }
            }
            .padding(.horizontal, 12)
            Spacer()
            serverFooter
            backButton
        }
        .frame(width: PadShellMetrics.settingsNavWidth)
        .background(palette.color(.bgPanel))
    }

    private var brand: some View {
        HStack(spacing: 10) {
            BrandMark17(color: palette.color(.textPrimary))
                .frame(width: 22, height: 22)
            Text("Conductor")
                .font(.system(size: 17, weight: .bold))
                .foregroundStyle(palette.color(.textPrimary))
        }
        .accessibilityElement(children: .combine)
    }

    private func row(_ candidate: Section) -> some View {
        let selected = section == candidate
        return Button {
            section = candidate
        } label: {
            HStack(spacing: 10) {
                Image(systemName: candidate.systemImage)
                    .font(.system(size: 14))
                    .foregroundStyle(palette.color(selected ? .textPrimary : .textSecondary))
                    .frame(width: 18)
                Text(candidate.title)
                    .font(.system(size: 14.5, weight: selected ? .semibold : .regular))
                    .foregroundStyle(palette.color(.textPrimary))
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(palette.color(.textDim))
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 10)
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(selected ? palette.color(.bgElevated) : Color.clear)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var serverFooter: some View {
        HStack(spacing: 10) {
            Image(systemName: "server.rack")
                .font(.system(size: 14))
                .foregroundStyle(palette.color(.textSecondary))
            VStack(alignment: .leading, spacing: 1) {
                Text(manager.activeServer?.displayName ?? "No server")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(palette.color(.textPrimary))
                    .lineLimit(1)
                Text(manager.activeServer == nil ? "Not connected" : "Connected")
                    .font(.system(size: 12))
                    .foregroundStyle(palette.color(.textSecondary))
            }
            Spacer()
        }
        .padding(.horizontal, 20)
        .padding(.bottom, 10)
        .accessibilityElement(children: .combine)
    }

    private var backButton: some View {
        GlassIconButton(systemImage: "chevron.left", accessibilityLabel: "Close Settings") {
            dismiss()
        }
        .padding(.leading, 20)
        .padding(.bottom, 24)
        .keyboardShortcut(.cancelAction)
    }

    // MARK: - Content

    private var content: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Settings")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                    Text(section.title)
                        .font(.system(size: 26, weight: .bold))
                        .foregroundStyle(palette.color(.textPrimary))
                }
                Spacer()
                GlassIconButton(systemImage: "xmark", accessibilityLabel: "Close Settings") {
                    dismiss()
                }
            }
            .padding(.horizontal, 24)
            .padding(.top, 20)
            sectionContent
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                .padding(.horizontal, 24)
                .padding(.bottom, 24)
        }
    }

    @ViewBuilder
    private var sectionContent: some View {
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
}
