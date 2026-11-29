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
}

enum SettingsTextStyle: Equatable {
    case navigationTitle
    case brand
    case category
    case selectedCategory
    case action
    case identityTitle
    case detailBody
    case detailSectionTitle
    case keyValueLabel
    case keyValueValue
    case detailFootnote

    fileprivate var name: String {
        switch self {
        case .brand, .identityTitle, .detailBody, .detailFootnote:
            "Inter-Regular"
        case .navigationTitle, .category, .selectedCategory, .action,
             .detailSectionTitle, .keyValueLabel:
            "Inter-Medium"
        case .keyValueValue:
            "JetBrainsMono-Regular"
        }
    }

    fileprivate var fallbackWeight: UIFont.Weight {
        switch self {
        case .brand, .identityTitle, .detailBody, .detailFootnote,
             .keyValueValue:
            .regular
        case .navigationTitle, .category, .selectedCategory, .action,
             .detailSectionTitle, .keyValueLabel:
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
/// full-screen page. Regular width shows a system sidebar list beside the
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

        var systemName: String {
            switch self {
            case .servers: "server.rack"
            case .templates: "rectangle.stack"
            case .providers: "cpu"
            case .extensions: "square.3.layers.3d"
            case .statistics: "waveform.path.ecg"
            case .about: "questionmark.bubble"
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
                        NavigationStack {
                            content(for: section)
                                .navigationTitle(detailTitle ?? section.title)
                                .navigationBarTitleDisplayMode(.large)
                                .toolbar { closeToolbar }
                        }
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
        List {
            ForEach(Section.allCases) { candidate in
                NavigationLink(value: candidate) {
                    Label(candidate.title, systemImage: candidate.systemName)
                }
            }
        }
        .listStyle(.insetGrouped)
        .safeAreaInset(edge: .bottom) {
            serverFooter
        }
        .navigationTitle("Settings")
        .navigationBarTitleDisplayMode(.large)
        .toolbar { closeToolbar }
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
        .toolbar { closeToolbar }
    }

    @ToolbarContentBuilder
    private var closeToolbar: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            Button(action: requestDismiss) {
                Image(systemName: "xmark")
            }
            .accessibilityLabel("Close Settings")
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
        NavigationStack {
            List {
                ForEach(Section.allCases) { candidate in
                    Button {
                        section = candidate
                    } label: {
                        Label(candidate.title, systemImage: candidate.systemName)
                    }
                    .listRowBackground(
                        section == candidate ? palette.color(.selectedBackground) : Color.clear
                    )
                }
            }
            .listStyle(.sidebar)
            .safeAreaInset(edge: .bottom) {
                serverFooter
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.large)
        }
        .frame(width: SettingsAdaptiveMetrics.sidebarWidth(dynamicTypeSize: dynamicTypeSize))
    }

    private var serverFooter: some View {
        let activeServer = manager.activeServer
        return HStack(spacing: 8) {
            Image(systemName: "server.rack")
                .frame(width: 18)
            SettingsServerFooterText(
                name: activeServer?.displayName ?? "No server",
                status: activeServerHealth.status
            )
            Spacer()
        }
        .padding(.horizontal, 19)
        .padding(.bottom, 18)
        .accessibilityElement(children: .combine)
    }

    // MARK: - Content

    private func content(for section: Section) -> some View {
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
