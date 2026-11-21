import SwiftUI
import UIKit

/// App entry point. One universal target serves both devices; the device
/// selects the page container (Phone or Pad) at launch. Both containers
/// receive the same services object, so records, credentials, drafts and
/// the upload session are shared by construction.
@main
struct CMajorApp: App {
    @StateObject private var services = AppServices.standard()

    var body: some Scene {
        WindowGroup {
            Group {
                if UIDevice.current.userInterfaceIdiom == .pad {
                    PadRootView(services: services)
                } else {
                    PhoneRootView(services: services)
                }
            }
            .environmentObject(services)
        }
    }
}
