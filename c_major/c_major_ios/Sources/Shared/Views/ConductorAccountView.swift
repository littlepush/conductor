import SwiftUI

/// The conductor account page (N2): the signed-in email, the account
/// token's expiry, the entry into the service list, and sign-out. Sign-out
/// revokes the token on the conductor first — on any failure the whole
/// state stays for a retry (design §6) — then removes the saved remote
/// service records. A podium device's own login is untouched: that is the
/// podium side's session, removed only there.
struct ConductorAccountView: View {
    @ObservedObject var account: ConductorAccountStore
    @ObservedObject var manager: ConnectionManager

    @State private var isSigningOut = false
    @State private var failureText: String?

    var body: some View {
        Form {
            Section {
                ConductorBrandRow()
            }
            .listRowBackground(Color.clear)

            if let stored = account.account {
                Section {
                    ConductorLabeledField(label: "Account") {
                        Text(stored.email)
                            .textSelection(.enabled)
                    }
                    ConductorLabeledField(label: "Token") {
                        Text("Expires \(stored.tokenExpiresAt, format: .dateTime.month(.abbreviated).day().year())")
                    }
                }
            }

            Section("Services") {
                NavigationLink {
                    ConductorServicesView(account: account, manager: manager)
                } label: {
                    HStack {
                        Text("Your services")
                        Spacer()
                        Text("\(account.services.count) available")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                }
            }

            Section {
                Text("Signing out revokes this device's token and removes its saved remote services.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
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
        .navigationTitle("Conductor account")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .conductorBottomBar(isBusy: isSigningOut, title: "Sign out") {
            Task { await signOut() }
        }
        .task {
            // Refresh the service count for the "N available" row.
            await account.loadServices()
        }
    }

    private func signOut() async {
        guard !isSigningOut else { return }
        isSigningOut = true
        failureText = nil
        do {
            // Server first: any failure here leaves everything in place
            // for a retry, exactly like the podium side's sign-out rule.
            try await account.signOut()
            try manager.deleteRemoteServices()
        } catch {
            failureText = error.requestMessage
        }
        isSigningOut = false
    }
}
