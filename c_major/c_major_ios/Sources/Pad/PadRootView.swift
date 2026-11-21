import SwiftUI

/// iPad page container (design §5 `PadNavigation`). Phase 4 replaces this
/// with the three-column desktop-web layout; until then the same content
/// runs inside a plain navigation stack.
struct PadRootView: View {
    @ObservedObject var manager: ConnectionManager

    var body: some View {
        NavigationStack {
            RootView(manager: manager)
        }
    }
}
