import Combine
import Foundation

/// Owns the iPad shell's console pair (timeline model + composer) for the
/// selected session. The right column reads the same model, so the pair
/// lives above both columns; switching sessions stops the old model and
/// builds a new pair (drafts live in the shared `DraftStore`, so nothing is
/// lost — the composer persists on teardown as well).
///
/// The holder also keeps each session's reading position (design §3.6: per
/// session, not device-wide): the width switch rebuilds the timeline view,
/// and the rebuilt view restores from the entry saved here.
@MainActor
final class PadConsoleHolder: ObservableObject {
    private(set) var model: SessionConsoleModel?
    private(set) var composer: ComposerModel?
    private var readingPositions: [String: TimelineReadingPosition] = [:]
    /// Forwards the console model's change notifications. The shell's right
    /// column reads the model through this holder; without the forwarding a
    /// timeline update would refresh the center column (which observes the
    /// model directly) but leave TURN/FILES and the counts stale.
    private var modelSubscription: AnyCancellable?

    /// The saved position for one session (nil when the reader sat at the
    /// bottom or never scrolled).
    func readingPosition(for sessionID: String?) -> TimelineReadingPosition? {
        guard let sessionID else { return nil }
        return readingPositions[sessionID]
    }

    /// Saves one session's position as the reader scrolls.
    func storeReadingPosition(_ position: TimelineReadingPosition, for sessionID: String?) {
        guard let sessionID else { return }
        readingPositions[sessionID] = position
    }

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
        modelSubscription = console.objectWillChange.sink { [weak self] _ in
            self?.objectWillChange.send()
        }
        // The shell swaps the pair in without recreating the view around
        // it, so the view's own `.task { model.start() }` never re-runs for
        // a second or third session — every new binding must start its
        // model here, or the console stays on Connecting with no
        // subscription and no history load. `start()` is idempotent, so
        // the iPhone page's later start call adds nothing.
        console.start()
        objectWillChange.send()
    }

    private func teardown() {
        guard model != nil || composer != nil else { return }
        composer?.persistNow()
        model?.stop()
        model = nil
        composer = nil
        modelSubscription = nil
        boundSessionID = nil
        boundServerID = nil
        objectWillChange.send()
    }
}
