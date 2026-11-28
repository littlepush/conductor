import SwiftUI
import UIKit

/// App entry point. One universal target serves both devices; the device
/// selects the page container (Phone or Pad) at launch. Both containers
/// receive the same services object, so records, credentials, drafts and
/// the upload session are shared by construction.
@main
struct CMajorApp: App {
    @StateObject private var services = AppServices.standard()

    init() {
        // Issue #315 T3: dragging any scroll view — the message timeline
        // above all — dismisses the keyboard interactively. Set through the
        // appearance proxy so SwiftUI-backed scroll views pick it up too;
        // the composer's text editor overrides this back to .none so
        // scrolling a long draft keeps the keyboard.
        UIScrollView.appearance().keyboardDismissMode = .interactive
    }

    var body: some Scene {
        WindowGroup {
            Group {
                #if DEBUG
                if ComponentCatalog.isRequested {
                    // Debug-only component catalog: replaces the product roots
                    // so UI tests and developers can inspect the real Campus
                    // components with fixed data (no server, no user storage).
                    ComponentCatalogView()
                } else if UIDevice.current.userInterfaceIdiom == .pad {
                    PadRootView(services: services)
                } else {
                    PhoneRootView(services: services)
                }
                #else
                if UIDevice.current.userInterfaceIdiom == .pad {
                    PadRootView(services: services)
                } else {
                    PhoneRootView(services: services)
                }
                #endif
            }
            .environmentObject(services)
            // The in-app web container overlays the window root, so both
            // devices — and the iPad's narrow-window fallback — share one
            // web page set (design §4.4).
            .overlay {
                WebOverlayHost(services: services)
            }
        }
    }
}

/// Supplies the window-level web reader with the active server's palette.
/// The phone and iPad roots set their palette inside their own subtrees, so
/// a sibling overlay cannot inherit it directly.
private struct WebOverlayHost: View {
    @ObservedObject private var manager: ConnectionManager
    @ObservedObject private var preferences: PadPreferencesStore
    @ObservedObject private var appearanceModel: AppearanceModel
    let store: WebPageStore

    init(services: AppServices) {
        _manager = ObservedObject(wrappedValue: services.manager)
        _preferences = ObservedObject(wrappedValue: services.padPreferences)
        _appearanceModel = ObservedObject(wrappedValue: services.appearanceModel)
        store = services.webPages
    }

    var body: some View {
        WebOverlayView(store: store)
            .environment(\.skinPalette, palette)
            .preferredColorScheme(palette.preferredColorScheme)
            .tint(palette.color(.accent))
    }

    private var palette: SkinPalette {
        if manager.servers.isEmpty {
            return SkinPalette(.silver)
        }
        return preferences.palette(
            for: manager.activeServer?.id,
            customSkins: appearanceModel.skins
        )
    }
}
