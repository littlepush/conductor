import Foundation
import SwiftUI

/// The app-wide object graph handed to the screens: the connection manager,
/// the draft store, the attachment uploader and the Pad appearance store.
/// One instance lives for the app's lifetime (AppEntry), so drafts survive
/// navigation and the upload session is shared.
@MainActor
final class AppServices: ObservableObject {
    let manager: ConnectionManager
    let draftStore: DraftStore
    let uploader: AttachmentUploader
    /// Device-wide appearance and bar-collapse state for the iPad shell.
    let padPreferences: PadPreferencesStore
    /// The in-app web pages (design §4.4): one store for the app's
    /// lifetime, shown by the window-root overlay on both devices.
    let webPages: WebPageStore

    init(
        manager: ConnectionManager,
        draftStore: DraftStore,
        uploader: AttachmentUploader,
        padPreferences: PadPreferencesStore,
        webPages: WebPageStore
    ) {
        self.manager = manager
        self.draftStore = draftStore
        self.uploader = uploader
        self.padPreferences = padPreferences
        self.webPages = webPages
    }

    static func standard() -> AppServices {
        AppServices(
            manager: ConnectionManager.standard(),
            draftStore: DraftStore(),
            uploader: AttachmentUploader(),
            padPreferences: PadPreferencesStore(),
            webPages: WebPageStore()
        )
    }
}

extension EnvironmentValues {
    @Entry var services: AppServices? = nil
}
