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

    /// Starts true so the empty state never flashes before the first load
    /// completes (the task kicks off on appear).
    @State private var isLoading = true
    @State private var failureText: String?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Group {
            if account.services.isEmpty && canShowEmptyState {
                emptyState
            } else {
                serviceList
            }
        }
        .navigationTitle("Your services")
        .navigationBarTitleDisplayModeOnPhone(.inline)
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

    private var serviceList: some View {
        List {
            if account.isExpired {
                Section {
                    Label {
                        Text("Your session expired. Sign in again.")
                    } icon: {
                        Image(systemName: "clock.badge.exclamationmark")
                    }
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(.orange)
                }
            }
            Section("Services") {
                ForEach(account.services) { service in
                    row(service)
                }
            }
            Section {
                Text("Added services use your conductor account token.")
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
        .listRowBackground(account.isExpired ? Color.secondary.opacity(0.06) : nil)
        .refreshable {
            await refresh()
        }
        .conductorBottomBar(title: account.isExpired ? "Sign in again" : "Done") {
            // Both actions leave the page; with an expired session the
            // flow root behind shows the sign-in form (needsSignIn).
            dismiss()
        }
    }

    @ViewBuilder
    private func row(_ service: ConductorService) -> some View {
        let isAdded = manager.remoteServiceRecord(id: service.id) != nil
        HStack(spacing: 10) {
            Circle()
                .fill(service.online ? Color.green : Color.secondary)
                .frame(width: 9, height: 9)
                .accessibilityLabel(service.online ? "Online" : "Offline")
            VStack(alignment: .leading, spacing: 2) {
                Text(service.name)
                    .font(.subheadline.weight(.medium))
                Text(lastConnectedText(service))
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            if isAdded {
                Text("Added")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                Button("Add") {
                    add(service)
                }
                .font(.footnote.weight(.semibold))
                .buttonStyle(.borderedProminent)
                .tint(.orange)
            }
        }
    }

    private func lastConnectedText(_ service: ConductorService) -> String {
        guard let date = service.lastSeenDate else {
            return "Not connected yet"
        }
        let formatted = date.formatted(.dateTime.month(.abbreviated).day().hour().minute())
        return "Last connected \(formatted)"
    }

    private var emptyState: some View {
        VStack(spacing: 12) {
            Spacer()
            Image(systemName: "figure.conducting")
                .font(.system(size: 40))
                .foregroundStyle(.secondary)
            Text("No services yet")
                .font(.headline)
            Text("Sign in on a podium with the same account.\nYour services appear here once they connect.")
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            Spacer()
        }
        .frame(maxWidth: .infinity)
        .conductorBottomBar(title: "Done") {
            dismiss()
        }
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
