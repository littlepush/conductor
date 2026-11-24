import SwiftUI

/// The session home: the active server's sessions with search, status
/// badges, the new-session flow and the connection management entry.
/// Replaces the Phase 1 placeholder once a server exists; the first-launch
/// connection form still shows when no connection record is saved.
struct HomeView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    /// Forwarded to the session home's row taps (container sync).
    var onOpenSession: ((String) -> Void)? = nil
    var compactPadSettingsAction: (() -> Void)? = nil
    var readingPositionForSession: ((String) -> TimelineReadingPosition?)? = nil
    var onReadingPositionChanged: ((String, TimelineReadingPosition) -> Void)? = nil

    var body: some View {
        SessionHomeView(
            manager: manager,
            onOpenSession: onOpenSession,
            compactPadSettingsAction: compactPadSettingsAction,
            readingPositionForSession: readingPositionForSession,
            onReadingPositionChanged: onReadingPositionChanged
        )
    }
}

/// Chooses between the first-launch form and the home screen based on
/// whether connection records exist on this device.
struct RootView: View {
    @ObservedObject var manager: ConnectionManager
    @State private var showingServers = false
    /// The conductor account store, forwarded to the first-launch form's
    /// "Sign in to Conductor" entry.
    var conductor: ConductorAccountStore?
    /// Forwarded to the session home's row taps (container sync).
    var onOpenSession: ((String) -> Void)? = nil
    var compactPadSettingsAction: (() -> Void)? = nil
    var readingPositionForSession: ((String) -> TimelineReadingPosition?)? = nil
    var onReadingPositionChanged: ((String, TimelineReadingPosition) -> Void)? = nil

    var body: some View {
        if manager.servers.isEmpty {
            ConnectionFormView(
                mode: .firstLaunch,
                manager: manager,
                conductor: conductor,
                onFirstLaunchBack: conductor.map { _ in
                    { showingServers = true }
                }
            )
            .navigationDestination(isPresented: $showingServers) {
                if let conductor {
                    ConnectionListView(manager: manager, conductor: conductor)
                }
            }
        } else {
            HomeView(
                manager: manager,
                onOpenSession: onOpenSession,
                compactPadSettingsAction: compactPadSettingsAction,
                readingPositionForSession: readingPositionForSession,
                onReadingPositionChanged: onReadingPositionChanged
            )
        }
    }
}
