import Foundation
import SwiftUI

/// The app-wide object graph handed to the screens: the connection manager,
/// the conductor account store, the draft store, the attachment uploader
/// and the Pad appearance store. One instance lives for the app's lifetime
/// (AppEntry), so drafts survive navigation and the upload session is
/// shared.
@MainActor
final class AppServices: ObservableObject {
    let manager: ConnectionManager
    /// The signed-in conductor account (token in the Keychain); remote
    /// service records resolve their bearer token from it.
    let conductor: ConductorAccountStore
    let draftStore: DraftStore
    let uploader: AttachmentUploader
    /// Device-wide appearance and bar-collapse state for the iPad shell.
    let padPreferences: PadPreferencesStore

    init(
        manager: ConnectionManager,
        conductor: ConductorAccountStore,
        draftStore: DraftStore,
        uploader: AttachmentUploader,
        padPreferences: PadPreferencesStore
    ) {
        self.manager = manager
        self.conductor = conductor
        self.draftStore = draftStore
        self.uploader = uploader
        self.padPreferences = padPreferences
    }

    static func standard() -> AppServices {
        let conductor = ConductorAccountStore.standard()
        return AppServices(
            manager: ConnectionManager.standard(conductorAccount: conductor),
            conductor: conductor,
            draftStore: DraftStore(),
            uploader: AttachmentUploader(),
            padPreferences: PadPreferencesStore()
        )
    }
}

extension EnvironmentValues {
    @Entry var services: AppServices? = nil
}
