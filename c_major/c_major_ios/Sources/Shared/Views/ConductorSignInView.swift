import SwiftUI
import UIKit

/// The conductor sign-in page (N1/N1.1): email and password are exchanged
/// for an account token (`POST /api/conductor/app-tokens`); the token is
/// stored in the device Keychain only. The conductor server address comes
/// from the preceding connection form or a previously saved account. The
/// Campus sign-in state therefore shows only the account fields. A Server
/// field remains available when neither source has an address, so the flow
/// never sends credentials to an inferred destination. The register link
/// opens the conductor website; the app has no in-app registration.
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
    @Environment(\.skinPalette) private var palette
    @Environment(\.dismiss) private var dismiss

    init(
        account: ConductorAccountStore,
        manager: ConnectionManager,
        suggestedServerBaseURL: String? = nil,
        onSignedIn: (() -> Void)? = nil
    ) {
        self.account = account
        self.manager = manager
        self.onSignedIn = onSignedIn
        // Re-sign-in starts from the saved origin. First sign-in reuses the
        // address the user already entered on the connection page.
        if SettingsVisualFixture.usesConductorSignInData {
            _server = State(initialValue: "https://conductor.example.com")
            _email = State(initialValue: "ada@example.com")
            _password = State(initialValue: SettingsVisualFixture.visualSensitiveInput)
        } else {
            _server = State(initialValue: Self.initialServerBaseURL(
                savedServerBaseURL: account.account?.serverBaseURL,
                suggestedServerBaseURL: suggestedServerBaseURL
            ))
            _email = State(initialValue: account.account?.email ?? "")
            _password = State(initialValue: "")
        }
    }

    /// The register page link, when the typed server address is a usable
    /// origin. Built from the same address rule the sign-in applies.
    private var registerURL: URL? {
        guard let origin = try? BaseURLNormalizer.normalizeRemoteOrigin(server) else { return nil }
        return URL(string: origin + "/register")
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if isPhone {
                        Color.clear.frame(height: 133)
                    } else {
                        Text("Sign in to Conductor")
                            .campusTextStyle(.sessionTitle)
                            .foregroundStyle(palette.color(.primaryText))
                            .padding(.bottom, 28)
                    }

                    ConductorBrandRow()
                        .padding(.bottom, isPhone ? 42 : 48)

                    VStack(alignment: .leading, spacing: 20) {
                        if Self.shouldShowServerField(serverBaseURL: server) {
                            CampusTextField(
                                title: "Server",
                                monospaced: true,
                                text: $server,
                                prompt: "https://conductor.example.com",
                                keyboardType: .URL,
                                autocorrectionType: .no,
                                autocapitalizationType: UITextAutocapitalizationType.none,
                                textContentType: .URL
                            )
                        }
                        CampusTextField(
                            title: "Email",
                            text: $email,
                            prompt: "ada@example.com",
                            keyboardType: .emailAddress,
                            autocorrectionType: .no,
                            autocapitalizationType: UITextAutocapitalizationType.none,
                            textContentType: .emailAddress
                        )
                        CampusTextField(
                            title: "Password",
                            text: $password,
                            prompt: "Password",
                            autocorrectionType: .no,
                            autocapitalizationType: UITextAutocapitalizationType.none,
                            textContentType: .password,
                            isSecure: true
                        )
                    }

                    Text("Your account token is stored in the device Keychain.")
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.secondaryText))
                        .padding(.top, 30)

                    if let registerURL {
                        Link("No account yet? Create one on the conductor website.", destination: registerURL)
                            .campusTextStyle(.control)
                            .foregroundStyle(palette.color(.activeText))
                            .padding(.top, 16)
                    } else {
                        Text("No account yet? Enter the Conductor server to open its account website.")
                            .campusTextStyle(.control)
                            .foregroundStyle(palette.color(.activeText))
                            .padding(.top, 16)
                    }

                    if let failureText {
                        CampusErrorBanner(title: failureText)
                            .padding(.top, 24)
                    }
                }
                .frame(maxWidth: 540, alignment: .leading)
                .padding(.horizontal, 16)
                .padding(.bottom, 100)
                .frame(maxWidth: .infinity)
            }
            .scrollIndicators(.hidden)

        }
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("Sign in to Conductor")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .campusNavigationBarHidden(isPhone)
        .conductorBottomBar(isBusy: isBusy, title: "Sign in") {
            Task { await signIn() }
        }
    }

    private var isPhone: Bool {
        UIDevice.current.userInterfaceIdiom == .phone
    }

    static func initialServerBaseURL(
        savedServerBaseURL: String?,
        suggestedServerBaseURL: String?
    ) -> String {
        savedServerBaseURL ?? suggestedServerBaseURL ?? ""
    }

    static func shouldShowServerField(serverBaseURL: String) -> Bool {
        serverBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func signIn() async {
        guard !isBusy else { return }
        isBusy = true
        failureText = nil
        do {
            // The manager runs the switch (exchange → remove the previous
            // account's records atomically → commit) with a rollback of
            // the records when the commit fails; every failure leaves the
            // previous account and its records intact for a retry.
            try await manager.conductorSignIn(
                email: email, password: password, serverBaseURL: server
            )
            onSignedIn?()
        } catch {
            failureText = error.requestMessage
        }
        isBusy = false
    }
}

/// A separate sign-in form for Settings. The navigation stack supplies the
/// standard back button, including while the keyboard is open.
struct ConductorSettingsSignInView: View {
    @ObservedObject var account: ConductorAccountStore
    @ObservedObject var manager: ConnectionManager
    @State private var server: String
    @State private var email: String
    @State private var password = ""
    @State private var isBusy = false
    @State private var failureText: String?

    init(account: ConductorAccountStore, manager: ConnectionManager) {
        self.account = account
        self.manager = manager
        _server = State(initialValue: account.account?.serverBaseURL ?? "")
        _email = State(initialValue: account.account?.email ?? "")
    }

    var body: some View {
        Form {
            Section("Conductor server") {
                TextField("Server URL", text: $server)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .textContentType(.URL)
            }
            Section {
                TextField("Email", text: $email)
                    .keyboardType(.emailAddress)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .textContentType(.emailAddress)
                SecureField("Password", text: $password)
                    .textContentType(.password)
            } header: {
                Text("Account")
            } footer: {
                Text("Your account token is stored in the device Keychain.")
            }
            Section {
                Button {
                    Task { await signIn() }
                } label: {
                    if isBusy {
                        ProgressView()
                            .frame(maxWidth: .infinity)
                    } else {
                        Text("Sign in")
                            .frame(maxWidth: .infinity)
                    }
                }
                .disabled(isBusy)
            }
            if let failureText {
                Section {
                    Text(failureText)
                        .foregroundStyle(.red)
                }
            }
        }
        .navigationTitle("Sign in to Conductor")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func signIn() async {
        guard !isBusy else { return }
        isBusy = true
        failureText = nil
        defer { isBusy = false }
        do {
            try await manager.conductorSignIn(
                email: email,
                password: password,
                serverBaseURL: server
            )
        } catch {
            failureText = error.requestMessage
        }
    }
}
