import Combine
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
                    systemImage: nil,
                    style: .primary
                ) {
                    subPage = .add
                }
                .frame(width: 150)
            }
            VStack(alignment: .leading, spacing: 26) {
                ForEach(manager.servers) { server in
                    row(server)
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
                    DesignIcon("DesignSymbolServerRack", size: 15)
                        .foregroundStyle(palette.color(.textSecondary))
                        .frame(width: 22)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(server.displayName)
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(palette.color(.textPrimary))
                            .fixedSize(horizontal: false, vertical: true)
                        Text(server.baseURL)
                            .font(.system(size: 13, design: .monospaced))
                            .foregroundStyle(palette.color(.textSecondary))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Edit \(server.displayName)")
            Text(server.authKind.label)
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.textSecondary))
                .fixedSize(horizontal: true, vertical: false)
            CampusButton(
                title: isActive ? "Active" : "Use server",
                systemImage: nil,
                fillsWidth: true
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
                    DesignIcon("DesignSymbolCheckmark", size: 13)
                        .foregroundStyle(palette.color(.ok))
                case .running:
                    ProgressView()
                        .controlSize(.small)
                case .pending:
                    Circle()
                        .strokeBorder(palette.color(.textDim), lineWidth: 1)
                        .frame(width: 12, height: 12)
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
                GlassPillButton(title: "Remove from device", systemImage: nil, role: .destructive) {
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
                    systemImage: nil,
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
struct ProvidersLoadResult: Sendable {
    let metadata: ProvidersMetadataResponse
    let providerList: ProviderListResponse?
}

typealias ProvidersLoader = @Sendable (
    _ server: ServerConnection,
    _ credential: PodiumCredential,
    _ refresh: Bool
) async throws -> ProvidersLoadResult

@MainActor
final class ProvidersModel: ObservableObject {
    @Published private(set) var providers: [ProviderMetadata] = []
    @Published private(set) var collectedAtByProvider: [String: String?] = [:]
    @Published private(set) var collecting: [String] = []
    @Published private(set) var isLoading = false
    @Published private(set) var failureText: String?

    private let manager: ConnectionManager
    private let loader: ProvidersLoader
    private let channelFactory: ((ServerConnection, PodiumCredential) -> SessionChannel)?
    private var boundServerID: UUID?
    private var channel: SessionChannel?
    private var consumeTask: Task<Void, Never>?
    private var serverChangeSubscription: AnyCancellable?
    private var reloadAfterSubscription = false
    private var loadGeneration = 0

    init(
        manager: ConnectionManager,
        session: URLSession = .shared,
        loader: ProvidersLoader? = nil,
        channelFactory: ((ServerConnection, PodiumCredential) -> SessionChannel)? = nil
    ) {
        self.manager = manager
        self.loader = loader ?? { server, credential, refresh in
            let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
            let client = PodiumClient(
                baseURL: base,
                auth: credential,
                timeout: 15,
                session: session
            )
            var query: [String: String] = [:]
            if refresh {
                query["refresh"] = "true"
            }
            let metadata: ProvidersMetadataResponse = try await client.get(
                "/api/providers/metadata", query: query
            )
            let providerList: ProviderListResponse? = try? await client.get("/api/providers")
            return ProvidersLoadResult(metadata: metadata, providerList: providerList)
        }
        self.channelFactory = channelFactory
        serverChangeSubscription = manager.objectWillChange.sink { [weak self] _ in
            DispatchQueue.main.async { [weak self] in
                self?.rebindIfNeeded()
            }
        }
        rebindIfNeeded()
    }

    deinit {
        consumeTask?.cancel()
        channel?.stop()
        serverChangeSubscription?.cancel()
    }

    private func rebindIfNeeded() {
        let server = manager.activeServer
        guard boundServerID != server?.id else { return }
        consumeTask?.cancel()
        consumeTask = nil
        channel?.stop()
        channel = nil
        loadGeneration += 1
        reloadAfterSubscription = false
        boundServerID = server?.id
        providers = []
        collectedAtByProvider = [:]
        collecting = []
        isLoading = false
        failureText = nil

        guard let server else { return }
        let credential = manager.credential(for: server)
        let newChannel = channelFactory.map { $0(server, credential) }
            ?? SessionChannel(server: server, credential: credential, target: .server)
        channel = newChannel
        consumeTask = Task { [weak self] in
            let stream = newChannel.events()
            for await event in stream {
                await self?.handle(event)
            }
        }
        Task { await reload() }
    }

    private func handle(_ event: SessionChannelEvent) async {
        switch event {
        case .subscribed:
            guard reloadAfterSubscription else { return }
            reloadAfterSubscription = false
            // A notification may have arrived while the connection was
            // unavailable, so reconnecting always reads the current data.
            await reload()
        case .frame(let frame):
            if case .metadataUpdated = frame {
                // The notification contains no capability data. Both endpoints
                // are reread so the table and per-provider time advance together.
                await reload()
            }
        case .disconnected:
            reloadAfterSubscription = true
        case .serverError:
            break
        }
    }

    func reload() async {
        await load(refresh: false)
    }

    func refresh() async {
        await load(refresh: true)
    }

    /// `refresh=true` starts the server's background collection and returns
    /// the current data immediately. Later `metadata_updated` notifications
    /// call this method again with `refresh=false` as each provider finishes.
    private func load(refresh: Bool) async {
        guard let server = manager.activeServer else { return }
        let serverID = server.id
        loadGeneration += 1
        let generation = loadGeneration
        isLoading = true
        failureText = nil
        defer {
            if generation == loadGeneration {
                isLoading = false
            }
        }
        let credential = manager.credential(for: server)
        do {
            let result = try await loader(server, credential, refresh)
            guard boundServerID == serverID, generation == loadGeneration else { return }
            providers = result.metadata.providers
            collectedAtByProvider = Dictionary(
                uniqueKeysWithValues: (result.providerList?.items ?? []).map {
                    ($0.provider, $0.collectedAt)
                }
            )
            collecting = result.metadata.collecting ?? []
        } catch {
            guard boundServerID == serverID, generation == loadGeneration else { return }
            failureText = error.requestMessage
        }
    }
}

struct ProvidersPage: View {
    private static let fractionalTimestampFormatter: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()
    private static let timestampFormatter = ISO8601DateFormatter()

    @ObservedObject var manager: ConnectionManager
    @StateObject private var model: ProvidersModel

    @Environment(\.skinPalette) private var palette

    init(manager: ConnectionManager) {
        self.manager = manager
        _model = StateObject(wrappedValue: ProvidersModel(manager: manager))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 6) {
                    GlassSectionHeader(title: "Provider metadata")
                    Text("Refresh collects installed models, agents and skills on \(manager.activeServer?.displayName ?? "the server").")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                }
                Spacer()
                CampusButton(
                    title: model.collecting.isEmpty ? "Refresh" : "Collecting…",
                    systemImage: nil,
                    style: .primary
                ) {
                    Task { await model.refresh() }
                }
                .frame(width: 130)
                .disabled(model.isLoading || !model.collecting.isEmpty || manager.activeServer == nil)
            }
            if let failureText = model.failureText {
                GlassErrorBanner(title: failureText)
            }
            if model.providers.isEmpty && model.isLoading {
                ProgressView().frame(maxWidth: .infinity, minHeight: 80)
            } else if model.providers.isEmpty {
                Text("No provider metadata collected yet. Refresh to collect.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                table
                if !model.collecting.isEmpty {
                    Text("Re-collecting in the background: \(model.collecting.joined(separator: ", "))")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
            Spacer()
        }
        .padding(.top, 8)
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
                ForEach(model.providers) { provider in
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
        Self.collectedLabel(
            timestamp: model.collectedAtByProvider[provider.provider] ?? nil,
            now: Date()
        )
    }

    static func collectedLabel(timestamp: String?, now: Date) -> String {
        guard
            let timestamp,
            let date = fractionalTimestampFormatter.date(from: timestamp)
                ?? timestampFormatter.date(from: timestamp)
        else {
            return "—"
        }
        let seconds = max(0, now.timeIntervalSince(date))
        if seconds < 3_600 {
            return "\(max(1, Int(seconds / 60))) min ago"
        }
        if seconds < 86_400 {
            return "\(max(1, Int(seconds / 3_600))) hr ago"
        }
        return "\(max(1, Int(seconds / 86_400))) day ago"
    }

    private func optionCounts(_ provider: ProviderMetadata) -> String {
        guard provider.ok else { return "—" }
        let models = provider.models?.count ?? 0
        let agents = provider.agents?.count ?? 0
        let skills = provider.skills?.count ?? 0
        return "\(models) / \(agents) / \(skills)"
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
