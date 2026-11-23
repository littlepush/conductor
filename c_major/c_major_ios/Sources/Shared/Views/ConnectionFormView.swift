import SwiftUI
import UIKit

/// The connection form (design §3.1). Used on first launch (no saved
/// servers), when adding a server, and when editing one. The identical form
/// serves both devices; the Phone/Pad containers differ in how they present
/// it.
struct ConnectionFormView: View {
    @StateObject private var model: ConnectionFormViewModel
    /// The conductor account store, on the first-launch form only: it
    /// backs the "Sign in to Conductor" entry for devices that start with
    /// no saved server (design §8 — the manual local flow stays the
    /// default). The presented flow observes the store itself, so a plain
    /// reference is enough here.
    private let conductor: ConductorAccountStore?
    @State private var showingConductor = false

    /// The connection being edited, when in edit mode.
    private let editingExisting: ServerConnection?

    @Environment(\.skinPalette) private var palette

    init(
        mode: ConnectionFormMode,
        manager: ConnectionManager,
        conductor: ConductorAccountStore? = nil,
        onSaved: @escaping () -> Void = {}
    ) {
        _model = StateObject(wrappedValue: ConnectionFormViewModel(mode: mode, manager: manager, onSaved: onSaved))
        self.conductor = conductor
        if case .edit(let existing) = mode {
            editingExisting = existing
        } else {
            editingExisting = nil
        }
    }

    private var title: String {
        switch model.mode {
        case .firstLaunch: return "Connect to a server"
        case .create: return "Add Server"
        case .edit: return "Edit Server"
        }
    }

    var body: some View {
        Form {
            if model.mode == .firstLaunch {
                Section {
                    Text("Enter the address of your podium server and how it authenticates. All three checks must pass before the connection is saved.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }

            Section("Server") {
                TextField("Name (optional)", text: $model.fields.name)
                    .textContentType(.organizationName)
                TextField("Server address", text: $model.fields.address, prompt: Text("https://host:port"))
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .textContentType(.URL)
            }

            Section("Authentication") {
                Picker("Authentication", selection: $model.fields.authKind) {
                    ForEach(AuthKind.directChoices) { kind in
                        Text(kind.label).tag(kind)
                    }
                }
                switch model.fields.authKind {
                case .none:
                    EmptyView()
                case .token, .accountToken:
                    secretField(
                        prompt: "API token",
                        text: $model.fields.token,
                        contentType: nil
                    )
                case .basic:
                    TextField("Username", text: $model.fields.username)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .textContentType(.username)
                    secretField(
                        prompt: "Password",
                        text: $model.fields.password,
                        contentType: .password
                    )
                }
                if model.isEditingStoredCredential {
                    Text("Leave the credential blank to keep the stored one.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }

            if model.showsPlaintextTransportWarning {
                Section {
                    Label {
                        Text("This address uses HTTP, so the token or password would travel unencrypted. Use https:// if the server supports it.")
                    } icon: {
                        Image(systemName: "lock.open")
                    }
                    .font(.footnote)
                    .foregroundStyle(palette.color(.warn))
                }
            }

            Section {
                Button {
                    model.startTestAndSave()
                } label: {
                    HStack {
                        Spacer()
                        if model.isBusy {
                            ProgressView().padding(.trailing, 8)
                        }
                        Text("Test and Save")
                        Spacer()
                    }
                }
                .disabled(model.isBusy || model.flowInFlight)
                if model.isBusy {
                    // The running test is cancellable; cancelling keeps
                    // every field and writes nothing (design §3).
                    Button("Cancel", role: .cancel) {
                        model.cancel()
                    }
                }
            }

            if let failure = model.failureText {
                Section {
                    Label {
                        Text(failure)
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill")
                    }
                    .foregroundStyle(palette.color(.err))
                }
            } else if case .running(let step) = model.progress {
                Section {
                    Label {
                        Text(step.label)
                    } icon: {
                        Image(systemName: "dot.radiowaves.left.and.right")
                    }
                    .foregroundStyle(palette.color(.textSecondary))
                }
            }

            if model.mode == .firstLaunch, conductor != nil {
                Section {
                    Button {
                        showingConductor = true
                    } label: {
                        Label("Sign in to Conductor", systemImage: "figure.conducting")
                    }
                } footer: {
                    Text("Use a podium that is reachable through a conductor account instead of a direct address.")
                }
            }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayModeOnPhone(.inline)
        // Leaving the form stops a still-running test: the requests are no
        // longer needed and must not save a record in the background.
        .onDisappear {
            model.cancel()
        }
        .sheet(isPresented: $showingConductor) {
            NavigationStack {
                if let conductor {
                    ConductorFlowView(
                        account: conductor,
                        manager: model.manager,
                        showsDoneButton: true
                    )
                }
            }
        }
    }

    /// The token or password field with the system reveal toggle. Masked by
    /// default; the reveal button is part of the field (design §3.1).
    @ViewBuilder
    private func secretField(prompt: String, text: Binding<String>, contentType: UITextContentType?) -> some View {
        HStack {
            if model.showSecret {
                TextField(prompt, text: text)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .textContentType(contentType)
            } else {
                SecureField(prompt, text: text)
                    .textContentType(contentType)
            }
        }
        .overlay(alignment: .trailing) {
            Button {
                model.showSecret.toggle()
            } label: {
                Image(systemName: model.showSecret ? "eye.slash" : "eye")
                    .contentTransition(.symbolEffect(.replace))
            }
            .buttonStyle(.borderless)
            .padding(.leading, 8)
        }
    }
}

extension View {
    /// Inline titles keep the form compact on iPhone; iPad ignores this.
    @ViewBuilder
    func navigationBarTitleDisplayModeOnPhone(_ mode: NavigationBarItem.TitleDisplayMode) -> some View {
        if UIDevice.current.userInterfaceIdiom == .phone {
            navigationBarTitleDisplayMode(mode)
        } else {
            self
        }
    }
}
