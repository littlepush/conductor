import SwiftUI

enum SettingsLayoutMetrics {
    static let sidebarWidth: CGFloat = 224
    static let contentInset: CGFloat = 32
    static let contentWidth: CGFloat = 882
    static let sectionTopInset: CGFloat = 32
    static let categoryRowHeight: CGFloat = 46
    static let categorySurfaceHeight: CGFloat = 40
    static let secondaryActionSurfaceHeight: CGFloat = 34
    static let appearanceCardWidth: CGFloat = 294
    static let appearanceCardHeight: CGFloat = 121
    static let statisticsWidth: CGFloat = 872
    static let statisticsCardHeight: CGFloat = 102
}

/// Unsaved AGENTS.md sections grouped by server. Empty text remains a valid
/// draft because clearing a non-empty saved section is itself an edit.
struct AgentsMDDraftCollection: Equatable {
    private var values: [UUID: [String: String]] = [:]

    var hasUnsavedChanges: Bool { !values.isEmpty }

    func drafts(for serverID: UUID) -> [String: String] {
        values[serverID] ?? [:]
    }

    mutating func setDrafts(_ drafts: [String: String], for serverID: UUID) {
        if drafts.isEmpty {
            values[serverID] = nil
        } else {
            values[serverID] = drafts
        }
    }
}

/// The Settings overlay (settings/01–29 of the 2026-11 boards): a
/// full-screen page. Regular width shows the identity sidebar beside the
/// selected section. Compact iPad windows show the section list first and
/// push the selected section as a detail page. The iPhone has no Settings
/// entry point (design §4.2); this surface is iPad only.
struct SettingsShellView: View {
    @ObservedObject var manager: ConnectionManager
    let services: AppServices
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var appearanceModel: AppearanceModel
    /// Settings covers the whole screen, so it paints its chrome with the
    /// same palette as the shell and re-injects it for its pages.
    let palette: SkinPalette
    @Environment(\.dismiss) private var dismiss
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass

    /// Sidebar order and icons follow the finalized boards (settings/01).
    enum Section: String, CaseIterable, Identifiable, Hashable {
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
            case .templates: return "archivebox"
            case .providers: return "cpu"
            case .extensions: return "square.stack.3d.up"
            case .storage: return "archivebox"
            case .statistics: return "waveform.path.ecg"
            case .about: return "questionmark.bubble"
            }
        }
    }

    @Binding var section: Section
    @State private var compactPath: [Section] = []
    @State private var detailTitle: String?
    @State private var agentsMDDrafts = AgentsMDDraftCollection()
    @State private var confirmingDiscardAndClose = false

    var body: some View {
        GeometryReader { proxy in
            let compact = isCompact(width: proxy.size.width)
            Group {
                if compact {
                    compactNavigation
                } else {
                    HStack(spacing: 0) {
                        navigation
                        content(for: section)
                    }
                }
            }
            .onChange(of: compact) { wasCompact, isCompact in
                if !wasCompact, isCompact, compactPath.isEmpty {
                    compactPath = [section]
                }
            }
        }
        .background(palette.color(.bgBase))
        .preferredColorScheme(palette.preferredColorScheme)
        .tint(palette.color(.accent))
        .environment(\.skinPalette, palette)
        .onChange(of: section) { _, _ in
            detailTitle = nil
        }
        .interactiveDismissDisabled(agentsMDDrafts.hasUnsavedChanges)
        .confirmationDialog(
            "Discard unsaved AGENTS.md changes?",
            isPresented: $confirmingDiscardAndClose,
            titleVisibility: .visible
        ) {
            Button("Discard changes and close", role: .destructive) {
                dismiss()
            }
            Button("Keep Settings open", role: .cancel) {}
        } message: {
            Text("Closing Settings now loses the AGENTS.md changes that have not been saved.")
        }
    }

    private func isCompact(width: CGFloat) -> Bool {
        !PadShellMetrics.prefersThreeColumns(
            totalWidth: width,
            horizontalSizeClassIsCompact: horizontalSizeClass == .compact
        )
    }

    private var compactNavigation: some View {
        NavigationStack(path: $compactPath) {
            compactCategoryList
                .navigationDestination(for: Section.self) { candidate in
                    compactDetail(for: candidate)
                        .onAppear {
                            section = candidate
                        }
                }
        }
    }

    private var compactCategoryList: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Settings")
                    .font(.system(size: 26, weight: .bold))
                    .foregroundStyle(palette.color(.textPrimary))
                Spacer()
                GlassIconButton(systemImage: "xmark", accessibilityLabel: "Close Settings") {
                    requestDismiss()
                }
            }
            .padding(.horizontal, 20)
            .padding(.top, 16)
            .padding(.bottom, 12)
            ScrollView {
                LazyVStack(spacing: 2) {
                    ForEach(Section.allCases) { candidate in
                        NavigationLink(value: candidate) {
                            rowLabel(candidate, selected: section == candidate)
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 12)
            }
            serverFooter
            backButton
        }
        .background(palette.color(.bgPanel))
        .navigationBarHidden(true)
    }

    private func compactDetail(for candidate: Section) -> some View {
        sectionContent(for: candidate)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .padding(.horizontal, 20)
            .padding(.bottom, 20)
            .background(palette.color(.bgBase))
            .navigationTitle(detailTitle ?? candidate.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        requestDismiss()
                    } label: {
                        Image(systemName: "xmark")
                    }
                    .accessibilityLabel("Close Settings")
                }
            }
    }

    // MARK: - Sidebar

    private var navigation: some View {
        VStack(alignment: .leading, spacing: 0) {
            brand
                .padding(.horizontal, 20)
                .padding(.top, 12)
            Text("Settings")
                .font(.system(size: 20, weight: .bold))
                .foregroundStyle(palette.color(.textPrimary))
                .padding(.horizontal, 20)
                .padding(.top, 40)
                .padding(.bottom, 24)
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
        .frame(width: SettingsLayoutMetrics.sidebarWidth)
        .background(palette.color(.bgPanel))
    }

    private var brand: some View {
        ConductorIdentity(markSize: 20)
    }

    private func row(_ candidate: Section) -> some View {
        let selected = section == candidate
        return Button {
            section = candidate
        } label: {
            rowLabel(candidate, selected: selected)
        }
        .buttonStyle(.plain)
        .frame(height: SettingsLayoutMetrics.categoryRowHeight)
    }

    private func rowLabel(_ candidate: Section, selected: Bool) -> some View {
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
        .frame(height: SettingsLayoutMetrics.categorySurfaceHeight)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(selected ? palette.color(.selectedBackground) : Color.clear)
        )
        .contentShape(Rectangle())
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
        CampusButton(
            title: "Back to session",
            systemImage: nil,
            style: .quiet,
            fillsWidth: true
        ) {
            requestDismiss()
        }
        .frame(maxWidth: .infinity)
        .background {
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.controlCornerRadius,
                style: .continuous
            )
            .fill(palette.color(.secondaryActionBackground))
            .frame(height: SettingsLayoutMetrics.secondaryActionSurfaceHeight)
        }
        .padding(.leading, 16)
        .padding(.trailing, 18)
        .padding(.bottom, 12)
        .keyboardShortcut(.cancelAction)
    }

    // MARK: - Content

    private func content(for section: Section) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(detailTitle == nil ? "Settings" : "Settings / \(section.title)")
                        .font(.system(size: 11.5))
                        .foregroundStyle(palette.color(.textSecondary))
                    Text(detailTitle ?? section.title)
                        .font(.system(size: 22, weight: .bold))
                        .foregroundStyle(palette.color(.textPrimary))
                }
                Spacer()
                Button {
                    requestDismiss()
                } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 16, weight: .regular))
                        .foregroundStyle(palette.color(.textSecondary))
                        .frame(width: CampusControlMetrics.touchTarget, height: CampusControlMetrics.touchTarget)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Close Settings")
            }
            .padding(.horizontal, SettingsLayoutMetrics.contentInset)
            .padding(.top, 20)
            sectionContent(for: section)
                .frame(
                    maxWidth: SettingsLayoutMetrics.contentWidth,
                    maxHeight: .infinity,
                    alignment: .topLeading
                )
                .padding(.top, sectionTopInset(for: section))
                .padding(.horizontal, SettingsLayoutMetrics.contentInset)
                .padding(.bottom, 24)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func sectionTopInset(for section: Section) -> CGFloat {
        section == .statistics ? 0 : SettingsLayoutMetrics.sectionTopInset
    }

    @ViewBuilder
    private func sectionContent(for section: Section) -> some View {
        switch section {
        case .appearance:
            AppearancePage(manager: manager, preferences: preferences, model: appearanceModel)
        case .servers:
            ServersPage(manager: manager, detailTitle: $detailTitle)
        case .templates:
            TemplatesPage(manager: manager)
        case .providers:
            ProvidersPage(manager: manager)
        case .storage:
            StoragePage(
                services: services,
                preferences: preferences,
                manager: manager,
                recentWorkdirs: services.recentWorkdirs,
                detailTitle: $detailTitle
            )
        case .statistics:
            StatisticsPage(manager: manager)
        case .extensions:
            ExtensionsPage(
                manager: manager,
                detailTitle: $detailTitle,
                agentsDrafts: agentsDraftsBinding(for: manager.activeServer?.id)
            )
            .id(manager.activeServer?.id)
        case .about:
            AboutPage(manager: manager)
        }
    }

    private func agentsDraftsBinding(for serverID: UUID?) -> Binding<[String: String]> {
        Binding(
            get: {
                guard let serverID else { return [:] }
                return agentsMDDrafts.drafts(for: serverID)
            },
            set: { drafts in
                guard let serverID else { return }
                agentsMDDrafts.setDrafts(drafts, for: serverID)
            }
        )
    }

    private func requestDismiss() {
        if agentsMDDrafts.hasUnsavedChanges {
            confirmingDiscardAndClose = true
        } else {
            dismiss()
        }
    }
}
