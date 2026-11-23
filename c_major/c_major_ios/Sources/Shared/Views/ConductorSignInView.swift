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
    /// The manager the flow writes through; a sign-in that replaces a
    /// different account removes that account's saved remote services.
    @ObservedObject var manager: ConnectionManager
    /// Called once the sign-in succeeded and the account was saved (used
    /// by the first-launch presentation to close the sheet).
    var onSignedIn: (() -> Void)? = nil

    @State private var server: String
    @State private var email: String
    @State private var password: String
    @State private var isBusy = false
    @State private var failureText: String?

    init(
        account: ConductorAccountStore,
        manager: ConnectionManager,
        onSignedIn: (() -> Void)? = nil
    ) {
        self.account = account
        self.manager = manager
        self.onSignedIn = onSignedIn
        // Re-sign-in (expired token) starts from the saved server address.
        _server = State(initialValue: account.account?.serverBaseURL ?? "")
        _email = State(initialValue: account.account?.email ?? "")
        _password = State(initialValue: "")
    }

    /// The register page link, when the typed server address is a usable
    /// origin. Built from the same address rule the sign-in applies.
    private var registerURL: URL? {
        guard let origin = try? BaseURLNormalizer.normalizeRemoteOrigin(server) else { return nil }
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
            // Exchange first — nothing is stored yet, so a wrong password
            // or an unreachable conductor leaves the previous account and
            // its records exactly as they were.
            let previous = account.account
            let grant = try await account.exchangeCredentials(
                email: email, password: password, serverBaseURL: server
            )
            // Cleanup before the switch: a sign-in that replaces a
            // different account (or server) removes that account's saved
            // remote services — they point at the old server and must not
            // be driven with the new token. A failed delete aborts here:
            // the old account is still committed, so the whole flow can
            // simply be retried.
            if ConductorAccountStore.dropsRecords(previous: previous, next: grant.account) {
                try manager.deleteRemoteServices()
            }
            // Only now does the new account take effect on this device.
            try account.commitSignIn(grant)
            onSignedIn?()
        } catch {
            failureText = error.requestMessage
        }
        isBusy = false
    }
}
