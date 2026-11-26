import AppKit
import StandKit
import SwiftUI





final class SettingsWindowController {
    private let appState: StandAppState

    let form: SettingsFormModel

    private(set) var window: NSWindow?

    init(appState: StandAppState) {
        self.appState = appState
        self.form = SettingsFormModel(store: appState.settingsStore)
    }


    func show() {
        if window == nil {
            let content = SettingsView(form: form)
                .environmentObject(appState)
            let hosting = NSHostingController(rootView: content)
            let window = NSWindow(contentViewController: hosting)
            window.title = "Conductor Settings"
            window.styleMask = [.titled, .closable, .miniaturizable]






            let screenHeight = NSScreen.main?.visibleFrame.height
            let minHeight = SettingsWindowMetrics.minContentHeight(screenHeight: screenHeight ?? 0)
            let maxHeight = SettingsWindowMetrics.maxContentHeight(screenHeight: screenHeight ?? 0)
            window.setContentSize(NSSize(width: SettingsWindowMetrics.contentWidth, height: minHeight))
            window.contentMinSize = NSSize(width: SettingsWindowMetrics.contentWidth, height: minHeight)
            window.contentMaxSize = NSSize(width: SettingsWindowMetrics.contentWidth, height: maxHeight)

            window.isReleasedWhenClosed = false
            window.center()
            self.window = window
        }

        form.reload()
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}
