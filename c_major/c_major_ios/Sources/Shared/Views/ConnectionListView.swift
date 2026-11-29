import SwiftUI

/// Connection management (design §3.1): add, edit, delete and choose the
/// active server. Deleting removes only this device's record and Keychain
/// entry — no server-side deletion, sessions untouched.
struct ConnectionListView: View {
    @ObservedObject var manager: ConnectionManager
    /// The conductor account store (app-wide); it drives the Conductor
    /// section's label and its pushed flow.
    @ObservedObject var conductor: ConductorAccountStore
    var showsDoneButton = true
    var usesSettingsSignIn = false
    @Environment(\.dismiss) private var dismiss
    @Environment(\.skinPalette) private var palette

    @State private var showingAddForm = false
    @State private var editingServer: ServerConnection?
    @State private var deleteCandidate: ServerConnection?
    /// Set when delete or select fails, shown in an alert so the user can
    /// tell the operation did not go through.
    @State private var failureText: String?

    var body: some View {
        List {
            ForEach(manager.servers) { server in
                row(for: server)
            }
            if manager.servers.isEmpty {
                Section {
                    Label {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("No servers")
                            Text(usesSettingsSignIn
                                ? "Add a server to connect."
                                : "Add a server to connect. A conductor service can be added from the Conductor section below once you are signed in.")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    } icon: {
                        Image(systemName: "server.rack")
                    }
                }
            }
            if !usesSettingsSignIn {
                conductorSection
            }
        }
        .navigationTitle("Servers")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbar {
            if showsDoneButton {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") { dismiss() }
                }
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
                ConnectionFormView(mode: .create, manager: manager, onSaved: {
                    showingAddForm = false
                })
            }
        }
        .sheet(item: $editingServer) { server in
            NavigationStack {
                ConnectionFormView(mode: .edit(server), manager: manager, onSaved: {
                    editingServer = nil
                })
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
                do {
                    try manager.deleteConnection(id: candidate.id)
                } catch {
                    failureText = error.localizedDescription
                }
            }
            Button("Cancel", role: .cancel) {}
        } message: { candidate in
            Text(candidate.remoteServiceID == nil
                ? "Only this device's connection record and its stored credential are removed. Sessions on the server are not touched."
                : "The service is removed from this device only. It stays in your conductor account and can be added again.")
        }
        .alert(
            "The operation failed",
            isPresented: Binding(
                get: { failureText != nil },
                set: { if !$0 { failureText = nil } }
            )
        ) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(failureText ?? "")
        }
        .onChange(of: manager.servers.isEmpty) { _, isEmpty in
            // Deleting the last server returns to the first-launch form;
            // close this list so the form is visible.
            if isEmpty && showsDoneButton { dismiss() }
        }
    }

    /// The Conductor entry (N1/N2 arrive here from "Connections"): one row
    /// that pushes the account flow. The label names the page it opens.
    private var conductorSection: some View {
        Section("Conductor") {
            NavigationLink {
                ConductorFlowView(
                    account: conductor,
                    manager: manager,
                    usesSettingsSignIn: usesSettingsSignIn
                )
            } label: {
                HStack {
                    Image(systemName: "figure.conducting")
                        .accessibilityHidden(true)
                    Text(conductor.needsSignIn ? "Sign in to Conductor" : "Conductor account")
                }
            }
        }
    }

    @ViewBuilder
    private func row(for server: ServerConnection) -> some View {
        let isActive = manager.activeServer?.id == server.id
        Button {
            if !isActive {
                do {
                    try manager.selectActive(id: server.id)
                } catch {
                    failureText = error.localizedDescription
                }
            }
        } label: {
            CampusDataRow(
                title: server.name,
                detail: "\(server.baseURL)\n\(server.authKind.label)",
                systemImage: "server.rack"
            ) {
                if isActive {
                    Image(systemName: "checkmark")
                        .foregroundStyle(palette.color(.accent))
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
            // A conductor service record is managed through the Conductor
            // flow — its address and token are not editable by hand.
            if server.remoteServiceID == nil {
                Button {
                    editingServer = server
                } label: {
                    Label("Edit", systemImage: "pencil")
                }
                .tint(palette.color(.info))
            }
        }
    }
}
