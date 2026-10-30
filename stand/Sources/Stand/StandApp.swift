import StandKit
import SwiftUI

/// stand 程序入口。
///
/// MenuBarExtra 挂在菜单栏图标上，window 样式表示点开图标弹出的是 SwiftUI 面板（而不是传统下拉菜单）。
/// Info.plist 里的 LSUIElement=true 让应用没有 Dock 图标、常驻菜单栏。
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
            PanelView()
                .environmentObject(appState)
        } label: {
            MenuBarMark.labelImage(for: appState.status)
        }
        .menuBarExtraStyle(.window)
    }
}
