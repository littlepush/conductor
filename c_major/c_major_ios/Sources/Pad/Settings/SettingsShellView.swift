import SwiftUI
import UIKit

enum SettingsLayoutMetrics {
    static let sidebarWidth: CGFloat = 224
    static let contentInset: CGFloat = 32
    static let contentWidth: CGFloat = 882
    static let sectionTopInset: CGFloat = 32
    static let categoryRowHeight: CGFloat = 46
    static let categorySurfaceHeight: CGFloat = 39.5
    // The 1194 pt settings boards use these shared sidebar text measurements.
    static let categoryFontSize: CGFloat = 13
    static let selectedCategoryFontSize: CGFloat = 13
    static let categoryContentOffset = CGSize(width: 1, height: -1)
    static let serverNameFontSize: CGFloat = 13
    static let secondaryActionSurfaceHeight: CGFloat = 34
    static let statisticsWidth: CGFloat = 872
    static let statisticsCardHeight: CGFloat = 102

    static let identityMarkSize: CGFloat = 78
    static let identityMarkTextSpacing: CGFloat = 22
    static let identityTitleSubtitleSpacing: CGFloat = 5
    static let detailSectionSpacing: CGFloat = 20
    static let keyValueRowVerticalPadding: CGFloat = 13
    static let detailContentWidth: CGFloat = 836
    static let detailFootnoteWidth: CGFloat = 697
    static let detailIdentityTopInset: CGFloat = 19
    static let detailPrimarySectionSpacing: CGFloat = 72
    static let detailFootnoteTopSpacing: CGFloat = 63
    static let detailFootnoteLineSpacing: CGFloat = 9
}

enum SettingsAdaptiveMetrics {
    static func sidebarWidth(dynamicTypeSize: DynamicTypeSize) -> CGFloat {
        dynamicTypeSize.isAccessibilitySize ? 320 : SettingsLayoutMetrics.sidebarWidth
    }

    static func categorySurfaceHeight(dynamicTypeSize: DynamicTypeSize) -> CGFloat {
        max(
            SettingsLayoutMetrics.categorySurfaceHeight,
            SettingsLayoutMetrics.categoryFontSize * dynamicTypeSize.settingsScale + 20
        )
    }

    static func categoryRowHeight(dynamicTypeSize: DynamicTypeSize) -> CGFloat {
        max(
            SettingsLayoutMetrics.categoryRowHeight,
            categorySurfaceHeight(dynamicTypeSize: dynamicTypeSize) + 6
        )
    }

    static func actionSurfaceHeight(dynamicTypeSize: DynamicTypeSize) -> CGFloat {
        max(
            SettingsLayoutMetrics.secondaryActionSurfaceHeight,
            13 * dynamicTypeSize.settingsScale + 20
        )
    }

    static func headerHeight(dynamicTypeSize: DynamicTypeSize) -> CGFloat {
        let breadcrumbHeight = SettingsTextStyle.breadcrumb
            .font(dynamicTypeSize: dynamicTypeSize)
            .lineHeight
        let titleHeight = SettingsTextStyle.pageTitle
            .font(dynamicTypeSize: dynamicTypeSize)
            .lineHeight
        let requiredHeight = 10 + breadcrumbHeight + 12 + titleHeight
        return ceil(max(64, requiredHeight))
    }
}

enum SettingsTextStyle: Equatable {
    case navigationTitle
    case brand
    case category
    case selectedCategory
    case action
    case breadcrumb
    case pageTitle
    case identityTitle
    case detailBody
    case detailSectionTitle
    case keyValueLabel
    case keyValueValue
    case detailFootnote

    fileprivate var name: String {
        switch self {
        case .brand, .breadcrumb, .identityTitle, .detailBody, .detailFootnote:
            "Inter-Regular"
        case .navigationTitle, .category, .selectedCategory, .action,
             .pageTitle, .detailSectionTitle, .keyValueLabel:
            "Inter-Medium"
        case .keyValueValue:
            "JetBrainsMono-Regular"
        }
    }

    fileprivate var fallbackWeight: UIFont.Weight {
        switch self {
        case .brand, .breadcrumb, .identityTitle, .detailBody, .detailFootnote,
             .keyValueValue:
            .regular
        case .navigationTitle, .category, .selectedCategory, .action,
             .pageTitle, .detailSectionTitle, .keyValueLabel:
            .medium
        }
    }

    fileprivate var size: CGFloat {
        switch self {
        case .navigationTitle: 17
        case .brand: 19
        case .category: SettingsLayoutMetrics.categoryFontSize
        case .selectedCategory: SettingsLayoutMetrics.selectedCategoryFontSize
        case .action: 13
        case .breadcrumb: 11
        case .pageTitle: 21
        case .identityTitle: 19
        case .detailBody: 13
        case .detailSectionTitle: 12.5
        case .keyValueLabel: 13
        case .keyValueValue: 10.5
        case .detailFootnote: 12
        }
    }

    fileprivate func font(dynamicTypeSize: DynamicTypeSize) -> UIFont {
        let scaledSize = size * dynamicTypeSize.settingsScale
        if let font = UIFont(name: name, size: scaledSize) {
            return font
        }
        if self == .keyValueValue {
            return UIFont.monospacedSystemFont(ofSize: scaledSize, weight: fallbackWeight)
        }
        return UIFont.systemFont(ofSize: scaledSize, weight: fallbackWeight)
    }
}

private struct SettingsTextStyleModifier: ViewModifier {
    let style: SettingsTextStyle

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    func body(content: Content) -> some View {
        content.font(Font(style.font(dynamicTypeSize: dynamicTypeSize)))
    }
}

extension View {
    func settingsTextStyle(_ style: SettingsTextStyle) -> some View {
        modifier(SettingsTextStyleModifier(style: style))
    }
}

extension DynamicTypeSize {
    var settingsScale: CGFloat {
        switch self {
        case .xSmall: 0.84
        case .small: 0.92
        case .medium: 1
        case .large: 1.08
        case .xLarge: 1.18
        case .xxLarge: 1.30
        case .xxxLarge: 1.44
        case .accessibility1: 1.60
        case .accessibility2: 1.78
        case .accessibility3: 1.98
        case .accessibility4: 2.20
        case .accessibility5: 2.44
        @unknown default: 1
        }
    }
}

struct SettingsServerFooterText: View {
    let name: String
    let status: SettingsServerConnectionStatus

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(name)
                .font(.custom("Inter-Medium", size: SettingsLayoutMetrics.serverNameFontSize))
                .foregroundStyle(palette.color(.primaryText))
                .fixedSize(horizontal: false, vertical: true)
            Text(status.label)
                .font(.custom("Inter-Regular", size: 12))
                .foregroundStyle(palette.color(status.colorRole))
                .offset(y: 4)
        }
    }
}

enum SettingsServerConnectionStatus: Equatable {
    case checking
    case connected
    case disconnected

    var label: String {
        switch self {
        case .checking: "Checking"
        case .connected: "Connected"
        case .disconnected: "Not connected"
        }
    }

    var colorRole: CampusColorRole {
        switch self {
        case .checking: .waiting
        case .connected: .success
        case .disconnected: .secondaryText
        }
    }
}

struct SettingsServerHealthTarget: Hashable {
    let id: UUID
    let baseURL: String

    init(_ server: ServerConnection) {
        id = server.id
        baseURL = server.baseURL
    }
}

/// Checks the selected server with the same health endpoint and interval as
/// the desktop settings page. Selecting a saved record does not imply that
/// its server is reachable.
@MainActor
final class SettingsActiveServerHealthModel: ObservableObject {
    @Published private(set) var status: SettingsServerConnectionStatus = .disconnected

    private let session: URLSession

    init(session: URLSession = .shared) {
        self.session = session
    }

    func monitor(server: ServerConnection?) async {
        guard let server else {
            status = .disconnected
            return
        }
        if SettingsVisualFixture.isEnabled {
            status = .connected
            return
        }
        status = .checking
        while !Task.isCancelled {
            await refresh(server: server)
            do {
                try await Task.sleep(for: .seconds(15))
            } catch {
                return
            }
        }
    }

    func refresh(server: ServerConnection) async {
        guard let base = URL(string: server.baseURL) else {
            status = .disconnected
            return
        }
        let client = PodiumClient(
            baseURL: base,
            auth: PodiumCredential(authKind: .none),
            timeout: 5,
            session: session
        )
        do {
            let _: HealthResponse = try await client.get("/api/health")
            guard !Task.isCancelled else { return }
            status = .connected
        } catch {
            guard !Task.isCancelled else { return }
            status = .disconnected
        }
    }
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
    private struct LayoutVariant {
        let brandOffset: CGSize
        let categoryOffset: CGSize
        let serverFooterOffset: CGSize
        let headerSpacing: CGFloat

        static let standard = LayoutVariant(
            brandOffset: .zero,
            categoryOffset: .zero,
            serverFooterOffset: .zero,
            headerSpacing: 12
        )

        static let extensions = LayoutVariant(
            brandOffset: CGSize(width: 0, height: -1),
            categoryOffset: CGSize(width: 1, height: 1),
            serverFooterOffset: CGSize(width: -2, height: -1),
            headerSpacing: 13
        )
    }

    @ObservedObject var manager: ConnectionManager
    let services: AppServices
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var appearanceModel: AppearanceModel
    /// Settings covers the whole screen, so it paints its chrome with the
    /// same palette as the shell and re-injects it for its pages.
    let palette: SkinPalette
    @Environment(\.dismiss) private var dismiss
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// Sidebar order and icons follow the finalized boards (settings/01).
    /// No Appearance or Storage section: the iPad manages skins through
    /// its own quick switcher (independent skin system), and clearing web
    /// localStorage has no native equivalent.
    enum Section: String, CaseIterable, Identifiable, Hashable {
        case servers
        case templates
        case providers
        case extensions
        case statistics
        case about

        var id: String { rawValue }

        var title: String {
            switch self {
            case .servers: return "Servers"
            case .templates: return "Templates"
            case .providers: return "Providers"
            case .extensions: return "Extensions"
            case .statistics: return "Statistics"
            case .about: return "About"
            }
        }

        var assetName: String {
            switch self {
            case .servers: return "SettingsServersIcon"
            case .templates: return "SettingsTemplatesIcon"
            case .providers: return "SettingsProvidersIcon"
            case .extensions: return "SettingsExtensionsIcon"
            case .statistics: return "SettingsStatisticsIcon"
            case .about: return "SettingsAboutIcon"
            }
        }

        var managesOwnScrolling: Bool {
            switch self {
            case .statistics, .about:
                true
            case .servers, .templates, .providers, .extensions:
                false
            }
        }
    }

    @Binding var section: Section
    @State private var compactPath: [Section] = []
    @State private var detailTitle: String?
    @State private var agentsMDDrafts = AgentsMDDraftCollection()
    @State private var confirmingDiscardAndClose = false
    @StateObject private var activeServerHealth = SettingsActiveServerHealthModel()

    private var layoutVariant: LayoutVariant {
        section == .extensions ? .extensions : .standard
    }

    private var activeServerHealthTarget: SettingsServerHealthTarget? {
        manager.activeServer.map(SettingsServerHealthTarget.init)
    }

    init(
        manager: ConnectionManager,
        services: AppServices,
        preferences: PadPreferencesStore,
        appearanceModel: AppearanceModel,
        palette: SkinPalette,
        section: Binding<Section>,
        opensCompactDetailInitially: Bool = false
    ) {
        self.manager = manager
        self.services = services
        self.preferences = preferences
        self.appearanceModel = appearanceModel
        self.palette = palette
        _section = section
        _compactPath = State(
            initialValue: opensCompactDetailInitially ? [section.wrappedValue] : []
        )
    }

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
        .task(id: activeServerHealthTarget) {
            await activeServerHealth.monitor(server: manager.activeServer)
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
                Button(action: requestDismiss) {
                    DesignIcon("SettingsCloseIcon", size: 16)
                        .foregroundStyle(palette.color(.choiceText))
                        .frame(
                            width: CampusControlMetrics.touchTarget,
                            height: CampusControlMetrics.touchTarget
                        )
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Close Settings")
            }
            .padding(.horizontal, 20)
            .padding(.top, 16)
            .padding(.bottom, 12)
            ScrollView {
                LazyVStack(spacing: 0) {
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
        }
        .background {
            CampusNavigationBackground(palette: palette)
                .ignoresSafeArea()
        }
        .navigationBarHidden(true)
    }

    private func compactDetail(for candidate: Section) -> some View {
        Group {
            if candidate.managesOwnScrolling {
                compactSectionContent(for: candidate, fillsAvailableHeight: true)
            } else {
                ScrollView {
                    compactSectionContent(for: candidate)
                }
                .scrollIndicators(.hidden)
            }
        }
        .background(palette.color(.bgBase))
        .navigationTitle(detailTitle ?? candidate.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    requestDismiss()
                } label: {
                    DesignIcon("SettingsCloseIcon", size: 16)
                }
                .accessibilityLabel("Close Settings")
            }
        }
    }

    private func compactSectionContent(
        for candidate: Section,
        fillsAvailableHeight: Bool = false
    ) -> some View {
        sectionContent(for: candidate)
            .frame(
                maxWidth: .infinity,
                maxHeight: fillsAvailableHeight ? .infinity : nil,
                alignment: .top
            )
            .padding(.horizontal, 20)
            .padding(.bottom, 20)
    }

    // MARK: - Sidebar

    private var navigation: some View {
        VStack(alignment: .leading, spacing: 0) {
            brand
                .padding(.leading, 15)
                .padding(.trailing, 20)
                .padding(.top, 6)
            Text("Settings")
                .settingsTextStyle(.navigationTitle)
                .foregroundStyle(palette.color(.textPrimary))
                .offset(y: 1)
                .padding(.horizontal, 20)
                .padding(.top, 32)
                .padding(.bottom, 23)
            ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(Section.allCases) { candidate in
                        row(candidate)
                    }
                }
                .padding(.horizontal, 12)
            }
            .scrollIndicators(.hidden)
            Spacer()
            serverFooter
        }
        .frame(width: SettingsAdaptiveMetrics.sidebarWidth(dynamicTypeSize: dynamicTypeSize))
        .background {
            CampusNavigationBackground(palette: palette)
                .ignoresSafeArea()
        }
    }

    private var brand: some View {
        HStack(spacing: 10) {
            Image("SettingsConductorMark")
                .renderingMode(.original)
                .resizable()
                .scaledToFit()
                .frame(width: 33, height: 33)
                .accessibilityHidden(true)
            Text("Conductor")
                .settingsTextStyle(.brand)
                .foregroundStyle(palette.color(.identityText))
                .offset(y: -3)
        }
        .offset(
            x: layoutVariant.brandOffset.width,
            y: -1 + layoutVariant.brandOffset.height
        )
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Conductor")
    }

    private func row(_ candidate: Section) -> some View {
        let selected = section == candidate
        return Button {
            section = candidate
        } label: {
            rowLabel(candidate, selected: selected)
        }
        .buttonStyle(.plain)
        .frame(
            minHeight: SettingsAdaptiveMetrics.categoryRowHeight(
                dynamicTypeSize: dynamicTypeSize
            )
        )
    }

    private func rowLabel(_ candidate: Section, selected: Bool) -> some View {
        HStack(spacing: 6) {
            DesignIcon(candidate.assetName, size: 15)
                .foregroundStyle(palette.color(.settingsContentIcon))
                .frame(width: 18)
                .offset(x: -2)
            Text(candidate.title)
                .settingsTextStyle(selected ? .selectedCategory : .category)
                .foregroundStyle(palette.color(.textPrimary))
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            DesignIcon("SettingsChevronIcon", size: 10)
                .foregroundStyle(palette.color(.settingsNavigationChevron))
                .offset(x: 1)
        }
        .offset(
            x: SettingsLayoutMetrics.categoryContentOffset.width
                + layoutVariant.categoryOffset.width,
            y: 1 + SettingsLayoutMetrics.categoryContentOffset.height
                + layoutVariant.categoryOffset.height
        )
        .padding(.leading, 4)
        .padding(.trailing, 8)
        .frame(
            minHeight: SettingsAdaptiveMetrics.categorySurfaceHeight(
                dynamicTypeSize: dynamicTypeSize
            )
        )
        .background(
            RoundedRectangle(
                cornerRadius: 8,
                style: candidate == .extensions ? .circular : .continuous
            )
                .fill(selected ? palette.color(.selectedBackground) : Color.clear)
        )
        .contentShape(Rectangle())
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var serverFooter: some View {
        let activeServer = manager.activeServer
        return HStack(spacing: 8) {
            DesignIcon("SettingsServerIcon", size: 16)
                .foregroundStyle(palette.color(.settingsContentIcon))
                .frame(width: 18)
                .offset(x: -2, y: -1)
            SettingsServerFooterText(
                name: activeServer?.displayName ?? "No server",
                status: activeServerHealth.status
            )
            Spacer()
        }
        .padding(.horizontal, 19)
        .padding(.bottom, 18)
        .offset(
            x: layoutVariant.serverFooterOffset.width,
            y: -3 + layoutVariant.serverFooterOffset.height
        )
        .accessibilityElement(children: .combine)
    }

    // MARK: - Content

    private func content(for section: Section) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ZStack(alignment: .topLeading) {
                VStack(alignment: .leading, spacing: layoutVariant.headerSpacing) {
                    Text(detailTitle == nil ? "Settings" : "Settings / \(section.title)")
                        .settingsTextStyle(.breadcrumb)
                        .foregroundStyle(palette.color(.textSecondary))
                    Text(detailTitle ?? section.title)
                        .settingsTextStyle(.pageTitle)
                        .foregroundStyle(palette.color(.textPrimary))
                }
                .padding(.leading, SettingsLayoutMetrics.contentInset)
                .padding(.top, 9)
                HStack {
                    Spacer()
                    Button {
                        requestDismiss()
                    } label: {
                        DesignIcon("SettingsCloseIcon", size: 16)
                            .foregroundStyle(palette.color(.choiceText))
                            .frame(width: CampusControlMetrics.touchTarget, height: CampusControlMetrics.touchTarget)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Close Settings")
                }
                .padding(.trailing, 16)
                .padding(.top, 3)
            }
            .frame(
                height: SettingsAdaptiveMetrics.headerHeight(
                    dynamicTypeSize: dynamicTypeSize
                )
            )
            Group {
                if section.managesOwnScrolling {
                    wideSectionContent(for: section, fillsAvailableHeight: true)
                } else {
                    ScrollView {
                        wideSectionContent(for: section)
                    }
                    .scrollIndicators(.hidden)
                }
            }
        }
    }

    private func wideSectionContent(
        for section: Section,
        fillsAvailableHeight: Bool = false
    ) -> some View {
        sectionContent(for: section)
            .frame(
                maxWidth: SettingsLayoutMetrics.contentWidth,
                maxHeight: fillsAvailableHeight ? .infinity : nil,
                alignment: .topLeading
            )
            .padding(.top, sectionTopInset(for: section))
            .padding(.horizontal, SettingsLayoutMetrics.contentInset)
            .padding(.bottom, 24)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func sectionTopInset(for section: Section) -> CGFloat {
        switch section {
        case .statistics:
            0
        default:
            SettingsLayoutMetrics.sectionTopInset
        }
    }

    @ViewBuilder
    private func sectionContent(for section: Section) -> some View {
        switch section {
        case .servers:
            ServersPage(manager: manager, detailTitle: $detailTitle)
        case .templates:
            TemplatesPage(manager: manager)
        case .providers:
            ProvidersPage(manager: manager)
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
