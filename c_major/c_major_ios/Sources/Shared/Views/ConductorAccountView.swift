import SwiftUI

/// The conductor account page (N2): the signed-in email, the account
/// token's expiry, the entry into the service list, and sign-out. Sign-out
/// removes the saved remote service records first and then revokes the
/// token on the conductor — every failure happens while the account is
/// still signed in, so the whole flow stays retryable (design §6). A
/// podium device's own login is untouched: that is the podium side's
/// session, removed only there.
struct ConductorAccountView: View {
    @ObservedObject var account: ConductorAccountStore
    @ObservedObject var manager: ConnectionManager
    let onSignInAgain: () -> Void

    @State private var isSigningOut = false
    @State private var failureText: String?
    @Environment(\.skinPalette) private var palette

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text("Conductor account")
                    .campusTextStyle(.sessionTitle)
                    .foregroundStyle(palette.color(.primaryText))
                    .padding(.bottom, 28)

                ConductorBrandRow()
                    .padding(.bottom, 48)

                if let stored = account.account {
                    VStack(alignment: .leading, spacing: 20) {
                    ConductorLabeledField(label: "Account") {
                        Text(stored.email)
                            .textSelection(.enabled)
                    }
                    ConductorLabeledField(label: "Token") {
                        Text("Expires \(stored.tokenExpiresAt, format: .dateTime.month(.abbreviated).day().year())")
                    }
                    }
                }

                CampusSectionHeader(title: "Services")
                    .padding(.top, 40)
                    .padding(.bottom, 8)

                NavigationLink {
                    ConductorServicesView(
                        account: account,
                        manager: manager,
                        onSignInAgain: onSignInAgain
                    )
                } label: {
                    HStack {
                        Text("Your services")
                            .campusTextStyle(.control)
                        Spacer()
                        Text("\(account.services.count) available")
                            .campusTextStyle(.caption)
                            .foregroundStyle(palette.color(.secondaryText))
                    }
                    .foregroundStyle(palette.color(.primaryText))
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)

                Text("Signing out revokes this device's token and removes its saved remote services.")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .padding(.top, 26)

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
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .safeAreaInset(edge: .bottom) {
            HStack {
                Spacer()
                CampusButton(
                    title: "Sign out",
                    systemImage: "rectangle.portrait.and.arrow.right",
                    style: .quiet,
                    isLoading: isSigningOut
                ) {
                    Task { await signOut() }
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(palette.color(.contentBackground))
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
            // Records first: a failed local delete leaves the account
            // signed in, so the whole flow can simply be retried. The
            // reverse order could clear the account and strand leftover
            // records with no sign-out page left to fix them. If the
            // revoke fails after the records went, the account stays for
            // a retry and the services reappear in the list once fetched.
            try manager.deleteRemoteServices()
            try await account.signOut()
        } catch {
            failureText = error.requestMessage
        }
        isSigningOut = false
    }
}
