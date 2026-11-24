import Foundation
import SwiftUI

/// The app-wide object graph handed to the screens: the connection manager,
/// the conductor account store, the draft and recent-directory stores, the
/// attachment uploader, the appearance store and its server-skin model, the
/// Pad preferences, and the in-app web pages. One instance lives for the
/// app's lifetime, so drafts and directory suggestions survive navigation,
/// the upload session is shared, and both devices resolve the same skins.
@MainActor
final class AppServices: ObservableObject {
    let manager: ConnectionManager
    /// The signed-in conductor account (token in the Keychain); remote
    /// service records resolve their bearer token from it.
    let conductor: ConductorAccountStore
    let draftStore: DraftStore
    let recentWorkdirs: RecentWorkdirStore
    let uploader: AttachmentUploader
    /// Device-wide appearance and bar-collapse state. Named for its origin
    /// on the Pad shell; the phone container reads the same appearance
    /// choice (design §4.1 — one Graphite/Silver chrome on both devices).
    let padPreferences: PadPreferencesStore
    /// The custom-skin list of the active server, shared by the shell's
    /// palette resolution and the Settings Appearance page.
    let appearanceModel: AppearanceModel
    /// The in-app web pages (design §4.4): one store for the app's
    /// lifetime, shown by the window-root overlay on both devices.
    let webPages: WebPageStore

    init(
        manager: ConnectionManager,
        conductor: ConductorAccountStore,
        draftStore: DraftStore,
        recentWorkdirs: RecentWorkdirStore,
        uploader: AttachmentUploader,
        padPreferences: PadPreferencesStore,
        webPages: WebPageStore
    ) {
        self.manager = manager
        self.conductor = conductor
        self.draftStore = draftStore
        self.recentWorkdirs = recentWorkdirs
        self.uploader = uploader
        self.padPreferences = padPreferences
        self.appearanceModel = AppearanceModel(manager: manager, preferences: padPreferences)
        self.webPages = webPages
    }

    static func standard() -> AppServices {
        let conductor = ConductorAccountStore.standard()
        return AppServices(
            manager: ConnectionManager.standard(conductorAccount: conductor),
            conductor: conductor,
            draftStore: DraftStore(),
            recentWorkdirs: RecentWorkdirStore(),
            uploader: AttachmentUploader(),
            padPreferences: PadPreferencesStore(),
            webPages: WebPageStore()
        )
    }
}

extension EnvironmentValues {
    @Entry var services: AppServices? = nil
}
