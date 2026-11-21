import SwiftUI
import UIKit

/// App entry point. One universal target serves both devices; the device
/// selects the page container (Phone or Pad) at launch. Both containers
/// receive the same `ConnectionManager`, so records, credentials and the
/// active server are shared by construction.
@main
struct CMajorApp: App {
    @StateObject private var manager = ConnectionManager.standard()

    var body: some Scene {
        WindowGroup {
            Group {
                if UIDevice.current.userInterfaceIdiom == .pad {
                    PadRootView(manager: manager)
                } else {
                    PhoneRootView(manager: manager)
                }
            }
        }
    }
}
