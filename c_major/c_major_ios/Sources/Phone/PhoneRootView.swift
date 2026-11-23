import SwiftUI

/// iPhone page container (design §5 `PhoneNavigation`). The session home is
/// the root; the new-session page and the message console push onto this
/// stack. Listens for the created-session notification so a first send from
/// the blank draft hands over to the new session's console.
///
/// `initialSessionID` seeds the console with a session selected elsewhere —
/// the iPad shell hands its open session over when the window narrows, so
/// the iPhone structure reopens the same session instead of the home list
/// (design §3.3). `onConsoleSessionChange` reports every selection change
/// back, so the Pad shell keeps following the session while the window is
/// narrow and reopens the right one when it widens again.
struct PhoneRootView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    @State private var consoleSessionID: String?
    private let onConsoleSessionChange: ((String?) -> Void)?

    init(
        services: AppServices,
        initialSessionID: String? = nil,
        onConsoleSessionChange: ((String?) -> Void)? = nil
    ) {
        _manager = ObservedObject(wrappedValue: services.manager)
        _consoleSessionID = State(initialValue: initialSessionID)
        self.onConsoleSessionChange = onConsoleSessionChange
    }

    var body: some View {
        NavigationStack {
            RootView(manager: manager, conductor: services.conductor, onOpenSession: { sessionID in
                // Row taps push through the session home's own destination;
                // only the container sync happens here (setting this view's
                // consoleSessionID too would push a second console).
                onConsoleSessionChange?(sessionID)
            })
            .navigationDestination(isPresented: Binding(
                get: { consoleSessionID != nil },
                set: { if !$0 { consoleSessionID = nil } }
            )) {
                if let sessionID = consoleSessionID, let server = manager.activeServer {
                    SessionConsoleView(
                        server: server,
                        credential: manager.credential(for: server),
                        sessionID: sessionID,
                        draftStore: services.draftStore,
                        uploader: services.uploader
                    )
                }
            }
        }
        .onChange(of: consoleSessionID) { sessionID in
            onConsoleSessionChange?(sessionID)
        }
        .onChange(of: manager.activeServer?.id) { _ in
            // Sessions belong to their server: while narrow, a server
            // switch must close the pushed console — its view pairs the
            // session with `manager.activeServer`, which is now a different
            // server.
            consoleSessionID = nil
        }
        .onReceive(NotificationCenter.default.publisher(for: .openCreatedSession)) { notification in
            guard let sessionID = notification.userInfo?["sessionID"] as? String else { return }
            consoleSessionID = sessionID
        }
    }
}
