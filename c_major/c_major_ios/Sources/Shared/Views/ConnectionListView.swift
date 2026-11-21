import SwiftUI

/// Connection management (design §3.1): add, edit, delete and choose the
/// active server. Deleting removes only this device's record and Keychain
/// entry — no server-side deletion, sessions untouched.
struct ConnectionListView: View {
    @ObservedObject var manager: ConnectionManager
    @Environment(\.dismiss) private var dismiss

    @State private var showingAddForm = false
    @State private var editingServer: ServerConnection?
    @State private var deleteCandidate: ServerConnection?

    var body: some View {
        List {
            ForEach(manager.servers) { server in
                row(for: server)
            }
        }
        .overlay {
            if manager.servers.isEmpty {
                ContentUnavailableView(
                    "No servers",
                    systemImage: "server.rack",
                    description: Text("Add a server to connect.")
                )
            }
        }
        .navigationTitle("Servers")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button("Done") { dismiss() }
            }
            ToolbarItem(placement: .primaryAction) {
                Button {
                    showingAddForm = true
                } label: {
                    Image(systemName: "plus")
                }
                .accessibilityLabel("Add server")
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
            "Delete server",
            isPresented: Binding(
                get: { deleteCandidate != nil },
                set: { if !$0 { deleteCandidate = nil } }
            ),
            titleVisibility: .visible,
            presenting: deleteCandidate
        ) { candidate in
            Button("Delete “\(candidate.name)”?", role: .destructive) {
                try? manager.deleteConnection(id: candidate.id)
            }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("Only this device's connection record and its stored credential are removed. Sessions on the server are not touched.")
        }
        .onChange(of: manager.servers.isEmpty) { _, isEmpty in
            // Deleting the last server returns to the first-launch form;
            // close this list so the form is visible.
            if isEmpty { dismiss() }
        }
    }

    @ViewBuilder
    private func row(for server: ServerConnection) -> some View {
        let isActive = manager.activeServer?.id == server.id
        Button {
            if !isActive {
                try? manager.selectActive(id: server.id)
            }
        } label: {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text(server.name)
                        .font(.body)
                    Text(server.baseURL)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Text(server.authKind.label)
                        .font(.caption)
                        .foregroundStyle(.tertiary)
                }
                Spacer()
                if isActive {
                    Image(systemName: "checkmark")
                        .foregroundStyle(.tint)
                        .accessibilityLabel("Active server")
                }
            }
        }
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button(role: .destructive) {
                deleteCandidate = server
            } label: {
                Label("Delete", systemImage: "trash")
            }
            Button {
                editingServer = server
            } label: {
                Label("Edit", systemImage: "pencil")
            }
            .tint(.blue)
        }
    }
}
