import SwiftUI

/// The conductor sign-in page (N1/N1.1): email and password are exchanged
/// for an account token (`POST /api/conductor/app-tokens`); the token is
/// stored in the device Keychain only. The conductor server address is
/// required — a deployment-specific origin the app cannot guess — so the
/// form carries a Server field above the account fields and pre-fills it
/// from a previously saved account. The register link opens the conductor
/// website; the app has no in-app registration.
struct ConductorSignInView: View {
    @ObservedObject var account: ConductorAccountStore
    /// Called once the sign-in succeeded and the account was saved (used
    /// by the first-launch presentation to close the sheet).
    var onSignedIn: (() -> Void)? = nil

    @State private var server: String
    @State private var email: String
    @State private var password: String
    @State private var isBusy = false
    @State private var failureText: String?

    init(account: ConductorAccountStore, onSignedIn: (() -> Void)? = nil) {
        self.account = account
        self.onSignedIn = onSignedIn
        // Re-sign-in (expired token) starts from the saved server address.
        _server = State(initialValue: account.account?.serverBaseURL ?? "")
        _email = State(initialValue: account.account?.email ?? "")
        _password = State(initialValue: "")
    }

    /// The register page link, when the typed server address is a usable
    /// origin. Built from the same address the sign-in itself validates.
    private var registerURL: URL? {
        guard let origin = try? BaseURLNormalizer.normalize(server) else { return nil }
        return URL(string: origin + "/register")
    }

    var body: some View {
        Form {
            Section {
                ConductorBrandRow()
            }
            .listRowBackground(Color.clear)

            Section {
                ConductorLabeledField(label: "Server") {
                    TextField("https://conductor.example.com", text: $server)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .textContentType(.URL)
                }
                ConductorLabeledField(label: "Email") {
                    TextField("ada@example.com", text: $email)
                        .keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .textContentType(.emailAddress)
                }
                ConductorLabeledField(label: "Password") {
                    SecureField("Password", text: $password)
                        .textContentType(.password)
                }
            }

            Section {
                Text("Your account token is stored in the device Keychain.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }

            Section {
                if let registerURL {
                    Link("No account yet? Create one on the conductor website.", destination: registerURL)
                        .font(.footnote.weight(.medium))
                        .tint(.orange)
                }
            }

            if let failureText {
                Section {
                    Label {
                        Text(failureText)
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill")
                    }
                    .foregroundStyle(.red)
                }
            }
        }
        .navigationTitle("Sign in to Conductor")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .conductorBottomBar(isBusy: isBusy, title: "Sign in") {
            Task { await signIn() }
        }
    }

    private func signIn() async {
        guard !isBusy else { return }
        isBusy = true
        failureText = nil
        do {
            try await account.signIn(email: email, password: password, serverBaseURL: server)
            onSignedIn?()
        } catch {
            failureText = error.requestMessage
        }
        isBusy = false
    }
}
