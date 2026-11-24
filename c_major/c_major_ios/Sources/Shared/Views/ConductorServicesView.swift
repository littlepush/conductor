import SwiftUI

/// The account's service list (N3, N3.1, N3.2): one row per service with
/// its live status, the last connection time and the Add/Added action.
/// Adding a service saves it as a connection record with the service's
/// `app_base_url`; requests through that record carry the conductor
/// account token and use the `/p/{service_id}` prefix. An expired token
/// shows the banner, dims the rows and swaps the bottom action for
/// "Sign in again" (the flow root switches back to the sign-in page).
struct ConductorServicesView: View {
    @ObservedObject var account: ConductorAccountStore
    @ObservedObject var manager: ConnectionManager
    let onSignInAgain: () -> Void

    /// Starts true so the empty state never flashes before the first load
    /// completes (the task kicks off on appear).
    @State private var isLoading = true
    @State private var failureText: String?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.skinPalette) private var palette

    var body: some View {
        Group {
            if account.services.isEmpty && canShowEmptyState {
                emptyState
            } else {
                serviceList
            }
        }
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .safeAreaInset(edge: .bottom) {
            bottomAction
        }
        .task {
            await refresh()
        }
    }

    /// The empty state appears only when the list really is empty — not
    /// while loading, not on failures, not with an expired session (those
    /// keep their banner instead, N3.2).
    private var canShowEmptyState: Bool {
        !isLoading && failureText == nil && !account.isExpired
    }

    @ViewBuilder
    private var bottomAction: some View {
        switch ConductorServicesBottomAction.resolve(
            isExpired: account.isExpired,
            hasServices: !account.services.isEmpty
        ) {
        case .none:
            EmptyView()
        case .done:
            HStack {
                Spacer()
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "checkmark")
                        .font(.system(size: 20, weight: .medium))
                        .foregroundStyle(palette.color(.primaryText))
                        .frame(
                            width: CampusControlMetrics.touchTarget,
                            height: CampusControlMetrics.touchTarget
                        )
                        .background(
                            Circle().fill(palette.color(.controlBackground))
                        )
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Done")
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(palette.color(.contentBackground))
        case .signInAgain:
            CampusButton(
                title: "Sign in again",
                systemImage: "rectangle.portrait.and.arrow.forward",
                style: .primary
            ) {
                onSignInAgain()
                dismiss()
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(palette.color(.contentBackground))
        }
    }

    private var serviceList: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
            Text("Your services")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.primaryText))
                .padding(.bottom, 30)

            if account.isExpired {
                Text("Your session expired. Sign in again.")
                    .campusTextStyle(.control)
                    .foregroundStyle(palette.color(.waiting))
                    .padding(.horizontal, 12)
                    .frame(maxWidth: .infinity, minHeight: 40, alignment: .leading)
                    .background(
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .fill(palette.color(.waiting).opacity(0.18))
                    )
                    .padding(.bottom, 18)
            }

            CampusSectionHeader(title: "Services")
                .padding(.bottom, 8)
            VStack(spacing: 8) {
                ForEach(account.services) { service in
                    row(service)
                }
            }

            Text("Added services use your conductor account token.")
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.secondaryText))
                .padding(.top, 20)

            if let failureText {
                CampusErrorBanner(title: failureText)
                    .padding(.top, 20)
            }
            }
            .frame(maxWidth: 640, alignment: .leading)
            .padding(.horizontal, 16)
            .padding(.bottom, 100)
            .frame(maxWidth: .infinity)
        }
        .scrollIndicators(.hidden)
        .refreshable {
            await refresh()
        }
    }

    @ViewBuilder
    private func row(_ service: ConductorService) -> some View {
        let isAdded = manager.remoteServiceRecord(id: service.id) != nil
        HStack(spacing: 10) {
            Circle()
                .fill(service.online ? palette.color(.success) : palette.color(.metadataText))
                .frame(width: 7, height: 7)
                .accessibilityLabel(service.online ? "Online" : "Offline")
            VStack(alignment: .leading, spacing: 2) {
                Text(service.name)
                    .campusTextStyle(.control)
                    .foregroundStyle(palette.color(.primaryText))
                Text(lastConnectedText(service))
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
            }
            Spacer()
            if isAdded {
                Text("Added")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.success))
            } else {
                Button {
                    add(service)
                } label: {
                    Image(systemName: "plus")
                        .font(.system(size: 20, weight: .regular))
                        .foregroundStyle(palette.color(.primaryText))
                        .frame(width: 44, height: 44)
                        .overlay(Circle().stroke(palette.color(.metadataText), lineWidth: 1))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Add \(service.name)")
            }
        }
        .padding(.horizontal, 16)
        .frame(minHeight: 48)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(palette.color(.controlBackground))
        )
        .opacity(account.isExpired ? 0.48 : 1)
        .allowsHitTesting(!account.isExpired)
    }

    private func lastConnectedText(_ service: ConductorService) -> String {
        guard let date = service.lastSeenDate else {
            return "Not connected yet"
        }
        let formatted = date.formatted(.dateTime.month(.abbreviated).day().hour().minute())
        return "Last connected \(formatted)"
    }

    private var emptyState: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Your services")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.primaryText))
                .padding(.horizontal, 16)
            Text("Conductor")
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.primaryText))
                .padding(.top, 34)
                .padding(.leading, 72)
            Spacer()
            VStack(spacing: 12) {
                ConductorMark(size: 40)
                Text("No services yet")
                    .campusTextStyle(.control)
                    .foregroundStyle(palette.color(.primaryText))
                Text("Sign in on a podium with the same account.\nYour services appear here once they connect.")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .multilineTextAlignment(.center)
            }
            .frame(maxWidth: .infinity)
            Spacer()
        }
        .padding(.bottom, 70)
    }

    private func refresh() async {
        isLoading = true
        failureText = nil
        await account.loadServices()
        if !account.isExpired, let loadError = account.loadError {
            failureText = loadError
        }
        isLoading = false
    }

    private func add(_ service: ConductorService) {
        do {
            try manager.addRemoteService(service)
        } catch {
            failureText = error.localizedDescription
        }
    }
}

enum ConductorServicesBottomAction: Equatable {
    case none
    case done
    case signInAgain

    static func resolve(isExpired: Bool, hasServices: Bool) -> Self {
        if isExpired { return .signInAgain }
        return hasServices ? .done : .none
    }
}
