import StandKit
import SwiftUI

/// stand 程序入口。
///
/// MenuBarExtra 挂在菜单栏图标上，menu 样式表示点开图标弹出的是系统原生下拉菜单
/// （宽度、字体、高亮全部系统标准），而不是自定义面板。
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
