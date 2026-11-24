import SwiftUI

/// The Servers section (settings/03–05 of the 2026-11 boards): the saved
/// connections list with the active pill per row, the connection form as an
/// in-place sub-page, and the remove confirmation. Deleting removes only
/// this device's record and Keychain entry.
struct ServersPage: View {
    @ObservedObject var manager: ConnectionManager
    @Binding var detailTitle: String?

    /// The in-place sub-page state. `add` shows the form for a new server,
    /// `edit` for a saved one, `remove` the confirmation; nil shows the
    /// list. The Settings shell has no navigation stack, so the section
    /// owns this state and swaps the content itself.
    enum SubPage: Equatable {
        case list
        case add
        case edit(UUID)
        case remove(UUID)
    }

    @State private var subPage: SubPage = .list

    var body: some View {
        Group {
            switch subPage {
            case .list:
                listPage
            case .add:
                ServerConnectionForm(manager: manager, existing: nil, onDone: {
                    subPage = .list
                }, onRemove: nil)
            case .edit(let id):
                editPage(id: id)
            case .remove(let id):
                removePage(id: id)
            }
        }
        .onChange(of: subPage, initial: true) { _, page in
            switch page {
            case .list:
                detailTitle = nil
            case .add, .edit(_):
                detailTitle = "Server connection"
            case .remove(_):
                detailTitle = "Remove server"
            }
        }
    }

    /// The edit form for one saved server, or back to the list when the
    /// record is already gone (removed by another surface).
    @ViewBuilder
    private func editPage(id: UUID) -> some View {
        if let server = manager.servers.first(where: { $0.id == id }) {
            ServerConnectionForm(manager: manager, existing: server, onDone: {
                subPage = .list
            }, onRemove: {
                subPage = .remove(id)
            })
        } else {
            listPage
        }
    }

    /// The remove confirmation for one saved server, or back to the list
    /// when the record is already gone.
    @ViewBuilder
    private func removePage(id: UUID) -> some View {
        if let server = manager.servers.first(where: { $0.id == id }) {
            RemoveServerPage(manager: manager, server: server) {
                subPage = .list
            }
        } else {
            listPage
        }
    }

    @Environment(\.skinPalette) private var palette

    private var listPage: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(alignment: .center) {
                GlassSectionHeader(title: "Saved connections")
                Spacer()
                GlassPillButton(
                    title: "Add server",
                    systemImage: "plus",
                    style: .primary
                ) {
                    subPage = .add
                }
                .frame(width: 150)
            }
            VStack(alignment: .leading, spacing: 0) {
                ForEach(manager.servers) { server in
                    row(server)
                    if server.id != manager.servers.last?.id {
                        Rectangle()
                            .fill(palette.color(.borderSubtle))
                            .frame(height: 1)
                    }
                }
            }
            if manager.servers.isEmpty {
                Text("No saved connections yet.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textDim))
            }
            Text("Connections and credentials are stored on this device. Open a server to edit its address or authentication.")
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.textSecondary))
            Spacer()
        }
        .padding(.top, 8)
    }

    private func row(_ server: ServerConnection) -> some View {
        let isActive = manager.activeServer?.id == server.id
        return HStack(spacing: 14) {
            Button {
                subPage = .edit(server.id)
            } label: {
                HStack(spacing: 14) {
                    Image(systemName: "server.rack")
                        .font(.system(size: 15))
                        .foregroundStyle(palette.color(.textSecondary))
                        .frame(width: 22)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(server.displayName)
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(palette.color(.textPrimary))
                        Text(server.baseURL)
                            .font(.system(size: 13, design: .monospaced))
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                    Spacer()
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Edit \(server.displayName)")
            Text(server.authKind.label)
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.textSecondary))
            CampusButton(
                title: isActive ? "Active" : "Use server",
                systemImage: isActive ? "checkmark" : nil
            ) {
                if !isActive {
                    select(server)
                }
            }
            .frame(width: 140)
            .disabled(isActive)
            .accessibilityLabel(isActive ? "\(server.displayName) is active" : "Use \(server.displayName)")
        }
        .padding(.vertical, 14)
    }

    private func select(_ server: ServerConnection) {
        do {
            try manager.selectActive(id: server.id)
        } catch {
            // The row keeps its state; the pill tap simply did nothing.
        }
    }
}

/// The connection form sub-page (settings/04): the address fields, the
/// authentication segmented control, the three-step checklist and the
/// footer actions. The same view model drives the shared form, so the
/// three-step test, the credential rules and the keep-stored-credential
/// behavior stay identical across both devices.
struct ServerConnectionForm: View {
    @ObservedObject var manager: ConnectionManager
    let existing: ServerConnection?
    let onDone: () -> Void
    /// Routes to the remove confirmation; set only in edit mode.
    let onRemove: (() -> Void)?

    @StateObject private var model: ConnectionFormViewModel

    init(
        manager: ConnectionManager,
        existing: ServerConnection?,
        onDone: @escaping () -> Void,
        onRemove: (() -> Void)? = nil
    ) {
        self.manager = manager
        self.existing = existing
        self.onDone = onDone
        self.onRemove = onRemove
        _model = StateObject(wrappedValue: ConnectionFormViewModel(
            mode: existing.map { ConnectionFormMode.edit($0) } ?? .create,
            manager: manager,
            onSaved: onDone
        ))
    }

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            GlassTextField(title: "Server name", text: $model.fields.name, prompt: "Name (optional)")
            GlassTextField(title: "Server address", monospaced: true, text: $model.fields.address, prompt: "https://host:port")
            authSection
            switch model.fields.authKind {
            case .none:
                EmptyView()
            case .token, .accountToken:
                GlassTextField(title: "API token", text: $model.fields.token, prompt: tokenPrompt)
            case .basic:
                GlassTextField(title: "Username", text: $model.fields.username, prompt: "Username")
                GlassTextField(title: "Password", text: $model.fields.password, prompt: passwordPrompt)
            }
            if model.isEditingStoredCredential {
                Text("Leave the credential blank to keep the stored one.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
            if model.showsPlaintextTransportWarning {
                GlassErrorBanner(
                    title: "This address uses HTTP, so the token or password would travel unencrypted.",
                    detail: "Use https:// if the server supports it."
                )
            }
            checklist
            if let failure = model.failureText {
                GlassErrorBanner(title: failure)
            }
            footer
            Spacer()
        }
        .padding(.top, 8)
        .onDisappear {
            // Leaving the form stops a still-running test: the requests are
            // no longer needed and must not save a record in the background.
            model.cancel()
        }
    }

    private var tokenPrompt: String { existing == nil ? "API token" : "" }
    private var passwordPrompt: String { existing == nil ? "Password" : "Keep current password" }

    private var authSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Authentication")
                .font(.system(size: 15, weight: .bold))
                .foregroundStyle(palette.color(.textPrimary))
            GlassSegmentedControl(
                options: AuthKind.directChoices,
                title: { $0.label },
                selection: Binding(
                    get: { model.fields.authKind },
                    set: { model.fields.authKind = $0 }
                )
            )
        }
    }

    /// The three-step checklist (settings/04): each step shows a check once
    /// it passed, a spinner while running and a dim mark before it starts.
    /// Steps run in order; a step before the running one has passed.
    private var checklist: some View {
        VStack(alignment: .leading, spacing: 14) {
            stepRow(.health, title: "Server health", passLabel: "Connected")
            stepRow(.credentials, title: "Opened sessions", passLabel: "Accessible")
            stepRow(.websocket, title: "WebSocket subscription", passLabel: "Ready")
        }
        .padding(.top, 6)
    }

    private func stepRow(_ step: ConnectionTestStep, title: String, passLabel: String) -> some View {
        let index = ConnectionTestStep.allCases.firstIndex(of: step) ?? 0
        let state: StepState
        switch model.progress {
        case .idle:
            state = .pending
        case .running(let running):
            if running == step {
                state = .running
            } else if (ConnectionTestStep.allCases.firstIndex(of: running) ?? 0) > index {
                state = .passed
            } else {
                state = .pending
            }
        case .success:
            state = .passed
        }
        return HStack {
            HStack(spacing: 10) {
                switch state {
                case .passed:
                    Image(systemName: "checkmark")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(palette.color(.ok))
                case .running:
                    ProgressView()
                        .controlSize(.small)
                case .pending:
                    Image(systemName: "circle")
                        .font(.system(size: 12))
                        .foregroundStyle(palette.color(.textDim))
                }
                Text(title)
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(palette.color(.textPrimary))
            }
            Spacer()
            if state == .passed {
                Text(passLabel)
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .accessibilityElement(children: .combine)
    }

    private enum StepState { case pending, running, passed }

    private var footer: some View {
        HStack {
            if existing != nil {
                GlassPillButton(title: "Remove from device", systemImage: "trash", role: .destructive) {
                    onRemove?()
                }
                // The confirmation page owns the actual deletion; this
                // button routes there.
            }
            Spacer()
            GlassPillButton(
                title: "Test and save",
                systemImage: "square.and.arrow.down",
                style: .primary,
                isLoading: model.isBusy
            ) {
                model.startTestAndSave()
            }
            .disabled(model.flowInFlight)
        }
        .padding(.top, 10)
    }
}

/// The remove confirmation (settings/05): the question, the consequence and
/// the close/remove actions. Removing takes only this device's record and
/// credential — server data stays untouched.
struct RemoveServerPage: View {
    @ObservedObject var manager: ConnectionManager
    let server: ServerConnection
    let onDone: () -> Void

    @State private var failureText: String?
    @State private var isRemoving = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("Remove \(server.displayName)?")
                .font(.system(size: 17, weight: .bold))
                .foregroundStyle(palette.color(.textPrimary))
                .padding(.top, 8)
            Text("Removing this server deletes the connection record and the Keychain credential on this device. Sessions on the server are untouched.")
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
                    title: "Remove server",
                    systemImage: "trash",
                    role: .destructive,
                    isLoading: isRemoving
                ) {
                    remove()
                }
            }
            .padding(.top, 16)
            Spacer()
        }
    }

    private func remove() {
        isRemoving = true
        defer { isRemoving = false }
        do {
            try manager.deleteConnection(id: server.id)
            onDone()
        } catch {
            failureText = error.requestMessage
        }
    }
}

/// The Providers section (settings/16): the collected provider metadata
/// table and the forced re-collect button. The list shows name, health, the
/// last collection time and the option counts.
struct ProvidersPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var providers: [ProviderMetadata] = []
    @State private var generatedAt: String?
    @State private var collecting: [String] = []
    @State private var isLoading = false
    @State private var failureText: String?

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 6) {
                    GlassSectionHeader(title: "Provider metadata")
                    Text("Refresh collects installed models, agents and skills on the server.")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                }
                Spacer()
                CampusButton(
                    title: "Refresh",
                    systemImage: "arrow.clockwise",
                    style: .primary
                ) {
                    Task { await load(refresh: true) }
                }
                .frame(width: 130)
                .disabled(isLoading || manager.activeServer == nil)
            }
            if let failureText {
                GlassErrorBanner(title: failureText)
            }
            if providers.isEmpty && isLoading {
                ProgressView().frame(maxWidth: .infinity, minHeight: 80)
            } else if providers.isEmpty {
                Text("No provider metadata collected yet. Refresh to collect.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                table
                if !collecting.isEmpty {
                    Text("Re-collecting in the background: \(collecting.joined(separator: ", "))")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
            Spacer()
        }
        .padding(.top, 8)
        .task {
            await load(refresh: false)
        }
    }

    private var table: some View {
        VStack(alignment: .leading, spacing: 0) {
            Grid(alignment: .leading, horizontalSpacing: 24, verticalSpacing: 14) {
                GridRow {
                    Text("Provider").head
                    Text("Status").head
                    Text("Collected").head
                    Text("Models / Agents / Skills").head
                }
                ForEach(providers) { provider in
                    GridRow {
                        Text(provider.provider)
                            .font(.system(size: 14, design: .monospaced))
                            .foregroundStyle(palette.color(.textPrimary))
                        Text(provider.ok ? "Ready" : "Unavailable")
                            .font(.system(size: 13.5))
                            .foregroundStyle(palette.color(provider.ok ? .textSecondary : .warn))
                        Text(providerMetadataTimestamp(provider))
                            .font(.system(size: 13.5, design: .monospaced))
                            .foregroundStyle(palette.color(.textSecondary))
                        Text(optionCounts(provider))
                            .font(.system(size: 13.5, design: .monospaced))
                            .foregroundStyle(palette.color(.textPrimary))
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(16)
        }
    }

    private func providerMetadataTimestamp(_ provider: ProviderMetadata) -> String {
        generatedAt ?? "—"
    }

    private func optionCounts(_ provider: ProviderMetadata) -> String {
        let models = provider.models?.count ?? 0
        let agents = provider.agents?.count ?? 0
        let thoughts = provider.thoughtLevels?.count ?? 0
        return "\(models) / \(agents) / \(thoughts)"
    }

    /// `refresh=true` triggers the server's background re-collect and still
    /// returns the current assembled data; fresh data arrives via frames.
    private func load(refresh: Bool) async {
        guard let server = manager.activeServer else { return }
        isLoading = true
        failureText = nil
        defer { isLoading = false }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        let client = PodiumClient(baseURL: base, auth: credential, timeout: 15)
        do {
            var query: [String: String] = [:]
            if refresh {
                query["refresh"] = "true"
            }
            let response: ProvidersMetadataResponse = try await client.get(
                "/api/providers/metadata", query: query
            )
            providers = response.providers
            generatedAt = response.generatedAt
            collecting = response.collecting ?? []
        } catch {
            failureText = error.requestMessage
        }
    }
}

extension Text {
    /// The small column head used by the settings tables.
    var head: some View {
        self
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(Color.secondary)
    }
}
