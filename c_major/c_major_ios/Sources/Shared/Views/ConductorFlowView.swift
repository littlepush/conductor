import SwiftUI

/// Routes the conductor account flow (design §8, N series boards): a
/// device without an account starts at sign-in, while a stored account
/// keeps its account and service pages available after expiry. The user
/// can then choose "Sign in again" from the expired service list.
struct ConductorFlowView: View {
    @ObservedObject var account: ConductorAccountStore
    @ObservedObject var manager: ConnectionManager
    /// Presented as a sheet (first-launch entry), a Done button closes it;
    /// pushed entries navigate back instead.
    var showsDoneButton = false
    var usesSettingsSignIn = false
    /// Address already entered on the first connection page. Stored account
    /// data takes precedence when the user is signing in again.
    var suggestedServerBaseURL: String? = nil
    @State private var signInRequested = false
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Group {
            if Self.shouldShowSignIn(
                accountExists: account.account != nil,
                isExpired: account.isExpired,
                signInRequested: signInRequested
            ) {
                if usesSettingsSignIn {
                    ConductorSettingsSignInView(account: account, manager: manager)
                } else {
                    ConductorSignInView(
                        account: account,
                        manager: manager,
                        suggestedServerBaseURL: suggestedServerBaseURL
                    )
                }
            } else {
                ConductorAccountView(
                    account: account,
                    manager: manager,
                    onSignInAgain: { signInRequested = true }
                )
            }
        }
        .onChange(of: account.isExpired) { _, isExpired in
            if !isExpired {
                signInRequested = false
            }
        }
        .toolbar {
            if showsDoneButton {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }

    /// An expired account stays available so its retained services can be
    /// shown. The sign-in form replaces it only after the user chooses
    /// "Sign in again". A device with no account always starts at sign-in.
    static func shouldShowSignIn(
        accountExists: Bool,
        isExpired: Bool,
        signInRequested: Bool
    ) -> Bool {
        !accountExists || (isExpired && signInRequested)
    }
}

/// The brand row shared by the conductor pages (N1–N3): the conducting
/// figure and the service name.
struct ConductorBrandRow: View {
    var body: some View {
        ConductorIdentity(markSize: 44, labelSize: 22, spacing: 12)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A labeled input row matching the boards' "label above field" shape.
struct ConductorLabeledField<Content: View>: View {
    let label: String
    @ViewBuilder let content: Content

    var body: some View {
        CampusField(title: label) {
            content
                .textFieldStyle(.plain)
        }
    }
}

extension View {
    /// The pinned bottom primary action the conductor pages use (N1–N3:
    /// one full-width button at the bottom edge).
    func conductorBottomBar(isBusy: Bool = false, title: String, action: @escaping () -> Void) -> some View {
        modifier(ConductorBottomBarModifier(
            isBusy: isBusy,
            title: title,
            action: action
        ))
    }
}

private struct ConductorBottomBarModifier: ViewModifier {
    let isBusy: Bool
    let title: String
    let action: () -> Void

    @Environment(\.skinPalette) private var palette

    func body(content: Content) -> some View {
        content.safeAreaInset(edge: .bottom) {
            CampusButton(
                title: title,
                systemImage: actionSymbol,
                style: .primary,
                isLoading: isBusy
            ) {
                guard !isBusy else { return }
                action()
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(palette.color(.contentBackground))
        }
    }

    private var actionSymbol: String {
        switch title {
        case "Done": "checkmark"
        case "Sign out": "rectangle.portrait.and.arrow.right"
        default: "rectangle.portrait.and.arrow.forward"
        }
    }
}
