import AppKit
import StandKit
import SwiftUI



enum MenuLine {



    static func status(
        status: StandStatus,
        supervisorState: SupervisorState,
        settings: StandSettings,
        detail: String
    ) -> String {
        let address = "\(settings.host):\(settings.port)"
        switch status {
        case .running:
            return "Running — \(address)"
        case .waitingHuman:
            return "Waiting for input — \(address)"
        case .starting:
            if case .restartPending(let attempt, let delay) = supervisorState {
                return "Restarting (attempt \(attempt)) in \(Int(delay.rounded()))s"
            }
            return "Starting…"
        case .stopped:
            return "Stopped"
        case .observing:
            return "Observing external podium — \(address)"
        case .error:
            return "Error — \(detail)"
        }
    }



    static func turns(_ stats: StatsSnapshot?) -> String {
        "Turns in 7 days: \(stats.map { String($0.turns.count) } ?? "—")"
    }




    static func tokens(_ stats: StatsSnapshot?) -> String {
        guard let stats, stats.tokens.available else {
            return "Tokens in 7 days: —"
        }
        return "Tokens in 7 days: \(abbreviated(stats.tokens.total))"
    }





    static func conductorAccount(_ account: ConductorAccountSnapshot?) -> String {
        guard let account else { return "Conductor account: Unavailable" }
        switch account.accountStatus {
        case .signedOut:
            return "Conductor account: Not signed in"
        case .signingIn:
            return "Conductor account: Waiting for approval"
        case .signedIn:
            return "Conductor account: Signed in"
        case .expired:
            return "Conductor account: Sign in again"
        }
    }


    static func conductorConnection(_ account: ConductorAccountSnapshot?) -> String {
        guard let account else { return "Remote access: Unavailable" }
        switch account.connectionStatus {
        case .disabled:
            return "Remote access: Off"
        case .loginRequired:
            return "Remote access: Sign-in required"
        case .disconnected:
            return "Remote access: Disconnected"
        case .connected:
            return "Remote access: Connected"
        }
    }


    static func abbreviated(_ value: Int) -> String {
        func trim(_ text: String) -> String {
            text.hasSuffix(".0") ? String(text.dropLast(2)) : text
        }
        if value >= 1_000_000 {
            return trim(String(format: "%.1f", Double(value) / 1_000_000)) + "M"
        }
        if value >= 1_000 {
            return trim(String(format: "%.1f", Double(value) / 1_000)) + "k"
        }
        return "\(value)"
    }
}


///




struct MenuContent: View {
    @EnvironmentObject private var appState: StandAppState

    var body: some View {
        headerRow
        Divider()
        statusRow
        Text(MenuLine.turns(appState.stats)).disabled(true)
        Text(MenuLine.tokens(appState.stats)).disabled(true)
        Text(MenuLine.conductorAccount(appState.conductorAccount)).disabled(true)
        Text(MenuLine.conductorConnection(appState.conductorAccount)).disabled(true)
        Divider()
        openConsoleItem
        if !appState.operatorEntries.isEmpty {
            operatorMenu
        }

        if appState.canSignInToConductor {
            Button(appState.conductorAccount?.accountStatus == .expired ? "Sign in again…" : "Sign in…") {
                appState.signInToConductor()
            }
        }
        if appState.canSignOutFromConductor {
            Button(appState.conductorAccount?.accountStatus == .expired ? "Remove account" : "Sign out") {
                appState.signOutFromConductor()
            }
        }
        if appState.canReenableConductorRemoteAccess {
            Button("Re-enable Remote Access") {
                appState.setConductorRemoteAccessEnabled(true)
            }
        }
        Toggle("Enable Remote Access", isOn: Binding(
            get: { appState.conductorAccount?.remoteEnabled ?? false },
            set: { appState.setConductorRemoteAccessEnabled($0) }
        ))
        .disabled(!appState.canChangeConductorRemoteAccess)
        Divider()
        Button("Settings…") {
            appState.openSettings()
        }
        Button("Quit Conductor") {
            NSApplication.shared.terminate(nil)
        }
    }


    private var headerRow: some View {
        Label {
            Text("Conductor \(versionText)")
        } icon: {
            Image(nsImage: MenuBarMark.plainImage())
        }
        .disabled(true)
    }


    private var statusRow: some View {
        Text(appState.statusLine)
            .disabled(true)
            .help(appState.statusDetail.isEmpty ? appState.statusLine : appState.statusDetail)
    }



    private var openConsoleItem: some View {
        Button("Open Web Console") {
            guard let url = appState.consoleURL() else { return }
            NSWorkspace.shared.open(url)
        }
        .disabled(!appState.canOpenConsole)
    }



    private var operatorMenu: some View {
        Menu("Operator") {
            ForEach(Array(appState.operatorEntries.enumerated()), id: \.offset) { _, entry in
                switch entry {
                case .stop:
                    Button("Stop") {
                        appState.supervisor.stop()
                    }
                case .start:
                    Button("Start") {
                        appState.supervisor.start()
                    }
                case .restart(let enabled):
                    Button("Restart") {
                        appState.supervisor.restart()
                    }
                    .disabled(!enabled)
                }
            }
        }
    }


    private var versionText: String {
        guard let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              !version.isEmpty else {
            return ""
        }
        return "v\(version)"
    }
}

#Preview {
    let previewDir = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".agents/tmp/stand-preview")

    MenuContent()
        .environmentObject(StandAppState(
            settingsStore: SettingsStore(fileURL: previewDir.appendingPathComponent("stand.json")),
            supervisor: Supervisor(
                settingsProvider: { .default },
                podiumExecutable: nil,
                batonExecutable: nil,
                webrootDirectory: nil,
                dataDirectory: previewDir
            ),
            poller: StatusPoller(settingsProvider: { .default }),
            notifier: Notifier()
        ))
}
