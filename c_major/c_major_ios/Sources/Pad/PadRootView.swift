import SwiftUI

/// iPad page container (design §5 `PadNavigation`). Phase 4 replaces this
/// with the three-column desktop-web layout; until then the same content
/// runs inside a plain navigation stack, with the Pad composer view in the
/// console.
struct PadRootView: View {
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
