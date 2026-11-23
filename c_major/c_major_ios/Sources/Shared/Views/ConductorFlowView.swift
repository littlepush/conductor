import SwiftUI

/// Routes the conductor account flow (design §8, N series boards): the
/// sign-in page while the device has no usable account token, the account
/// page once signed in. The same destination serves both entry points
/// (pushed from the connection list, or presented from the first-launch
/// form), and the swap after signing in — or after the token expired —
/// happens by state alone.
struct ConductorFlowView: View {
    @ObservedObject var account: ConductorAccountStore
    @ObservedObject var manager: ConnectionManager
    /// Presented as a sheet (first-launch entry), a Done button closes it;
    /// pushed entries navigate back instead.
    var showsDoneButton = false
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Group {
            if account.needsSignIn {
                ConductorSignInView(account: account, manager: manager)
            } else {
                ConductorAccountView(account: account, manager: manager)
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
}

/// The brand row shared by the conductor pages (N1–N3): the conducting
/// figure and the service name.
struct ConductorBrandRow: View {
    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: "figure.conducting")
                .font(.system(size: 34))
                .accessibilityHidden(true)
            Text("Conductor")
                .font(.title2.weight(.semibold))
        }
        .padding(.vertical, 4)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A labeled input row matching the boards' "label above field" shape.
struct ConductorLabeledField<Content: View>: View {
    let label: String
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
            content
        }
        .padding(.vertical, 2)
    }
}

extension View {
    /// The pinned bottom primary action the conductor pages use (N1–N3:
    /// one full-width button at the bottom edge).
    func conductorBottomBar(isBusy: Bool = false, title: String, action: @escaping () -> Void) -> some View {
        safeAreaInset(edge: .bottom) {
            Button {
                guard !isBusy else { return }
                action()
            } label: {
                HStack {
                    Spacer()
                    if isBusy {
                        ProgressView().padding(.trailing, 8)
                    }
                    Text(title)
                    Spacer()
                }
            }
            .buttonStyle(.borderedProminent)
            .tint(.orange)
            .disabled(isBusy)
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
        }
    }
}
