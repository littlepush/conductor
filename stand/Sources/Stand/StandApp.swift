import StandKit
import SwiftUI


///



@main
struct StandApp: App {
    @StateObject private var appState: StandAppState
    @NSApplicationDelegateAdaptor private var appDelegate: AppDelegate

    init() {
        let settingsStore = SettingsStore(fileURL: StandPaths.settingsFile)
        let supervisor = Supervisor(
            settingsProvider: { (try? settingsStore.load()) ?? .default },
            podiumExecutable: StandPaths.podiumExecutable(),
            batonExecutable: StandPaths.batonExecutable(),
            webrootDirectory: StandPaths.musicalDirectory(),
            dataDirectory: StandPaths.dataDirectory
        )
        let notifier = Notifier()
        let poller = StatusPoller(
            settingsProvider: { (try? settingsStore.load()) ?? .default }
        )
        let state = StandAppState(
            settingsStore: settingsStore,
            supervisor: supervisor,
            poller: poller,
            notifier: notifier
        )
        _appState = StateObject(wrappedValue: state)
        _appDelegate = NSApplicationDelegateAdaptor(AppDelegate.self)
        appDelegate.appState = state
    }

    var body: some Scene {
        MenuBarExtra {
            MenuContent()
                .environmentObject(appState)
        } label: {
            MenuBarMark.labelImage(for: appState.status)
        }
        .menuBarExtraStyle(.menu)
    }
}
