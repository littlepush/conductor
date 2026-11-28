import SwiftUI

/// iPad page container (design §5 `PadNavigation`). Two structures share
/// one selected-session state:
/// - regular width (or a window wide enough for three columns): the S2
///   three-column shell;
/// - narrow windows (Split View slide-over, small Stage Manager windows):
///   the iPhone navigation structure — the design forbids squeezing the
///   message text. Returning to a regular width reopens the same session.
struct PadRootView: View {
    @EnvironmentObject private var services: AppServices
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass
    @ObservedObject var manager: ConnectionManager
    @ObservedObject private var appearanceModel: AppearanceModel
    @ObservedObject private var preferences: PadPreferencesStore

    /// The console session to show in the shell's center column; kept here
    /// so a narrow window that returns to regular width restores the same
    /// session (design §3.3).
    @State private var consoleSessionID: String?

    /// The shell's detail state, owned here instead of inside the shell so
    /// the width switch (which replaces the shell view) does not drop it:

    /// terminal panel and the live console pair survive the round trip.

    /// to another session never shows session A's file over session B.
    @State private var fileDrawerTargets: [String: PadFileDrawerTarget] = [:]
    @State private var showingTerminalPanel = false
    @State private var showingSettings = false
    @State private var settingsSection: SettingsShellView.Section = .servers
    @State private var inspectorSelection = PadInspectorSelection()
    @StateObject private var consoleHolder = PadConsoleHolder()
    private let usesFixedSettingsAppearance: Bool

    init(services: AppServices) {
        let fixedSection = Self.fixedSettingsSection(
            arguments: ProcessInfo.processInfo.arguments
        )
        usesFixedSettingsAppearance = fixedSection != nil || SettingsVisualFixture.isEnabled
        _manager = ObservedObject(wrappedValue: services.manager)
        _appearanceModel = ObservedObject(wrappedValue: services.appearanceModel)
        _preferences = ObservedObject(wrappedValue: services.padPreferences)
        _showingSettings = State(initialValue: fixedSection != nil)
        _settingsSection = State(initialValue: fixedSection ?? .servers)
    }

    private var rootPalette: SkinPalette {
        if usesFixedSettingsAppearance || manager.servers.isEmpty {
            return SkinPalette(.silver)
        }
        return preferences.palette(
            for: manager.activeServer?.id,
            customSkins: appearanceModel.skins
        )
    }

    var body: some View {
        GeometryReader { proxy in
            let width = proxy.size.width
            Group {
                if manager.servers.isEmpty {
                    // The shared page chooses the regular iPad brand-and-form
                    // layout or its narrow single-column form from this full
                    // window width.
                    NavigationStack {
                        ConnectionFormView(
                            mode: .firstLaunch,
                            manager: manager,
                            conductor: services.conductor
                        )
                    }
                } else if useShell(width: width) {
                    PadShellView(
                        manager: manager,
                        appearanceModel: appearanceModel,
                        preferences: preferences,
                        consoleHolder: consoleHolder,
                        shellWidth: width,
                        selectedSessionID: consoleSessionID,
                        onSelectSession: { sessionID in
                            consoleSessionID = sessionID
                        },
                        onOpenSettings: { showingSettings = true },
                        fileDrawerTargets: $fileDrawerTargets,
                        showingTerminalPanel: $showingTerminalPanel,
                        inspectorSelection: $inspectorSelection
                    )
                } else {
                    // Narrow window: the iPhone navigation structure takes
                    // over with the session the shell had open (design §3.3
                    // — the switch never drops the user back to the home
                    // list). Selections made while narrow report back, so
                    // widening reopens the session the user ended up in.
                    PhoneRootView(
                        services: services,
                        initialSessionID: consoleSessionID,
                        compactPadSettingsAction: { showingSettings = true },
                        readingPositionForSession: { sessionID in
                            consoleHolder.readingPosition(for: sessionID)
                        },
                        onReadingPositionChanged: { sessionID, position in
                            consoleHolder.storeReadingPosition(position, for: sessionID)
                        },
                        onConsoleSessionChange: { sessionID in
                            consoleSessionID = sessionID
                        }
                    )
                }
            }
        }
        // The first-connection board uses Campus. Once a server exists,
        // every page follows its stored appearance.
        .environment(\.skinPalette, rootPalette)
        .preferredColorScheme(rootPalette.preferredColorScheme)
        .tint(rootPalette.color(.accent))
        .environmentObject(services)
        .fullScreenCover(isPresented: $showingSettings) {
            SettingsShellView(
                manager: manager,
                services: services,
                preferences: preferences,
                appearanceModel: appearanceModel,
                palette: usesFixedSettingsAppearance
                    ? SkinPalette(.silver)
                    : preferences.palette(
                        for: manager.activeServer?.id,
                        customSkins: appearanceModel.skins
                    ),
                section: $settingsSection,
                opensCompactDetailInitially: usesFixedSettingsAppearance
            )
        }
        .onReceive(NotificationCenter.default.publisher(for: .openCreatedSession)) { notification in
            guard let sessionID = notification.userInfo?["sessionID"] as? String else { return }
            consoleSessionID = sessionID
        }
        .onChange(of: manager.activeServer?.id) { _ in
            // A server switch invalidates the session-scoped state no matter
            // which container is on screen: the shell's own handler covers
            // only the wide case, so the container clears the selection and
            // the drawer entries here — the narrow iPhone structure reads
            // the same selection when it reappears.
            consoleSessionID = nil
            fileDrawerTargets.removeAll()
        }
    }

    /// The narrow-window policy (design §3.3): a compact horizontal size
    /// class (Split View slide-over) or a width under the three-column
    /// minimum falls back to the iPhone navigation structure.
    private func useShell(width: CGFloat) -> Bool {
        PadShellMetrics.prefersThreeColumns(
            totalWidth: width,
            horizontalSizeClassIsCompact: horizontalSizeClass == .compact
        )
    }

    static func fixedSettingsSection(
        arguments: [String]
    ) -> SettingsShellView.Section? {
        if arguments.contains("--fixed-settings-about") {
            return .about
        }
        guard
            let optionIndex = arguments.firstIndex(of: "--fixed-settings-section"),
            arguments.indices.contains(optionIndex + 1)
        else {
            return nil
        }
        return SettingsShellView.Section(rawValue: arguments[optionIndex + 1])
    }
}
