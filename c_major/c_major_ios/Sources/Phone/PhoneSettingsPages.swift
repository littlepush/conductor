import SwiftUI

/// Rows that choose a value show a checkmark. Only the Settings rows that
/// push one of these pages use the system disclosure indicator.
struct PhoneAppearanceSettingsView: View {
    @ObservedObject var manager: ConnectionManager
    @ObservedObject var appearanceModel: AppearanceModel
    @ObservedObject var preferences: PadPreferencesStore
    @Environment(\.skinPalette) private var palette

    private var selectedChoice: AppearanceChoice {
        manager.activeServer.map { preferences.appearance(for: $0.id) }
            ?? AppearanceChoice.defaultValue
    }

    var body: some View {
        List {
            if manager.activeServer == nil {
                ContentUnavailableView(
                    "No server selected",
                    systemImage: "server.rack",
                    description: Text("Choose a server before changing its appearance.")
                )
            } else {
                Section("Built-in") {
                    ForEach(AppearanceChoice.allCases.filter { $0 != .custom }) { choice in
                        Button {
                            appearanceModel.selectBuiltIn(choice)
                        } label: {
                            selectionRow(choice.displayName, selected: selectedChoice == choice)
                        }
                        .listRowBackground(palette.color(.controlBackground))
                    }
                }
                if !appearanceModel.skins.isEmpty {
                    Section("Custom") {
                        ForEach(appearanceModel.skins) { skin in
                            Button {
                                appearanceModel.selectSkin(skin)
                            } label: {
                                selectionRow(
                                    skin.name,
                                    selected: selectedChoice == .custom
                                        && manager.activeServer.map {
                                            preferences.skinID(for: $0.id) == skin.id
                                        } == true
                                )
                            }
                            .listRowBackground(palette.color(.controlBackground))
                        }
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .foregroundStyle(palette.color(.primaryText))
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("Appearance")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
    }

    private func selectionRow(_ title: String, selected: Bool) -> some View {
        HStack {
            Text(title)
                .foregroundStyle(.primary)
            Spacer()
            if selected {
                DesignIcon("DesignSymbolCheckmark", size: 14)
                    .accessibilityHidden(true)
            }
        }
        .contentShape(Rectangle())
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

struct PhoneStatisticsSettingsView: View {
    private enum Period: Int, CaseIterable, Identifiable {
        case seven = 7
        case thirty = 30

        var id: Int { rawValue }
        var title: String { "\(rawValue) days" }
    }

    @ObservedObject var manager: ConnectionManager
    @Environment(\.skinPalette) private var palette
    @State private var period: Period = .seven
    @State private var stats: StatsResponse?
    @State private var error: String?

    var body: some View {
        List {
            if manager.activeServer == nil {
                ContentUnavailableView(
                    "No server selected",
                    systemImage: "server.rack",
                    description: Text("Choose a server to see its statistics.")
                )
            } else {
                Section {
                    CampusSegmentedControl(
                        options: Period.allCases,
                        title: { $0.title },
                        selection: $period
                    )
                }
                .listRowBackground(palette.color(.controlBackground))
                if let error {
                    Section {
                        Text(error).foregroundStyle(.secondary)
                    }
                    .listRowBackground(palette.color(.controlBackground))
                }
                if let stats {
                    Section("Activity") {
                        LabeledContent("Turns", value: stats.turns.count.formatted())
                        LabeledContent("Jobs", value: stats.jobs.count.formatted())
                        LabeledContent("Sessions", value: stats.sessions.total.formatted())
                        LabeledContent("Active sessions", value: stats.sessions.active.formatted())
                    }
                    .listRowBackground(palette.color(.controlBackground))
                    if stats.tokens.available {
                        Section("Tokens") {
                            LabeledContent("Total", value: stats.tokens.total.formatted())
                            LabeledContent("Input", value: stats.tokens.input.formatted())
                            LabeledContent("Output", value: stats.tokens.output.formatted())
                        }
                        .listRowBackground(palette.color(.controlBackground))
                    }
                    if !stats.providerShare.isEmpty {
                        Section("Providers") {
                            ForEach(stats.providerShare, id: \.provider) { share in
                                LabeledContent(share.provider, value: "\(share.pct)%")
                            }
                        }
                        .listRowBackground(palette.color(.controlBackground))
                    }
                } else if error == nil {
                    ProgressView("Loading statistics")
                }
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .foregroundStyle(palette.color(.primaryText))
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("Statistics")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .task(id: "\(manager.activeServer?.id.uuidString ?? "none")-\(period.rawValue)") {
            await load()
        }
    }

    private func load() async {
        guard let server = manager.activeServer,
              let baseURL = URL(string: server.baseURL) else {
            stats = nil
            error = nil
            return
        }
        stats = nil
        error = nil
        let repository = SettingsRepository(
            client: PodiumClient(
                baseURL: baseURL,
                auth: manager.credential(for: server),
                timeout: 15
            )
        )
        do {
            let response = try await repository.stats(dailyDays: period.rawValue)
            guard !Task.isCancelled else { return }
            stats = response
        } catch {
            guard !Task.isCancelled else { return }
            self.error = error.requestMessage
        }
    }
}

struct PhoneAboutSettingsView: View {
    @ObservedObject var manager: ConnectionManager
    @Environment(\.skinPalette) private var palette
    @State private var health: HealthResponse?
    @State private var error: String?

    private var appVersion: String {
        let version = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "—"
        let build = Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "—"
        return "\(version) (\(build))"
    }

    var body: some View {
        List {
            Section("Conductor") {
                LabeledContent("App version", value: appVersion)
            }
            .listRowBackground(palette.color(.controlBackground))
            if let server = manager.activeServer {
                Section("Server") {
                    LabeledContent("Name", value: server.displayName)
                    LabeledContent("Version", value: health?.version ?? "—")
                    LabeledContent("Baton", value: health?.batonVersion ?? "—")
                }
                .listRowBackground(palette.color(.controlBackground))
                if let error {
                    Section {
                        Text(error).foregroundStyle(.secondary)
                    }
                    .listRowBackground(palette.color(.controlBackground))
                }
            } else {
                Section {
                    Text("No server selected")
                        .foregroundStyle(.secondary)
                }
                .listRowBackground(palette.color(.controlBackground))
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .foregroundStyle(palette.color(.primaryText))
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("About")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .task(id: manager.activeServer?.id) {
            await loadHealth()
        }
    }

    private func loadHealth() async {
        guard let server = manager.activeServer,
              let baseURL = URL(string: server.baseURL) else {
            health = nil
            error = nil
            return
        }
        error = nil
        let client = PodiumClient(baseURL: baseURL, auth: .init(authKind: .none), timeout: 5)
        do {
            let response: HealthResponse = try await client.get("/api/health")
            guard !Task.isCancelled else { return }
            health = response
        } catch {
            guard !Task.isCancelled else { return }
            self.error = error.requestMessage
        }
    }
}
