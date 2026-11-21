import SwiftUI

/// iPhone page container (design §5 `PhoneNavigation`). The session home is
/// the root; the new-session page and the message console push onto this
/// stack. Listens for the created-session notification so a first send from
/// the blank draft hands over to the new session's console.
struct PhoneRootView: View {
    @EnvironmentObject private var services: AppServices
    @ObservedObject var manager: ConnectionManager
    @State private var consoleSessionID: String?

    init(services: AppServices) {
        _manager = ObservedObject(wrappedValue: services.manager)
    }

    var body: some View {
        NavigationStack {
            RootView(manager: manager)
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
        .onReceive(NotificationCenter.default.publisher(for: .openCreatedSession)) { notification in
            guard let sessionID = notification.userInfo?["sessionID"] as? String else { return }
            consoleSessionID = sessionID
        }
    }
}
