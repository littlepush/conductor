import SwiftUI

/// The session home: the active server's sessions with search, status
/// badges, the new-session flow and the connection management entry.
/// Replaces the Phase 1 placeholder once a server exists; the first-launch
/// connection form still shows when no connection record is saved.
struct HomeView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager

    var body: some View {
        SessionHomeView(manager: manager)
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
