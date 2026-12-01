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


struct ConductorAlert: Equatable {
    let title: String
    let message: String
    let copyText: String?

    static func loginFailure(_ error: PodiumClient.CommandError) -> ConductorAlert {
        switch error {
        case .unauthorized:
            return ConductorAlert(
                title: "Could not sign in to Conductor",
                message: "podium rejected the local credential. Check the credentials in Settings.",
                copyText: nil
            )
        case .unreachable:
            return ConductorAlert(
                title: "Could not sign in to Conductor",
                message: "podium is not reachable. Start podium and try again.",
                copyText: nil
            )
        case .denied(let message):
            let guidance = message.contains("Site address is required")
                ? "\n\nOpen Settings and enter the Conductor URL before trying again."
                : ""
            return ConductorAlert(
                title: "Could not sign in to Conductor",
                message: message + guidance,
                copyText: nil
            )
        }
    }

    static func browserFailure(_ start: LoginStart) -> ConductorAlert {
        ConductorAlert(
            title: "Open the Conductor sign-in link",
            message: "Stand could not open the browser. Copy this link and open it before \(start.expiresAt):\n\n\(start.verificationUrl)",
            copyText: start.verificationUrl
        )
    }
}


final class StandAppState: ObservableObject {

    @Published private(set) var status: StandStatus = .stopped

    @Published private(set) var statusDetail: String = ""


    @Published private(set) var stats: StatsSnapshot?


    @Published private(set) var conductorAccount: ConductorAccountSnapshot?

    @Published private(set) var conductorActionInProgress = false

    let settingsStore: SettingsStore


    let llmConfigFile: LlmConfigFile
    let supervisor: Supervisor
    let poller: StatusPoller
    let notifier: Notifier

    private let accountClient: PodiumClient
    private let openURL: (URL) -> Bool
    private let presentConductorAlert: (ConductorAlert) -> Void


    private(set) lazy var settingsWindowController = SettingsWindowController(appState: self)


    private var waitingHumanActive = false
    private var cancellables = Set<AnyCancellable>()

    init(
        settingsStore: SettingsStore,
        supervisor: Supervisor,
        poller: StatusPoller,
        notifier: Notifier,
        llmConfigFile: LlmConfigFile = LlmConfigFile(fileURL: StandPaths.llmConfigFile),
        accountClient: PodiumClient = PodiumClient(),
        openURL: @escaping (URL) -> Bool = { NSWorkspace.shared.open($0) },
        presentConductorAlert: @escaping (ConductorAlert) -> Void = StandAppState.showConductorAlert
    ) {
        self.settingsStore = settingsStore
        self.llmConfigFile = llmConfigFile
        self.supervisor = supervisor
        self.poller = poller
        self.notifier = notifier
        self.accountClient = accountClient
        self.openURL = openURL
        self.presentConductorAlert = presentConductorAlert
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
        guard let account = conductorAccount, !conductorActionInProgress else { return false }
        return account.accountStatus == .signedOut || account.accountStatus == .expired
    }


    var canSignOutFromConductor: Bool {
        guard let account = conductorAccount, !conductorActionInProgress else { return false }
        return account.accountStatus == .signedIn || account.accountStatus == .expired
    }


    var canChangeConductorRemoteAccess: Bool {
        guard let account = conductorAccount, !conductorActionInProgress else { return false }
        return account.accountStatus != .signingIn
    }


    var canReenableConductorRemoteAccess: Bool {
        guard let account = conductorAccount else { return false }
        return canChangeConductorRemoteAccess
            && account.remoteEnabled
            && account.connectionStatus == .loginRequired
    }



    func signInToConductor() {
        guard canSignInToConductor, let account = conductorAccount else { return }
        conductorActionInProgress = true
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async { [weak self] in
            guard let self else { return }
            let result = self.accountClient.startLogin(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings,
                deviceName: Self.deviceName,
                siteURL: account.conductorUrl
            )
            DispatchQueue.main.async {
                self.conductorActionInProgress = false
                switch result {
                case .success(let start):
                    self.poller.pollAccountNow()
                    guard let url = URL(string: start.verificationUrl), self.openURL(url) else {
                        self.presentConductorAlert(.browserFailure(start))
                        return
                    }
                case .failure(let error):
                    self.presentConductorAlert(.loginFailure(error))
                }
            }
        }
    }


    func signOutFromConductor() {
        guard canSignOutFromConductor else { return }
        conductorActionInProgress = true
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async { [weak self] in
            guard let self else { return }
            let result = self.accountClient.signOut(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings
            )
            DispatchQueue.main.async {
                self.conductorActionInProgress = false
                switch result {
                case .success:
                    self.poller.pollAccountNow()
                case .failure(let error):
                    self.presentConductorAlert(Self.commandAlert(
                        title: "Could not remove the Conductor account",
                        error: error
                    ))
                }
            }
        }
    }


    func setConductorRemoteAccessEnabled(_ enabled: Bool) {
        guard canChangeConductorRemoteAccess, let account = conductorAccount else { return }
        conductorActionInProgress = true
        let settings = supervisor.settingsProvider()
        DispatchQueue.global().async { [weak self] in
            guard let self else { return }
            let result = self.accountClient.applyRemoteSettings(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings,
                remoteEnabled: enabled,
                conductorUrl: account.conductorUrl ?? "",
                deviceName: Self.deviceName
            )
            DispatchQueue.main.async {
                self.conductorActionInProgress = false
                switch result {
                case .success(let snapshot):
                    self.conductorAccount = snapshot
                    self.poller.pollAccountNow()
                case .failure(let error):
                    self.presentConductorAlert(Self.commandAlert(
                        title: "Could not change remote access",
                        error: error
                    ))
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
            guard let self else { return }
            let result = self.accountClient.applyRemoteSettings(
                host: DialHost.dial(settings.host),
                port: settings.port,
                settings: settings,
                remoteEnabled: remoteEnabled,
                conductorUrl: conductorUrl
            )
            DispatchQueue.main.async {
                switch result {
                case .success(let snapshot):
                    self.conductorAccount = snapshot
                    completion(nil)

                    self.poller.pollAccountNow()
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


    private static var deviceName: String {
        Host.current().localizedName ?? "This Mac"
    }


    private static func commandAlert(
        title: String,
        error: PodiumClient.CommandError
    ) -> ConductorAlert {
        switch error {
        case .unauthorized:
            return ConductorAlert(
                title: title,
                message: "podium rejected the local credential. Check the credentials in Settings.",
                copyText: nil
            )
        case .unreachable:
            return ConductorAlert(
                title: title,
                message: "podium is not reachable. Start podium and try again.",
                copyText: nil
            )
        case .denied(let message):
            return ConductorAlert(title: title, message: message, copyText: nil)
        }
    }


    private static func showConductorAlert(_ notice: ConductorAlert) {
        let alert = NSAlert()
        alert.messageText = notice.title
        alert.informativeText = notice.message
        alert.alertStyle = .warning
        if let copyText = notice.copyText {
            alert.addButton(withTitle: "Copy Link")
            alert.addButton(withTitle: "Close")
            if alert.runModal() == .alertFirstButtonReturn {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(copyText, forType: .string)
            }
        } else {
            alert.addButton(withTitle: "OK")
            alert.runModal()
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
