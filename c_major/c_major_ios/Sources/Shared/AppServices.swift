import Foundation
import SwiftUI

/// The app-wide object graph handed to the screens: the connection manager,
/// the draft store and the attachment uploader. One instance lives for the
/// app's lifetime (AppEntry), so drafts survive navigation and the upload
/// session is shared.
@MainActor
final class AppServices: ObservableObject {
    let manager: ConnectionManager
    let draftStore: DraftStore
    let uploader: AttachmentUploader

    init(manager: ConnectionManager, draftStore: DraftStore, uploader: AttachmentUploader) {
        self.manager = manager
        self.draftStore = draftStore
        self.uploader = uploader
    }

    static func standard() -> AppServices {
        AppServices(
            manager: ConnectionManager.standard(),
            draftStore: DraftStore(),
            uploader: AttachmentUploader()
        )
    }
}

extension EnvironmentValues {
    @Entry var services: AppServices? = nil
}
