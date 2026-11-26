import AppKit
import Combine
import Foundation
import StandKit


///

enum StandStatus {

    case stopped

    case starting

    case running

    case waitingHuman

    case observing

    case error


    var label: String {
        switch self {
        case .stopped:
            return "Stopped"
        case .starting:
            return "Starting"
        case .running:
            return "Running"
        case .waitingHuman:
            return "Waiting for input"
        case .observing:
            return "Observing"
        case .error:
            return "Error"
        }
    }
}




enum OperatorEntry: Equatable {

    case start(enabled: Bool)

    case stop

    case restart(enabled: Bool)



    static func operatorEntries(canStart: Bool, canStop: Bool) -> [OperatorEntry] {
        if canStop {
            return [.stop, .restart(enabled: true)]
        }
        if canStart {
            return [.start(enabled: true), .restart(enabled: false)]
        }
        return []
    }
}


final class StandAppState: ObservableObject {

    @Published private(set) var status: StandStatus = .stopped

    @Published private(set) var statusDetail: String = ""


    @Published private(set) var stats: StatsSnapshot?


    @Published private(set) var conductorAccount: ConductorAccountSnapshot?

    let settingsStore: SettingsStore


    let llmConfigFile: LlmConfigFile
    let supervisor: Supervisor
    let poller: StatusPoller
    let notifier: Notifier


    private(set) lazy var settingsWindowController = SettingsWindowController(appState: self)


    private var waitingHumanActive = false
    private var cancellables = Set<AnyCancellable>()

    init(
        settingsStore: SettingsStore,
        supervisor: Supervisor,
        poller: StatusPoller,
        notifier: Notifier,
        llmConfigFile: LlmConfigFile = LlmConfigFile(fileURL: StandPaths.llmConfigFile)
    ) {
        self.settingsStore = settingsStore
        self.llmConfigFile = llmConfigFile
        self.supervisor = supervisor
        self.poller = poller
        self.notifier = notifier
        supervisor.$state
            .receive(on: DispatchQueue.main)
            .sink { [weak self] state in
                self?.apply(supervisorState: state)
            }
            .store(in: &cancellables)
        poller.$stats
            .receive(on: DispatchQueue.main)
            .sink { [weak self] snapshot in
                guard let self else { return }
                self.stats = snapshot

                if let snapshot, snapshot.sessions.waiting > 0 {
                    self.waitingHumanActive = true
                } else {
                    self.waitingHumanActive = false
                }
                self.reapplyStatus()
            }
            .store(in: &cancellables)
        poller.$account
            .receive(on: DispatchQueue.main)
            .sink { [weak self] account in
                self?.conductorAccount = account
            }
            .store(in: &cancellables)
        poller.onWaitingHuman = { [weak self] waiting in
            guard let self, self.supervisor.settingsProvider().notifyWaitingHuman else { return }
            self.notifier.notifyWaitingHuman(
                sessionID: waiting.first?.sessionId,
                waitingCount: waiting.count
            )
        }
        notifier.onOpenSession = { [weak self] sessionID in
            guard let self, let url = self.consoleURL(sessionID: sessionID) else { return }
            NSWorkspace.shared.open(url)
        }
    }


    var canStart: Bool {
        status == .stopped || status == .error
    }


    var canStop: Bool {
        status == .running || status == .starting || status == .waitingHuman
    }


    var canOpenConsole: Bool {
        switch status {
        case .running, .waitingHuman, .observing:
            return true
        default:
            return false
        }
    }


    var statusLine: String {
        MenuLine.status(
            status: status,
            supervisorState: supervisor.state,
            settings: supervisor.settingsProvider(),
            detail: statusDetail
        )
    }



    var operatorEntries: [OperatorEntry] {
        OperatorEntry.operatorEntries(canStart: canStart, canStop: canStop)
    }


    func openSettings() {
        settingsWindowController.show()

        poller.pollAccountNow()
    }





    var canSignInToConductor: Bool {
        conductorAccount?.accountEmail == nil && conductorAccount != nil
    }


    var canSignOutFromConductor: Bool {
        conductorAccount?.accountEmail != nil
    }



    func signInToConductor() {
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async {
            let client = PodiumClient()
            let result = client.startLogin(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings,
                deviceName: Host.current().localizedName ?? "This Mac"
            )
            DispatchQueue.main.async {
                switch result {
                case .success(let start):
                    if let url = URL(string: start.verificationUrl) {
                        NSWorkspace.shared.open(url)
                    }
                case .failure:
                    break
                }
            }
        }
    }


    func signOutFromConductor() {
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async { [weak self] in
            let client = PodiumClient()
            let result = client.signOut(host: DialHost.dial(settings.host), port: settings.port, settings: settings)
            DispatchQueue.main.async {
                guard let self else { return }
                if case .success = result {

                    self.poller.pollAccountNow()
                }
            }
        }
    }


    func applyConductorRemoteSettings(
        remoteEnabled: Bool,
        conductorUrl: String,
        completion: @escaping (String?) -> Void
    ) {
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async { [weak self] in
            let client = PodiumClient()
            let result = client.applyRemoteSettings(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings,
                remoteEnabled: remoteEnabled,
                conductorUrl: conductorUrl
            )
            DispatchQueue.main.async {
                switch result {
                case .success:
                    completion(nil)

                    self?.poller.pollAccountNow()
                case .failure(.denied(let message)):
                    completion(message)
                case .failure(.unauthorized):
                    completion("podium rejected the local credential; check the settings")
                case .failure(.unreachable):
                    completion("podium is not reachable; start it first")
                }
            }
        }
    }




    func fetchActiveSessionCount(oldSettings: StandSettings, completion: @escaping (Int) -> Void) {
        DispatchQueue.global().async {
            let host = DialHost.dial(oldSettings.host)
            let result = PodiumClient().fetchStats(host: host, port: oldSettings.port, settings: oldSettings)
            let count = (try? result.get())?.sessions.active ?? 0
            DispatchQueue.main.async {
                completion(count)
            }
        }
    }



    func consoleURL(sessionID: String? = nil) -> URL? {
        let settings = supervisor.settingsProvider()
        return WebConsoleURL.make(
            host: settings.host,
            port: settings.port,
            settings: settings,
            sessionID: sessionID
        )
    }

    private func apply(supervisorState: SupervisorState) {
        switch supervisorState {
        case .stopped:
            waitingHumanActive = false
            poller.resetTracking()
            applyStatus(.stopped, detail: "")
        case .starting:
            applyStatus(.starting, detail: "")
        case .running(let version, _):
            applyStatus(.running, detail: version.map { "podium \($0)" } ?? "")
        case .restartPending(let attempt, let delay):

            notifier.notifyCrashRestart(attempt: attempt)
            let seconds = Int(delay.rounded())
            applyStatus(.starting, detail: "podium exited unexpectedly; restart #\(attempt) in \(seconds)s")
        case .observing(let version):
            applyStatus(.observing, detail: "external podium \(version)")
        case .error(let message):
            waitingHumanActive = false
            applyStatus(.error, detail: message)
        }
    }


    private func applyStatus(_ base: StandStatus, detail: String) {
        status = (base == .running && waitingHumanActive) ? .waitingHuman : base
        statusDetail = detail
    }


    private func reapplyStatus() {
        switch supervisor.state {
        case .running(let version, _):
            applyStatus(.running, detail: version.map { "podium \($0)" } ?? "")
        default:
            break
        }
    }
}
