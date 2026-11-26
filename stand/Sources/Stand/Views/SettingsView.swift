import StandKit
import SwiftUI



final class SettingsFormModel: ObservableObject {
    @Published var host: String = ""
    @Published var port: String = ""
    @Published var authUser: String = ""
    @Published var authPassword: String = ""
    @Published var apiToken: String = ""
    @Published var autoStartPodium: Bool = true
    @Published var notifyWaitingHuman: Bool = true
    @Published var llmBaseUrl: String = ""
    @Published var llmApiKey: String = ""
    @Published var llmModel: String = ""



    @Published var conductorUrl: String = ""
    @Published var remoteEnabled: Bool = false
    @Published private(set) var remoteAvailable: Bool = false
    private(set) var remoteBaseline: (enabled: Bool, url: String) = (false, "")


    private(set) var baseline: StandSettings = .default

    private let store: SettingsStore

    init(store: SettingsStore) {
        self.store = store
        reload()
    }


    func reload() {
        let settings = (try? store.load()) ?? .default
        baseline = settings
        host = settings.host
        port = String(settings.port)
        authUser = settings.authUser ?? ""
        authPassword = settings.authPassword ?? ""
        apiToken = settings.apiToken ?? ""
        autoStartPodium = settings.autoStartPodium
        notifyWaitingHuman = settings.notifyWaitingHuman
        llmBaseUrl = settings.llmBaseUrl ?? ""
        llmApiKey = settings.llmApiKey ?? ""
        llmModel = settings.llmModel ?? ""

        conductorUrl = remoteBaseline.url
        remoteEnabled = remoteBaseline.enabled
    }



    func reloadRemote(with account: ConductorAccountSnapshot) {
        remoteAvailable = true
        let url = account.conductorUrl ?? ""
        let hadChanges = hasRemoteChanges
        remoteBaseline = (enabled: account.remoteEnabled, url: url)
        if !hadChanges {
            conductorUrl = url
            remoteEnabled = account.remoteEnabled
        }
    }


    var hasRemoteChanges: Bool {
        remoteAvailable
            && (remoteEnabled != remoteBaseline.enabled
                || conductorUrl.trimmingCharacters(in: .whitespaces) != remoteBaseline.url)
    }


    func markRemoteSaved(enabled: Bool, url: String) {
        remoteBaseline = (enabled: enabled, url: url.trimmingCharacters(in: .whitespaces))
    }



    func markRemoteUnavailable() {
        remoteAvailable = false
    }


    var current: StandSettings {
        StandSettings(
            host: host.trimmingCharacters(in: .whitespaces),
            port: Int(port) ?? 0,
            authUser: authUser.isEmpty ? nil : authUser,
            authPassword: authPassword.isEmpty ? nil : authPassword,
            apiToken: apiToken.isEmpty ? nil : apiToken,
            autoStartPodium: autoStartPodium,
            notifyWaitingHuman: notifyWaitingHuman,
            llmBaseUrl: llmBaseUrl.isEmpty ? nil : llmBaseUrl,
            llmApiKey: llmApiKey.isEmpty ? nil : llmApiKey,
            llmModel: llmModel.isEmpty ? nil : llmModel
        )
    }


    var hasChanges: Bool { current != baseline }


    func markSaved() {
        baseline = current
    }


    var validation: SettingsValidationResult { SettingsValidation.validate(current) }


    var isValid: Bool { validation.isValid }
}





struct SettingsView: View {
    @EnvironmentObject private var appState: StandAppState
    @ObservedObject private var form: SettingsFormModel


    @State private var resultMessage: String?

    @State private var awaitingReassess = false

    @State private var awaitingRestart = false


    @State private var awaitingRemoteSave = false

    init(form: SettingsFormModel) {
        _form = ObservedObject(wrappedValue: form)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            formFields
            validationMessageArea
            resultArea
            buttonRow
        }
        .padding(20)
        .frame(width: 460)
        .onReceive(appState.supervisor.$state) { state in
            handleOutcome(state)
        }
    }





    ///





    private var formFields: some View {
        ScrollView {
            Form {
                Section {
                    TextField("Host", text: $form.host)
                    TextField("Port", text: $form.port)
                } header: {
                    sectionHeader("Service")
                } footer: {


                    if let message = exposureWarning {
                        Text(message)
                    }
                }
                Section {
                    TextField("Basic Auth Username", text: $form.authUser)
                    SecureField("Basic Auth Password", text: $form.authPassword)
                    SecureField("API Token", text: $form.apiToken)
                } header: {
                    sectionHeader("Credentials")
                }
                Section {
                    TextField("Endpoint URL", text: $form.llmBaseUrl)
                    SecureField("API Key", text: $form.llmApiKey)
                    TextField("Model", text: $form.llmModel)
                } header: {
                    sectionHeader("Session Title LLM")
                } footer: {



                    Text("Generates short titles for newly created sessions; leave empty to keep truncated first-prompt titles. Applies to the next session without restarting podium.")
                }
                Section {
                    Toggle("Start podium when Conductor launches", isOn: $form.autoStartPodium)
                    Toggle("Notify when a turn waits for input", isOn: $form.notifyWaitingHuman)
                } header: {
                    sectionHeader("Behavior")
                }
                conductorSection
            }
            .formStyle(.grouped)
            .fixedSize(horizontal: false, vertical: true)
        }
        .onReceive(appState.$conductorAccount) { account in
            if let account {
                form.reloadRemote(with: account)
            } else {


                form.markRemoteUnavailable()
            }
        }
    }




    @ViewBuilder
    private var conductorSection: some View {
        Section {
            TextField("Conductor URL (https)", text: $form.conductorUrl)
                .disabled(!form.remoteAvailable)
            Toggle("Connect to Conductor (remote access)", isOn: $form.remoteEnabled)
                .disabled(!form.remoteAvailable)
        } header: {
            sectionHeader("Conductor Remote Access")
        } footer: {
            if !form.remoteAvailable {
                Text("podium is not reachable; start it first to edit the remote settings.")
            } else {
                Text("Remote access lets the conductor site and the iOS app reach this podium with the same account. Signing in alone does not enable the connection.")
            }
        }
    }



    private var exposureWarning: String? {
        SettingsValidation.unauthenticatedExposureMessage(for: form.current)
    }


    private func sectionHeader(_ title: String) -> some View {
        Text(title)
            .font(.caption)
            .foregroundStyle(.secondary)
    }


    private var validationMessageArea: some View {
        Group {
            if let message = form.validation.firstMessage {
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: "exclamationmark.triangle.fill")
                    Text(message)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .font(.caption)
                .foregroundStyle(Palette.err)
            }
        }
    }


    private var resultArea: some View {
        Group {
            if let resultMessage {
                Text(resultMessage)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var buttonRow: some View {
        HStack {
            Button("Revert") {
                form.reload()
                resultMessage = nil
                awaitingReassess = false
                awaitingRestart = false
            }
            .disabled(awaitingRemoteSave || (!form.hasChanges && !form.hasRemoteChanges))
            Spacer()
            Button("Apply") {
                apply()
            }

            .tint(Palette.accent)
            .keyboardShortcut(.defaultAction)
            .disabled(
                awaitingRemoteSave || (!form.hasChanges && !form.hasRemoteChanges) || !form.isValid
            )
        }
    }





    private func apply() {

        awaitingReassess = false
        awaitingRestart = false

        let newSettings = form.current
        let oldSettings = form.baseline
        do {
            try appState.settingsStore.save(newSettings)
        } catch {
            resultMessage = "Save failed: \(error.localizedDescription)"
            return
        }

        form.markSaved()




        if form.hasRemoteChanges {
            let enabled = form.remoteEnabled
            let url = form.conductorUrl.trimmingCharacters(in: .whitespaces)
            awaitingRemoteSave = true
            appState.applyConductorRemoteSettings(remoteEnabled: enabled, conductorUrl: url) { error in
                self.awaitingRemoteSave = false
                if let error {
                    self.resultMessage = "Remote settings rejected: \(error)"
                } else {
                    self.form.markRemoteSaved(enabled: enabled, url: url)
                    if self.resultMessage == nil || self.resultMessage?.isEmpty == true {
                        self.resultMessage = "Remote settings saved"
                    }
                }
            }
        }




        var llmWriteError: String?
        if SettingsValidation.llmConfigChanged(oldSettings, newSettings) {
            do {
                try appState.llmConfigFile.write(
                    baseURL: newSettings.llmBaseUrl,
                    apiKey: newSettings.llmApiKey,
                    model: newSettings.llmModel
                )
            } catch {
                llmWriteError = error.localizedDescription
            }
        }

        let decision = SettingsValidation.decideApply(
            old: oldSettings,
            new: newSettings,
            state: appState.supervisor.state
        )
        switch decision {
        case .saveOnly(let message):
            resultMessage = message
        case .keepStopped(let message):
            resultMessage = message
            hintIfPortOccupied(settings: newSettings)
        case .reassess:
            resultMessage = "Saved — checking port…"
            awaitingReassess = true
            appState.supervisor.reassessAfterSettingsChange()
        case .restartNow(let message):
            resultMessage = message
            awaitingRestart = true
            appState.supervisor.restart()
        case .restartManaged:
            resultMessage = "Saved — checking active turns…"
            appState.fetchActiveSessionCount(oldSettings: oldSettings) { activeCount in
                if activeCount > 0 {
                    confirmInterrupt(activeCount: activeCount)
                } else {
                    restartManaged()
                }
            }
        }

        if let llmWriteError {
            resultMessage = (resultMessage.map { $0 + " — " } ?? "Saved — ")
                + "llm.json update failed: \(llmWriteError)"
        }
    }


    private func restartManaged() {
        resultMessage = "Saved — restarting with new settings…"
        awaitingRestart = true
        appState.supervisor.restart()
    }


    private func confirmInterrupt(activeCount: Int) {
        let alert = NSAlert()
        alert.messageText = "Restart podium"
        alert.informativeText = "\(activeCount) active turn(s) will be interrupted. Apply anyway?"
        alert.addButton(withTitle: "Apply")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn {
            restartManaged()
        } else {
            resultMessage = "Saved — restart cancelled; changes take effect on the next restart"
        }
    }



    private func hintIfPortOccupied(settings: StandSettings) {
        guard settings.isValid else { return }
        DispatchQueue.global().async {
            guard case .foreign = HealthProber().probe(settings.host, settings.port) else { return }
            DispatchQueue.main.async {
                self.resultMessage = "Saved — note: port \(settings.port) appears to be in use"
            }
        }
    }




    private func handleOutcome(_ state: SupervisorState) {
        if awaitingReassess {
            switch state {
            case .observing(let version):
                resultMessage = "Saved — detected external podium \(version); continuing to observe"
                awaitingReassess = false
            case .error(let message):
                resultMessage = "Saved — \(message)"
                awaitingReassess = false
            case .stopped:
                resultMessage = "Saved — port is free; start podium from the Operator submenu"
                awaitingReassess = false
            default:
                awaitingReassess = false
            }
        }
        if awaitingRestart {
            switch state {
            case .running:
                resultMessage = "Restarted — running"
                awaitingRestart = false
            case .observing(let version):
                resultMessage = "Saved — detected external podium \(version); continuing to observe"
                awaitingRestart = false
            case .error(let message):
                resultMessage = "Saved — \(message)"
                awaitingRestart = false
            case .stopped, .starting:
                break
            default:
                awaitingRestart = false
            }
        }
    }
}
