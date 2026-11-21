import SwiftUI

/// The Servers section (web S3.2): add, edit, delete and choose the active
/// server. The same rules as the sheet entry apply — deleting removes only
/// this device's record and Keychain entry.
struct ServersPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var showingAddForm = false
    @State private var editingServer: ServerConnection?
    @State private var deleteCandidate: ServerConnection?
    @State private var failureText: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                HStack(spacing: 6) {
                    Text("SERVERS")
                        .font(.system(size: 15, weight: .bold))
                        .kerning(2)
                    Text("· \(manager.servers.count)")
                        .font(.system(size: 15))
                        .foregroundStyle(Color.accentColor)
                }
                Spacer()
                Button {
                    showingAddForm = true
                } label: {
                    Label("ADD SERVER", systemImage: "plus")
                        .font(.system(size: 10.5, weight: .semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
            }
            List(manager.servers) { server in
                row(server)
            }
            .listStyle(.inset)
            .frame(minHeight: 240)
            if let failureText {
                Label(failureText, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
        }
        .sheet(isPresented: $showingAddForm) {
            NavigationStack {
                ConnectionFormView(mode: .create, manager: manager) {
                    showingAddForm = false
                }
            }
        }
        .sheet(item: $editingServer) { server in
            NavigationStack {
                ConnectionFormView(mode: .edit(server), manager: manager) {
                    editingServer = nil
                }
            }
        }
        .confirmationDialog(
            "Delete server “\(deleteCandidate?.displayName ?? "")”?",
            isPresented: Binding(
                get: { deleteCandidate != nil },
                set: { if !$0 { deleteCandidate = nil } }
            ),
            titleVisibility: .visible
        ) {
            Button("Delete from this device", role: .destructive) {
                delete()
            }
            Button("Cancel", role: .cancel) {
                deleteCandidate = nil
            }
        } message: {
            Text("Only this device's connection record and credential are removed. Sessions on the server are untouched.")
        }
    }

    private func row(_ server: ServerConnection) -> some View {
        let isActive = manager.activeServer?.id == server.id
        return HStack(spacing: 10) {
            Image(systemName: isActive ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(isActive ? Color.accentColor : Color.secondary)
                .accessibilityLabel(isActive ? "Active server" : "Select this server")
            VStack(alignment: .leading, spacing: 2) {
                Text(server.displayName)
                    .font(.subheadline.weight(.medium))
                Text(server.baseURL)
                    .font(.caption2.monospaced())
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Text(server.authKind.label)
                .font(.caption2)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(Color.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 5))
            Button {
                editingServer = server
            } label: {
                Image(systemName: "pencil")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Edit \(server.displayName)")
            Button(role: .destructive) {
                deleteCandidate = server
            } label: {
                Image(systemName: "trash")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Delete \(server.displayName)")
        }
        .contentShape(Rectangle())
        .onTapGesture {
            select(server)
        }
    }

    private func select(_ server: ServerConnection) {
        do {
            try manager.selectActive(id: server.id)
            failureText = nil
        } catch {
            failureText = error.requestMessage
        }
    }

    private func delete() {
        guard let server = deleteCandidate else { return }
        do {
            try manager.deleteConnection(id: server.id)
            failureText = nil
        } catch {
            failureText = error.requestMessage
        }
        deleteCandidate = nil
    }
}

/// The Providers section (web S3.4): the collected provider metadata table
/// and the forced re-collect button. The list shows name, health, the last
/// collection time and the option counts.
struct ProvidersPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var providers: [ProviderMetadata] = []
    @State private var generatedAt: String?
    @State private var collecting: [String] = []
    @State private var isLoading = false
    @State private var failureText: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                HStack(spacing: 6) {
                    Text("PROVIDERS")
                        .font(.system(size: 15, weight: .bold))
                        .kerning(2)
                    Text("· \(providers.count)")
                        .font(.system(size: 15))
                        .foregroundStyle(Color.accentColor)
                }
                Spacer()
                Button {
                    Task { await load(refresh: true) }
                } label: {
                    Label(collecting.isEmpty ? "REFRESH" : "COLLECTING…", systemImage: "arrow.clockwise")
                        .font(.system(size: 10.5, weight: .semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
                .disabled(isLoading || manager.activeServer == nil)
            }
            if let failureText {
                Label(failureText, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
            if providers.isEmpty && isLoading {
                ProgressView().frame(maxWidth: .infinity, minHeight: 80)
            } else if providers.isEmpty {
                Text("No provider metadata collected yet. Use REFRESH to collect.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                table
                if !collecting.isEmpty {
                    Label(
                        "Re-collecting in the background: \(collecting.joined(separator: ", "))",
                        systemImage: "hourglass"
                    )
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                }
            }
        }
        .task {
            await load(refresh: false)
        }
    }

    private var table: some View {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 8) {
            GridRow {
                Text("PROVIDER").sectionHead
                Text("STATUS").sectionHead
                Text("COLLECTED").sectionHead
                Text("MODELS / AGENTS / SKILLS").sectionHead
            }
            ForEach(providers) { provider in
                GridRow {
                    Text(provider.provider).font(.subheadline.weight(.medium))
                    HStack(spacing: 4) {
                        Circle()
                            .fill(provider.ok ? Color.green : Color.red)
                            .frame(width: 8, height: 8)
                        Text(provider.ok ? "ok" : "error")
                            .font(.caption)
                    }
                    Text(providerMetadataTimestamp(provider))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                    Text(optionCounts(provider))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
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
    /// The small uppercase column head used by the settings tables.
    var sectionHead: some View {
        self
            .font(.system(size: 9.5, weight: .bold))
            .kerning(1.2)
            .foregroundStyle(.secondary)
    }
}
