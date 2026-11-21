import SwiftUI

/// The session home (design §3.1/§3.2) — Phase 1 hosts the active server
/// summary and the entry into connection management. The session list,
/// search and new-session flow land with the message-flow phase and will
/// replace the placeholder section.
struct HomeView: View {
    @ObservedObject var manager: ConnectionManager
    @State private var showingServers = false

    private var activeServer: ServerConnection? { manager.activeServer }

    var body: some View {
        List {
            if let server = activeServer {
                Section("Active server") {
                    LabeledContent("Name", value: server.name)
                    LabeledContent("Address", value: server.baseURL)
                        .textSelection(.enabled)
                    LabeledContent("Authentication", value: server.authKind.label)
                }
            }
            Section {
                Label {
                    Text("Session and message screens arrive with the next implementation phase. Use Servers to manage connections.")
                } icon: {
                    Image(systemName: "hourglass")
                }
                .font(.footnote)
                .foregroundStyle(.secondary)
            }
        }
        .navigationTitle(activeServer?.name ?? "Conductor")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button {
                    showingServers = true
                } label: {
                    Label("Servers", systemImage: "server.rack")
                }
            }
        }
        .sheet(isPresented: $showingServers) {
            NavigationStack {
                ConnectionListView(manager: manager)
            }
        }
    }
}

/// Chooses between the first-launch form and the home screen based on
/// whether connection records exist on this device.
struct RootView: View {
    @ObservedObject var manager: ConnectionManager

    var body: some View {
        if manager.servers.isEmpty {
            ConnectionFormView(mode: .firstLaunch, manager: manager)
        } else {
            HomeView(manager: manager)
        }
    }
}
