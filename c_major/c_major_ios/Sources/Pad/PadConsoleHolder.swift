import Combine
import Foundation

/// Owns the iPad shell's console pair (timeline model + composer) for the
/// selected session. The right column reads the same model, so the pair
/// lives above both columns; switching sessions stops the old model and
/// builds a new pair (drafts live in the shared `DraftStore`, so nothing is
/// lost — the composer persists on teardown as well).
@MainActor
final class PadConsoleHolder: ObservableObject {
    private(set) var model: SessionConsoleModel?
    private(set) var composer: ComposerModel?

    private var boundSessionID: String?
    private var boundServerID: UUID?

    /// Binds the pair to one session of one server. Rebinding to the same
    /// pair is a no-op; switching sessions tears the old pair down first.
    func bind(server: ServerConnection?, sessionID: String?, services: AppServices) {
        guard let server, let sessionID else {
            teardown()
            return
        }
        if model != nil, boundSessionID == sessionID, boundServerID == server.id {
            return
        }
        teardown()
        let credential = services.manager.credential(for: server)
        let console = SessionConsoleModel(server: server, credential: credential, sessionID: sessionID)
        let composerModel = ComposerModel(
            server: server,
            credential: credential,
            sessionKey: sessionID,
            draftStore: services.draftStore,
            uploader: services.uploader,
            console: console
        )
        model = console
        composer = composerModel
        boundSessionID = sessionID
        boundServerID = server.id
        objectWillChange.send()
    }

    private func teardown() {
        guard model != nil || composer != nil else { return }
        composer?.persistNow()
        model?.stop()
        model = nil
        composer = nil
        boundSessionID = nil
        boundServerID = nil
        objectWillChange.send()
    }
}
