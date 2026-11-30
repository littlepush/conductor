import SwiftUI

/// iPhone page container (design §5 `PhoneNavigation`). The session home is
/// the root; the new-session page and the message console push onto this
/// stack. Listens for the created-session notification so a first send from
/// the blank draft hands over to the new session's console.
///
/// `initialSessionID` seeds the console with a session selected elsewhere —
/// the iPad shell hands its open session over when the window narrows, so
/// the iPhone structure reopens the same session instead of the home list
/// (design §3.3). `onConsoleSessionChange` reports every selection change
/// back, so the Pad shell keeps following the session while the window is
/// narrow and reopens the right one when it widens again.
struct PhoneRootView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    /// The custom-skin list: shared with the shell and the Appearance
    /// settings page so the phone resolves a custom skin selected on the
    /// iPad for the same server.
    @ObservedObject private var appearanceModel: AppearanceModel
    @ObservedObject private var preferences: PadPreferencesStore
    @State private var consoleSessionID: String?
    @State private var showingSettings = false
    private let compactPadSettingsAction: (() -> Void)?
    private let readingPositionForSession: ((String) -> TimelineReadingPosition?)?
    private let onReadingPositionChanged: ((String, TimelineReadingPosition) -> Void)?
    private let onConsoleSessionChange: ((String?) -> Void)?

    init(
        services: AppServices,
        initialSessionID: String? = nil,
        compactPadSettingsAction: (() -> Void)? = nil,
        readingPositionForSession: ((String) -> TimelineReadingPosition?)? = nil,
        onReadingPositionChanged: ((String, TimelineReadingPosition) -> Void)? = nil,
        onConsoleSessionChange: ((String?) -> Void)? = nil
    ) {
        _manager = ObservedObject(wrappedValue: services.manager)
        _appearanceModel = ObservedObject(wrappedValue: services.appearanceModel)
        _preferences = ObservedObject(wrappedValue: services.padPreferences)
        _consoleSessionID = State(initialValue: initialSessionID)
        self.compactPadSettingsAction = compactPadSettingsAction
        self.readingPositionForSession = readingPositionForSession
        self.onReadingPositionChanged = onReadingPositionChanged
        self.onConsoleSessionChange = onConsoleSessionChange
    }

    /// First connection uses the Campus board's light appearance. After a
    /// server is saved, the whole phone uses that server's stored palette.
    private var palette: SkinPalette {
        if SettingsVisualFixture.usesCampusNightData {
            return SkinPalette(.graphite)
        }
        if manager.servers.isEmpty || SettingsVisualFixture.isEnabled {
            return SkinPalette(.silver)
        }
        return preferences.palette(
            for: manager.activeServer?.id,
            customSkins: appearanceModel.skins
        )
    }

    var body: some View {
        let settingsAction = compactPadSettingsAction ?? { showingSettings = true }
        NavigationStack {
            RootView(
                manager: manager,
                conductor: services.conductor,
                onOpenSession: { sessionID in
                    // Row taps push through the session home's own destination;
                    // only the container sync happens here (setting this view's
                    // consoleSessionID too would push a second console).
                    onConsoleSessionChange?(sessionID)
                },
                compactPadSettingsAction: settingsAction,
                readingPositionForSession: readingPositionForSession,
                onReadingPositionChanged: onReadingPositionChanged
            )
            .navigationDestination(isPresented: Binding(
                get: { consoleSessionID != nil },
                set: { if !$0 { consoleSessionID = nil } }
            )) {
                if let sessionID = consoleSessionID, let server = manager.activeServer {
                    SessionConsoleView(
                        server: server,
                        credential: manager.credential(for: server),
                        sessionID: sessionID,
                        draftStore: services.draftStore,
                        uploader: services.uploader,
                        savedReadingPosition: readingPositionForSession?(sessionID),
                        onReadingPositionChanged: { position in
                            onReadingPositionChanged?(sessionID, position)
                        },
                        compactPadSettingsAction: settingsAction
                    )
                }
            }
        }
        // The palette governs the whole phone surface (design §4.1): the
        // shared views read it from the environment, and the matching
        // scheme keeps system-adaptive content readable on it.
        .environment(\.skinPalette, palette)
        .preferredColorScheme(palette.preferredColorScheme)
        .tint(palette.color(.accent))
        .sheet(isPresented: $showingSettings) {
            NavigationStack {
                PhoneSettingsView(
                    manager: manager,
                    conductor: services.conductor,
                    appearanceModel: appearanceModel,
                    preferences: preferences
                )
            }
            .environment(\.skinPalette, palette)
            .preferredColorScheme(palette.preferredColorScheme)
            .tint(palette.color(.accent))
        }
        .onChange(of: consoleSessionID) { sessionID in
            onConsoleSessionChange?(sessionID)
        }
        .onChange(of: manager.activeServer?.id) { _ in
            // Sessions belong to their server: while narrow, a server
            // switch must close the pushed console — its view pairs the
            // session with `manager.activeServer`, which is now a different
            // server.
            consoleSessionID = nil
        }
        .onReceive(NotificationCenter.default.publisher(for: .openCreatedSession)) { notification in
            guard let sessionID = notification.userInfo?["sessionID"] as? String else { return }
            consoleSessionID = sessionID
        }
    }
}

/// Settings on iPhone use a system navigation stack. Server selection and
/// account sign-in stay reachable from the same place as on iPad.
private struct PhoneSettingsView: View {
    @ObservedObject var manager: ConnectionManager
    @ObservedObject var conductor: ConductorAccountStore
    @ObservedObject var appearanceModel: AppearanceModel
    @ObservedObject var preferences: PadPreferencesStore
    @Environment(\.dismiss) private var dismiss
    @Environment(\.skinPalette) private var palette

    private var appearanceName: String {
        guard let server = manager.activeServer else {
            return AppearanceChoice.defaultValue.displayName
        }
        let choice = preferences.appearance(for: server.id)
        if choice == .custom,
           let skinID = preferences.skinID(for: server.id),
           let skin = appearanceModel.skins.first(where: { $0.id == skinID }) {
            return skin.name
        }
        return choice.displayName
    }

    var body: some View {
        List {
            Section("Appearance") {
                NavigationLink {
                    PhoneAppearanceSettingsView(
                        manager: manager,
                        appearanceModel: appearanceModel,
                        preferences: preferences
                    )
                } label: {
                    HStack {
                        Label("Appearance", systemImage: "paintpalette")
                        Spacer()
                        Text(appearanceName)
                            .foregroundStyle(.secondary)
                    }
                }
                .listRowBackground(palette.color(.controlBackground))
            }

            Section("Insights") {
                NavigationLink {
                    PhoneStatisticsSettingsView(manager: manager)
                } label: {
                    Label("Statistics", systemImage: "chart.bar")
                }
                .listRowBackground(palette.color(.controlBackground))
                NavigationLink {
                    PhoneAboutSettingsView(manager: manager)
                } label: {
                    Label("About", systemImage: "info.circle")
                }
                .listRowBackground(palette.color(.controlBackground))
            }

            Section {
                NavigationLink {
                    ConnectionListView(
                        manager: manager,
                        conductor: conductor,
                        showsDoneButton: false,
                        usesSettingsSignIn: true
                    )
                } label: {
                    Label("Servers", systemImage: "server.rack")
                }
                .listRowBackground(palette.color(.controlBackground))
            } header: {
                Text("Connections")
            } footer: {
                Text(manager.activeServer.map { "Current server: \($0.displayName)" } ?? "No server selected")
            }

            Section("Account") {
                NavigationLink {
                    ConductorFlowView(
                        account: conductor,
                        manager: manager,
                        usesSettingsSignIn: true
                    )
                } label: {
                    Label(
                        conductor.needsSignIn ? "Sign in to Conductor" : "Conductor account",
                        systemImage: "person.crop.circle"
                    )
                }
                .listRowBackground(palette.color(.controlBackground))
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .foregroundStyle(palette.color(.primaryText))
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("Settings")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Close", systemImage: "xmark") { dismiss() }
                    .labelStyle(.iconOnly)
            }
        }
    }
}
