import SwiftUI

/// iPhone page container (design §5 `PhoneNavigation`). Later phases push
/// the session home, message console, file pages and terminal onto this
/// navigation stack; the connection screens are the first content it hosts.
struct PhoneRootView: View {
    @ObservedObject var manager: ConnectionManager

    var body: some View {
        NavigationStack {
            RootView(manager: manager)
        }
    }
}
