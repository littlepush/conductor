import SwiftUI

/// The Storage section (settings/25–26 of the 2026-11 boards): this
/// device's local data with per-item clear actions and a full clear. The
/// usage numbers are computed from the local stores (design §6.1/§6.2);
/// server data is never touched and is labeled as the Statistics section's
/// subject, not here.
struct StoragePage: View {
    let services: AppServices
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var manager: ConnectionManager
    @Binding var detailTitle: String?

    /// nil shows the data list; `.everything` shows the full-clear
    /// confirmation sub-page (settings/26).
    enum SubPage: Equatable {
        case list
        case everything
    }

    @State private var subPage: SubPage = .list
    @State private var failureText: String?

    var body: some View {
        Group {
            switch subPage {
            case .list:
                listPage
            case .everything:
                ClearLocalDataPage(
                    services: services,
                    preferences: preferences,
                    manager: manager,
                    onDone: { subPage = .list }
                )
            }
        }
        .onChange(of: subPage, initial: true) { _, page in
            detailTitle = page == .everything ? "Clear local data" : nil
        }
    }

    @Environment(\.skinPalette) private var palette

    private var listPage: some View {
        VStack(alignment: .leading, spacing: 18) {
            VStack(alignment: .leading, spacing: 6) {
                GlassSectionHeader(title: "On this iPad")
                Text("Manage the data kept on this device.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
            .padding(.top, 8)

            row(
                title: "Drafts",
                subtitle: "Unsent messages, selected options and local attachment references.",
                detail: draftsDetail,
                clearLabel: "Clear",
                systemImage: "trash"
            ) {
                clearDrafts()
            }
            Rectangle().fill(palette.color(.borderSubtle)).frame(height: 1)

            row(
                title: "Appearance",
                subtitle: "Local skin choices and saved sidebar positions.",
                detail: appearanceDetail,
                clearLabel: "Clear",
                systemImage: "trash"
            ) {
                clearAppearance()
            }
            Rectangle().fill(palette.color(.borderSubtle)).frame(height: 1)

            row(
                title: "Connections",
                subtitle: "Server addresses and Keychain credentials.",
                detail: connectionsDetail,
                clearLabel: "Clear",
                systemImage: "trash"
            ) {
                clearConnections()
            }

            GlassPillButton(
                title: "Delete everything local",
                systemImage: "trash",
                role: .destructive
            ) {
                subPage = .everything
            }
            .padding(.top, 16)

            if let failureText {
                GlassErrorBanner(title: failureText)
            }
            Spacer()
        }
    }

    // MARK: - Computed local usage (design §6.2)

    private var draftsDetail: String {
        let count = services.draftStore.drafts.count
        let bytes = LocalStorageMeter.fileSize(at: services.draftStore.fileLocation)
            + LocalStorageMeter.directorySize(at: services.draftStore.attachmentsRootDirectory)
        return "\(count) draft\(count == 1 ? "" : "s") · \(LocalStorageMeter.formatted(bytes: bytes))"
    }

    private var appearanceDetail: String {
        "\(LocalStorageMeter.formatted(bytes: LocalStorageMeter.fileSize(at: preferences.fileLocation)))"
    }

    private var connectionsDetail: String {
        let bytes = LocalStorageMeter.fileSize(at: manager.store.fileLocation)
        return "\(manager.servers.count) record\(manager.servers.count == 1 ? "" : "s") · \(LocalStorageMeter.formatted(bytes: bytes)) + Keychain"
    }

    // MARK: - Clear actions

    private func row(
        title: String,
        subtitle: String,
        detail: String,
        clearLabel: String,
        systemImage: String,
        onClear: @escaping () -> Void
    ) -> some View {
        HStack(alignment: .center, spacing: 14) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(palette.color(.textPrimary))
                Text(subtitle)
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
                Text(detail)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(palette.color(.textDim))
            }
            Spacer()
            GlassPillButton(title: clearLabel, systemImage: systemImage, action: onClear)
        }
        .padding(.vertical, 14)
    }

    private func clearDrafts() {
        do {
            try services.draftStore.clearAll()
            failureText = nil
        } catch {
            // The write refused: the drafts stay visible and the failure is
            // shown instead of a cleared state.
            failureText = error.requestMessage
        }
    }

    private func clearAppearance() {
        do {
            for server in manager.servers {
                try preferences.removeAll(for: server.id)
            }
            try preferences.setLeftBarCollapsed(false)
            try preferences.setRightBarCollapsed(false)
            failureText = nil
        } catch {
            // The write refused; the previous state stays visible.
            failureText = error.requestMessage
        }
    }

    private func clearConnections() {
        // Every failure is collected: a record whose delete refused stays
        // on this device, and the page names what could not be removed.
        var failures: [String] = []
        for server in manager.servers {
            do {
                try manager.deleteConnection(id: server.id)
            } catch {
                failures.append("\(server.displayName): \(error.requestMessage)")
            }
        }
        failureText = failures.isEmpty ? nil : failures.joined(separator: " · ")
    }
}

/// The full-clear confirmation (settings/26): the question, the consequence
/// and the close/delete actions. After the deletion the app returns to the
/// first-launch connection form.
private struct ClearLocalDataPage: View {
    let services: AppServices
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var manager: ConnectionManager
    let onDone: () -> Void

    @State private var failureText: String?
    @State private var isDeleting = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("Delete all local data?")
                .font(.system(size: 17, weight: .bold))
                .foregroundStyle(palette.color(.textPrimary))
                .padding(.top, 8)
            Text("This removes every connection record and credential on this device, together with drafts and appearance choices. After it finishes the app returns to the first-launch connection form. Sessions, messages, templates and statistics live on the server and are never changed from this page.")
                .font(.system(size: 14))
                .foregroundStyle(palette.color(.textSecondary))
            if let failureText {
                GlassErrorBanner(title: failureText)
            }
            HStack {
                Spacer()
                CampusButton(title: "Cancel", systemImage: nil) {
                    onDone()
                }
                GlassPillButton(
                    title: "Delete everything local",
                    systemImage: "trash",
                    role: .destructive,
                    isLoading: isDeleting
                ) {
                    deleteEverything()
                }
            }
            .padding(.top, 16)
        }
        .padding(24)
        .frame(maxWidth: 620, alignment: .leading)
        .background(GlassCardBackground(palette: palette))
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
    }

    private func deleteEverything() {
        isDeleting = true
        defer { isDeleting = false }
        // Each store is the only writer of its own file. Every failure is
        // collected and shown; the confirmation page only closes when
        // everything was removed — leftover data never reads as success.
        var failures: [String] = []
        do {
            try services.draftStore.clearAll()
        } catch {
            failures.append("Drafts: \(error.requestMessage)")
        }
        do {
            for server in manager.servers {
                try preferences.removeAll(for: server.id)
            }
            try preferences.setLeftBarCollapsed(false)
            try preferences.setRightBarCollapsed(false)
        } catch {
            failures.append("Appearance: \(error.requestMessage)")
        }
        for server in manager.servers {
            do {
                try manager.deleteConnection(id: server.id)
            } catch {
                failures.append("\(server.displayName): \(error.requestMessage)")
            }
        }
        if failures.isEmpty {
            onDone()
        } else {
            failureText = failures.joined(separator: " · ")
        }
    }
}
