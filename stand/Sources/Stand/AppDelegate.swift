import AppKit
import Foundation
import ServiceManagement
import StandKit


final class AppDelegate: NSObject, NSApplicationDelegate {


    var appState: StandAppState!
    private var signalSources: [DispatchSourceSignal] = []

    private var instanceLock = SingleInstanceLock()


    private(set) var lastReceivedSignal: Int32?

    override init() {
        super.init()
    }

    init(appState: StandAppState) {
        self.appState = appState
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let appState else { return }

        guard instanceLock.acquire(at: StandPaths.lockFile) else {
            let alert = NSAlert()
            alert.messageText = "Conductor is already running"
            alert.informativeText = "Conductor is already running in the menu bar. This instance will quit."
            alert.alertStyle = .informational
            alert.runModal()
            NSApplication.shared.terminate(nil)
            return
        }
        installSignalHandlers()

        let firstLaunch = !appState.settingsStore.exists
        if firstLaunch {
            try? appState.settingsStore.save(.default)
        }


        syncLaunchAtLogin(firstLaunch: firstLaunch)

        appState.notifier.prepare()
        appState.poller.start()
        if appState.supervisor.settingsProvider().autoStartPodium {
            appState.supervisor.start()
        }
    }




    private func syncLaunchAtLogin(firstLaunch: Bool) {
        guard let appState else { return }
        var settings = (try? appState.settingsStore.load()) ?? .default
        let context = LoginItemSync.Context(
            bundleURL: Bundle.main.bundleURL,
            systemStatus: SMAppService.mainApp.status,
            isFirstLaunch: firstLaunch,
            userDisabled: settings.loginItemUserDisabled,
            wasEnabledLastLaunch: settings.loginItemWasEnabled
        )
        let decision = LoginItemSync.decide(context)
        switch decision.action {
        case .register:
            do {
                try SMAppService.mainApp.register()
            } catch {
                appState.notifier.notifyLaunchAtLoginRegistrationFailed()
            }
        case .markUserDisabled:
            settings.loginItemUserDisabled = true
        case .none:
            break
        }


        if decision.action == LoginItemSync.Action.markUserDisabled || decision.wasEnabled != nil {
            settings.loginItemWasEnabled = decision.wasEnabled
            try? appState.settingsStore.save(settings)
        }
    }





    ///


    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let appState else { return .terminateNow }
        signalSources.forEach { $0.cancel() }
        let stopped = DispatchSemaphore(value: 0)
        appState.supervisor.stop {
            stopped.signal()
        }
        _ = stopped.wait(timeout: .now() + 15)

        instanceLock.release()
        return .terminateNow
    }




    private func installSignalHandlers() {
        for signo in [SIGTERM, SIGINT] {
            signal(signo, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: signo, queue: .main)
            source.setEventHandler { [weak self] in
                guard let self else { return }
                self.lastReceivedSignal = signo
                NSApplication.shared.terminate(nil)
            }
            source.resume()
            signalSources.append(source)
        }
    }
}
