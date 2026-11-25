import Combine
import Foundation

/// Orchestrates one session's message console: owns the WebSocket channel,
/// loads history after the subscription is confirmed, merges buffered and
/// live frames by key, refills missed events after a reconnect, and sends
/// the control requests (publish, stop, human answers, queue actions).
///
/// Ordering guarantee (api.md §7 "subscribe first, then load history"):
/// frames that arrive before the history load finishes are buffered and
/// applied afterwards — a REST response fetched earlier can never overwrite
/// newer live state. All mutations are keyed upserts, so replays converge.
@MainActor
final class SessionConsoleModel: ObservableObject {
    /// Connection phase shown in the console header.
    enum Phase: Equatable {
        case connecting
        case loading
        case live
        case offline
    }

    /// Requests currently in flight; the matching buttons stay locked until
    /// the request settles ("重复点击无效" for stop and submit).
    enum BusyAction: Hashable {
        case stopping
        case answering
        case queueAction(String)
    }

    /// The display result of the last queue-run action (design plates
    /// 49/50/53): the dispatching line while the request is in flight, the
    /// confirmation after a success, and the failed run's retry offer.
    /// Queue labels ("q1") are the item's position at the time of the
    /// action, so they stay readable even after the list shifts.
    enum QueueRunStatus: Equatable {
        case idle
        case starting(label: String)
        case started
        case failed(label: String, queueID: String)
    }

    let sessionID: String
    let server: ServerConnection
    private let repository: SessionRepository
    private let channel: SessionChannel

    @Published private(set) var state = TimelineState()
    @Published private(set) var phase: Phase = .connecting
    /// Set when entry loading failed; the console keeps whatever is visible
    /// and offers a retry (design: network errors never clear messages).
    @Published private(set) var loadError: String?
    /// Failure of a user-triggered action (publish, stop, answer, queue).
    @Published private(set) var actionError: String?
    @Published private(set) var busyActions: Set<BusyAction> = []
    /// Sub-agent groups the user collapsed; frame arrivals never reset it.
    @Published var collapsedGroups: Set<String> = []
    /// A queued item the user asked to edit; the composer consumes it once
    /// (withdraw + refill the input box) and clears it.
    @Published var refillCandidate: QueueItem?
    /// The queue deck's run-action result line (dispatching / started /
    /// failed with retry). Cleared by the next action or a success timer.
    @Published private(set) var queueRunStatus: QueueRunStatus = .idle
    /// The prompt preview of the queue item being edited (withdraw + refill
    /// happened; the composer holds it). Cleared when a publish succeeds.
    @Published private(set) var editingQueuePrompt: String?
    /// The withdrawn item's prompt, shown briefly as the deck's fading
    /// toast (design plate 51).
    @Published private(set) var withdrawnPrompt: String?
    /// The loaded artifacts per turn; the timeline renders the producing
    /// job's chips from it and the Artifacts page reads its rows.
    @Published private(set) var artifactsByTurn: [String: [ArtifactItem]] = [:]

    /// The session title, from the detail response and `session_title` frames.
    var title: String? { state.title }

    private var deduper = EventDeduper()
    /// Gap-refill cursor per running turn: the highest `seq` applied for it.
    private var seqCursors: [String: Int] = [:]
    private var bufferedFrames: [SessionFrame] = []
    private var historyLoaded = false
    private var consumeTask: Task<Void, Never>?
    private var loadGeneration = 0
    /// The scheduled clear of the "queued instruction started" line.
    private var queueStatusClearTask: Task<Void, Never>?
    private var withdrawnToastTask: Task<Void, Never>?
    /// Per-turn fetch generation: each load request bumps it, and a late
    /// response only stores when its generation is still current — the
    /// timeline's `.task(id:)` cancels the previous fetch when the key
    /// changes, and the replacement must win (review finding: an in-flight
    /// skip could leave a cancelled fetch's key unread forever).
    private var artifactFetchGenerations: [String: Int] = [:]
    /// Which artifacts each turn was loaded for (turn id → load key), so
    /// unchanged turns stay free of repeat requests.
    private var artifactsLoadedFor: [String: String] = [:]

    /// Production wiring: REST client and WebSocket channel for one server.
    convenience init(server: ServerConnection, credential: PodiumCredential, sessionID: String) {
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let client = PodiumClient(baseURL: base, auth: credential, timeout: 15)
        self.init(
            server: server,
            sessionID: sessionID,
            repository: SessionRepository(client: client),
            channel: SessionChannel(server: server, credential: credential, target: .session(sessionID))
        )
    }

    /// Explicit wiring for tests: a custom repository (mock transport) and a
    /// scripted channel.
    init(
        server: ServerConnection,
        sessionID: String,
        repository: SessionRepository,
        channel: SessionChannel
    ) {
        self.server = server
        self.sessionID = sessionID
        self.repository = repository
        self.channel = channel
    }

    deinit {
        consumeTask?.cancel()
        queueStatusClearTask?.cancel()
        withdrawnToastTask?.cancel()
        for task in artifactTrailingTasks.values {
            task.cancel()
        }
        channel.stop()
    }

    // MARK: - Lifecycle

    /// Opens the channel and starts consuming. Registers the session as
    /// opened on the server (api.md §4.6); registration failure is not
    /// fatal — the console still works.
    func start() {
        guard consumeTask == nil else { return }
        consumeTask = Task { [weak self] in
            guard let self else { return }
            let stream = self.channel.events()
            for await event in stream {
                await self.handle(event)
            }
        }
        Task { [weak self] in
            guard let sessionID = self?.sessionID else { return }
            _ = try? await self?.repository.markOpened(sessionID: sessionID)
        }
    }

    /// Stops the channel and cancels the consume loop.
    func stop() {
        consumeTask?.cancel()
        consumeTask = nil
        queueStatusClearTask?.cancel()
        withdrawnToastTask?.cancel()
        for task in artifactTrailingTasks.values {
            task.cancel()
        }
        artifactTrailingTasks.removeAll()
        channel.stop()
    }

    private func handle(_ event: SessionChannelEvent) async {
        switch event {
        case .subscribed:
            phase = .loading
            if historyLoaded {
                await refillAfterReconnect()
            } else {
                await loadHistory()
            }
        case .frame(let frame):
            applyFrame(frame)
        case .serverError(let code, let message):
            // slow_consumer arrives right before the server closes the link;
            // surfaced through the next .disconnected.
            if code != "slow_consumer" {
                actionError = message
            }
        case .disconnected:
            phase = .offline
        }
    }

    // MARK: - Frame application

    private func applyFrame(_ frame: SessionFrame) {
        guard historyLoaded else {
            // Held until the history merge (design §3.4): a frame may be
            // newer than the REST responses still being fetched.
            bufferedFrames.append(frame)
            return
        }
        applyNow(frame)
    }

    private func applyNow(_ frame: SessionFrame) {
        if case .event(let event, let frameTurnID, _) = frame {
            if event.seq == nil {
                // Live frames register dedup only; the cursor stays on REST
                // values so a reconnect refetches them (api.md §7).
                guard deduper.noteLive(eventID: event.eventID) else { return }
            }
        }
        TimelineReducer.apply(&state, frame: frame, sessionID: sessionID)
        objectWillChange.send()
    }

    // MARK: - History load (subscribe → load → merge)

    /// Offset paging loop for one history list (api.md §1.3). Every page is
    /// applied as soon as it lands, so a long session shows content
    /// progressively and no single merge pass holds the whole resource on
    /// the main thread. The loop stops on an empty or short page, when the
    /// fetched count reaches the total, or when a newer load took over
    /// (`generation` no longer current) — silently, never as an error.
    private func readAllPages<T: Sendable>(
        pageSize: Int,
        generation: Int,
        fetch: (Int) async throws -> (items: [T], total: Int),
        apply: ([T]) -> Void
    ) async throws {
        var offset = 0
        while !Task.isCancelled, generation == loadGeneration {
            let (items, total) = try await fetch(offset)
            guard !items.isEmpty, generation == loadGeneration else { return }
            apply(items)
            offset += items.count
            if items.count < pageSize || offset >= total {
                return
            }
        }
    }

    private func loadHistory() async {
        loadGeneration += 1
        let generation = loadGeneration
        let pageSize = SessionRepository.historyPageSize
        do {
            // 1. Turns first so later data has its owners; every page merges
            // as it lands.
            var turnsByID = [String: Turn]()
            try await readAllPages(pageSize: pageSize, generation: generation) { offset in
                try await repository.turnPage(sessionID: sessionID, limit: pageSize, offset: offset)
            } apply: { page in
                TimelineReducer.loadTurns(&state, page)
                for turn in page {
                    turnsByID[turn.turnID] = turn
                }
            }
            // 2. Session-level message history, paged to the end; every page
            // is keyed into its turns by the reducer.
            try await readAllPages(pageSize: pageSize, generation: generation) { offset in
                try await repository.messagePage(sessionID: sessionID, limit: pageSize, offset: offset)
            } apply: { page in
                var byTurn = [String: [MessageItem]]()
                for message in page {
                    byTurn[message.turnID, default: []].append(message)
                }
                for (turnID, items) in byTurn {
                    TimelineReducer.loadMessages(&state, turnID: turnID, items)
                }
            }
            // 3. Jobs per turn, also paged; terminal turns additionally load
            // the final snapshot, running turns replay their events from the
            // start (which also establishes the gap-refill cursor).
            let turns = turnsByID.values.sorted { $0.createdAt < $1.createdAt }
            for turn in turns {
                try await readAllPages(pageSize: pageSize, generation: generation) { offset in
                    try await repository.jobPage(
                        sessionID: sessionID, turnID: turn.turnID, limit: pageSize, offset: offset
                    )
                } apply: { page in
                    TimelineReducer.loadJobs(&state, turnID: turn.turnID, page)
                }
                if turn.isTerminal {
                    if let snapshot = try? await repository.snapshot(sessionID: sessionID, turnID: turn.turnID) {
                        TimelineReducer.loadSnapshot(&state, turnID: turn.turnID, snapshot: snapshot)
                    }
                } else {
                    await replayEvents(sessionID: sessionID, turnID: turn.turnID, fromSeq: 0, generation: generation)
                }
            }
            // 4. The queue snapshot (queue frames are not replayed).
            let queue = try await repository.queue(sessionID: sessionID)
            TimelineReducer.loadQueue(&state, queue)
            // 5. Session metadata (title for the header).
            if let detail = try? await repository.sessionDetail(sessionID: sessionID) {
                if state.title == nil {
                    state.title = detail.title
                }
            }
            loadError = nil
        } catch {
            // The partially loaded state stays visible; frames keep flowing
            // once this completes, and retry re-enters through refill.
            loadError = (error as? LocalizedError)?.errorDescription ?? "Loading the session history failed."
        }
        // Frames buffered while the requests ran are now applied; duplicates
        // (already covered by the replay or history) drop out by key.
        let pending = bufferedFrames
        bufferedFrames = []
        historyLoaded = true
        phase = .live
        for frame in pending {
            applyNow(frame)
        }
        objectWillChange.send()
    }

    /// Pages through a turn's events and applies them, advancing the
    /// per-turn cursor. `generation` discards stale loads after a stop.
    private func replayEvents(sessionID: String, turnID: String, fromSeq: Int, generation: Int) async {
        var cursor = fromSeq
        while !Task.isCancelled, generation == loadGeneration {
            let items: [StoredEvent]
            do {
                items = try await repository.events(sessionID: sessionID, turnID: turnID, afterSeq: cursor)
            } catch {
                // A failed replay page is not fatal: live frames keep the
                // console current, and a later reconnect replays the gap.
                break
            }
            let fresh = deduper.mergeBackfill(items)
            for event in fresh {
                TimelineReducer.applyEvent(&state, event: event, frameTurnID: turnID, frameJobID: event.jobID)
            }
            if items.isEmpty { break }
            if let maxSeq = items.compactMap({ $0.seq }).max() {
                cursor = maxSeq
            } else {
                // Items without seq cannot advance the cursor; avoid looping.
                break
            }
            if items.count < 500 {
                break
            }
        }
        seqCursors[turnID] = cursor
        objectWillChange.send()
    }

    // MARK: - Reconnect refill

    /// After a reconnect: refresh turns and the queue (each paged to the
    /// end), refill running turns' events from each cursor, and snapshot
    /// turns that finished while offline. Displayed content is never
    /// cleared.
    private func refillAfterReconnect() async {
        loadGeneration += 1
        let generation = loadGeneration
        let pageSize = SessionRepository.historyPageSize
        // Which turns this console already knew, captured before the fresh
        // pages land — merging each page inserts every turn into the state,
        // so a check against the state afterwards would never find a "new"
        // turn and its jobs would stay unloaded.
        let knownTurnIDs = Set(state.turns.keys)
        do {
            var turnsByID = [String: Turn]()
            try await readAllPages(pageSize: pageSize, generation: generation) { offset in
                try await repository.turnPage(sessionID: sessionID, limit: pageSize, offset: offset)
            } apply: { page in
                TimelineReducer.loadTurns(&state, page)
                for turn in page {
                    turnsByID[turn.turnID] = turn
                }
            }
            for turn in turnsByID.values.sorted(by: { $0.createdAt < $1.createdAt }) {
                if turn.isTerminal {
                    // A turn created while offline and already finished: its
                    // STEP headers live in the jobs endpoint (the snapshot
                    // carries tool calls and requests, never jobs) — pull
                    // them paged before the snapshot aligns the records.
                    if !knownTurnIDs.contains(turn.turnID) {
                        try await readAllPages(pageSize: pageSize, generation: generation) { offset in
                            try await repository.jobPage(
                                sessionID: sessionID, turnID: turn.turnID, limit: pageSize, offset: offset
                            )
                        } apply: { page in
                            TimelineReducer.loadJobs(&state, turnID: turn.turnID, page)
                        }
                    }
                    // Snapshot replaces the records for turns whose end we
                    // may have missed; cheap and authoritative.
                    if let snapshot = try? await repository.snapshot(sessionID: sessionID, turnID: turn.turnID) {
                        TimelineReducer.loadSnapshot(&state, turnID: turn.turnID, snapshot: snapshot)
                    }
                } else if knownTurnIDs.contains(turn.turnID) {
                    await replayEvents(sessionID: sessionID, turnID: turn.turnID, fromSeq: seqCursors[turn.turnID] ?? 0, generation: generation)
                } else {
                    // A turn created while offline: pull its jobs (paged)
                    // and a running replay from zero (its messages arrive
                    // with the session-wide messages reload below).
                    try await readAllPages(pageSize: pageSize, generation: generation) { offset in
                        try await repository.jobPage(
                            sessionID: sessionID, turnID: turn.turnID, limit: pageSize, offset: offset
                        )
                    } apply: { page in
                        TimelineReducer.loadJobs(&state, turnID: turn.turnID, page)
                    }
                    await replayEvents(sessionID: sessionID, turnID: turn.turnID, fromSeq: 0, generation: generation)
                }
            }
            try await readAllPages(pageSize: pageSize, generation: generation) { offset in
                try await repository.messagePage(sessionID: sessionID, limit: pageSize, offset: offset)
            } apply: { page in
                var byTurn = [String: [MessageItem]]()
                for message in page {
                    byTurn[message.turnID, default: []].append(message)
                }
                for (turnID, items) in byTurn {
                    TimelineReducer.loadMessages(&state, turnID: turnID, items)
                }
            }
            let queue = try await repository.queue(sessionID: sessionID)
            TimelineReducer.loadQueue(&state, queue)
            loadError = nil
        } catch {
            loadError = (error as? LocalizedError)?.errorDescription ?? "Refreshing after the reconnect failed."
        }
        phase = .live
        objectWillChange.send()
    }

    /// Manual retry after a load failure.
    func retryLoad() {
        guard phase != .loading else { return }
        phase = .loading
        if historyLoaded {
            Task { await refillAfterReconnect() }
        } else {
            Task { await loadHistory() }
        }
    }

    // MARK: - Derived values for views

    var activeTurn: Turn? { state.activeTurnEntry?.turn }

    /// Newest turn whose publish options may initialize an empty composer.
    var latestTurn: Turn? {
        state.order.last.flatMap { state.turns[$0]?.turn }
    }

    /// View observation key for the one-time composer initialization.
    var latestTurnID: String? { latestTurn?.turnID }

    /// The waiting request and its turn, when a human answer is expected.
    var waiting: (turn: Turn, request: WaitingRequest)? {
        state.waitingTurnEntry.map { ($0.turn, $0.turn.waitingRequest!) }
    }

    /// The waiting state's change key for view observers. Declared waits
    /// may carry no `request_id`, and two-phase declared waits move between
    /// `choice` and `input` — so the key folds the turn, the wait kind, the
    /// phase and the request id together. Any of them changing (including
    /// entering or leaving the wait) means the composer must re-sync.
    var waitingKey: String {
        guard let waiting else { return "" }
        return [
            waiting.turn.turnID,
            waiting.turn.waitKind ?? "",
            waiting.request.phase ?? "",
            waiting.request.requestID ?? "",
        ].joined(separator: "/")
    }

    /// Queue depth for the header badge.
    var queueCount: Int { state.queue.count }

    /// Reports a composer-side failure (for example a body build error)
    /// into the same channel the console shows action errors through.
    func reportActionError(_ message: String?) {
        actionError = message
    }

    // MARK: - Actions

    /// Publishes a turn (or queues it when the session is busy). Returns
    /// false when the request failed; the composer keeps its draft then.
    ///
    /// A timeout is never a final failure the client decides about (design
    /// §5: never blind-retry a timed-out send). The newest turns and the
    /// queue are re-read and merged into the timeline so the user can see
    /// the current server state, and the outcome stays "unknown": the
    /// protocol carries no field that attributes a turn or a queue entry to
    /// the request that created it, and stored attachment uris are
    /// rewritten server-side, so no content comparison can prove
    /// acceptance. The user checks the timeline and decides; nothing is
    /// re-sent automatically.
    @discardableResult
    func publish(_ body: PublishModels.TurnPublishBody) async -> Bool {
        actionError = nil
        do {
            _ = try await repository.appendTurn(sessionID: sessionID, body)
            // The edited queue item went out as a fresh publish; the deck's
            // editing state ends here (the item itself was withdrawn).
            editingQueuePrompt = nil
            return true
        } catch let error as PodiumAPIError where error.isTimeout {
            await refreshAfterTimedOutPublish()
            actionError = "The request timed out and its outcome is unknown. The draft is kept — check the timeline before sending again; if the message already appears there, do not send it twice."
            return false
        } catch {
            actionError = (error as? LocalizedError)?.errorDescription ?? "Sending failed."
            return false
        }
    }

    /// Re-reads the newest turns and the queue after a timed-out send so
    /// whatever the server did with the request is visible for the user's
    /// own acceptance check. A failed read changes nothing (design §3:
    /// failures never clear what is shown) — only a successful read merges.
    /// Every refreshed turn that shows no closed message yet gets its first
    /// messages page: the turn rows alone carry no text or attachments.
    /// That covers both a turn created during the timeout window and one
    /// the live link delivered before its message frame — then dropped —
    /// so the user can always compare against what was actually sent.
    private func refreshAfterTimedOutPublish() async {
        if let page = try? await repository.turnPage(
            sessionID: sessionID, limit: SessionRepository.historyPageSize, offset: 0
        ) {
            TimelineReducer.loadTurns(&state, page.items)
            for turn in page.items {
                guard state.turns[turn.turnID]?.messages.isEmpty == true else { continue }
                if let messages = try? await repository.turnMessagesPage(
                    sessionID: sessionID, turnID: turn.turnID,
                    limit: SessionRepository.historyPageSize, offset: 0
                ) {
                    TimelineReducer.loadMessages(&state, turnID: turn.turnID, messages.items)
                }
            }
        }
        if let queue = try? await repository.queue(sessionID: sessionID) {
            TimelineReducer.loadQueue(&state, queue)
        }
        objectWillChange.send()
    }

    /// Cancels the active turn. Locked while the request is in flight; a
    /// 409 (turn already finished) is not an error — the state converges.
    /// A timeout is resolved against the turn list: a turn that already
    /// reached a terminal state needs no retry, anything else keeps STOP
    /// available with an explained message.
    func stopTurn() async {
        guard let turn = activeTurn, !busyActions.contains(.stopping) else { return }
        busyActions.insert(.stopping)
        defer { busyActions.remove(.stopping) }
        do {
            actionError = nil
            _ = try await repository.cancelTurn(sessionID: sessionID, turnID: turn.turnID)
            // The `turn` frame with the terminal status confirms the cancel;
            // no local mutation (design: wait for the server's word).
        } catch let error as PodiumAPIError where error.isTimeout {
            if await timedOutTurnIsTerminal(turnID: turn.turnID) {
                return
            }
            actionError = "The cancel timed out and the turn may still run. Check the timeline before cancelling again."
        } catch let error as PodiumAPIError {
            if case .api(let code, let message, _) = error {
                // Already finished (or never cancellable): the state frame
                // settles it; not an error to the user.
                if code == "turn_not_cancellable" {
                    return
                }
                actionError = message.isEmpty ? error.errorDescription : "\(message) (\(code))"
            } else {
                actionError = error.errorDescription
            }
        } catch {
            actionError = (error as? LocalizedError)?.errorDescription ?? "Cancelling failed."
        }
    }

    /// Re-reads one turn after a timeout and merges the page into the
    /// timeline; true when that turn has reached a terminal state.
    private func timedOutTurnIsTerminal(turnID: String) async -> Bool {
        guard let page = try? await repository.turnPage(
            sessionID: sessionID, limit: SessionRepository.historyPageSize, offset: 0
        ) else { return false }
        TimelineReducer.loadTurns(&state, page.items)
        objectWillChange.send()
        return page.items.first { $0.turnID == turnID }?.isTerminal ?? false
    }

    /// Submits a human answer for the waiting turn. The caller freezes the
    /// composer while `busyActions` contains `.answering`. A timeout is
    /// resolved against the turn list: when the turn no longer waits, the
    /// answer landed (409 on a blind retry would say the same).
    func submitHumanAnswer(_ body: PublishModels.HumanInputBody, turnID: String) async -> Bool {
        guard !busyActions.contains(.answering) else { return false }
        busyActions.insert(.answering)
        defer { busyActions.remove(.answering) }
        do {
            actionError = nil
            _ = try await repository.submitHumanInput(sessionID: sessionID, turnID: turnID, body: body)
            return true
        } catch let error as PodiumAPIError where error.isTimeout {
            if await timedOutTurnStopsWaiting(turnID: turnID) {
                return true
            }
            actionError = "The answer timed out and the step still waits. Your entries are kept — check the timeline, then try again."
            return false
        } catch {
            actionError = (error as? LocalizedError)?.errorDescription ?? "Submitting the answer failed."
            return false
        }
    }

    /// Re-reads one turn after an answer timeout; true when the turn was
    /// found and no longer carries a waiting request.
    private func timedOutTurnStopsWaiting(turnID: String) async -> Bool {
        guard let page = try? await repository.turnPage(
            sessionID: sessionID, limit: SessionRepository.historyPageSize, offset: 0
        ) else { return false }
        TimelineReducer.loadTurns(&state, page.items)
        objectWillChange.send()
        guard let turn = page.items.first(where: { $0.turnID == turnID }) else {
            // Not found: the answer cannot be confirmed either way.
            return false
        }
        return turn.waitingRequest == nil
    }

    /// Runs a queued item now (api.md §4.2h preemption). The deck shows the
    /// dispatching line while the request runs, the started confirmation on
    /// success, and the retry offer on failure — each action has one visible
    /// result (design §3.4, plates 49/50/53).
    func runQueuedNow(_ item: QueueItem) async {
        let key = BusyAction.queueAction(item.queueID)
        guard !busyActions.contains(key) else { return }
        busyActions.insert(key)
        defer { busyActions.remove(key) }
        // The label is the position at action time; a shifted list must not
        // rename what the user tapped.
        let label = queueLabel(for: item)
        queueRunStatus = .starting(label: label)
        do {
            actionError = nil
            _ = try await repository.runQueued(sessionID: sessionID, queueID: item.queueID)
            // `dequeue` / `prefer` frames update the list; a refresh keeps
            // the view exact even if a frame was missed.
            if let queue = try? await repository.queue(sessionID: sessionID) {
                TimelineReducer.loadQueue(&state, queue)
                objectWillChange.send()
            }
            queueRunStatus = .started
            scheduleQueueStatusClear()
        } catch {
            queueRunStatus = .failed(label: label, queueID: item.queueID)
        }
    }

    /// Re-runs the failed item from the deck's retry offer (plate 53).
    func retryFailedQueueRun() async {
        guard case .failed(_, let queueID) = queueRunStatus,
              let item = state.queue.first(where: { $0.queueID == queueID }) else { return }
        await runQueuedNow(item)
    }

    /// Withdraws a queued item. When `refill` is true the item's input is
    /// handed back to the composer for editing (the documented edit path:
    /// withdraw → refill → edit → publish again); the deck shows the
    /// editing state until the refilled text is published.
    func withdrawQueued(_ item: QueueItem, refill: Bool) async {
        let key = BusyAction.queueAction(item.queueID)
        guard !busyActions.contains(key) else { return }
        busyActions.insert(key)
        defer { busyActions.remove(key) }
        do {
            actionError = nil
            try await repository.withdrawQueued(sessionID: sessionID, queueID: item.queueID)
            if refill {
                refillCandidate = item
                editingQueuePrompt = item.promptText
            } else {
                withdrawnPrompt = item.promptText
                scheduleWithdrawnToastClear()
            }
            if let queue = try? await repository.queue(sessionID: sessionID) {
                TimelineReducer.loadQueue(&state, queue)
                objectWillChange.send()
            }
        } catch {
            actionError = (error as? LocalizedError)?.errorDescription ?? "Withdrawing the queued item failed."
        }
    }

    /// The queue item's display label ("q1", "q2", …): its position in the
    /// current list. Unknown items (already dequeued) keep a plain label.
    func queueLabel(for item: QueueItem) -> String {
        let index = state.queue.firstIndex { $0.queueID == item.queueID } ?? 0
        return "q\(index + 1)"
    }

    /// The "queued instruction started" line is a confirmation, not a
    /// state — it yields after a moment (cancelable by the next action).
    private func scheduleQueueStatusClear() {
        queueStatusClearTask?.cancel()
        queueStatusClearTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            guard !Task.isCancelled else { return }
            if case .started = self?.queueRunStatus ?? .idle {
                self?.queueRunStatus = .idle
            }
        }
    }

    private func scheduleWithdrawnToastClear() {
        withdrawnToastTask?.cancel()
        withdrawnToastTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 2_500_000_000)
            guard !Task.isCancelled else { return }
            self?.withdrawnPrompt = nil
        }
    }

    // MARK: - Artifacts

    /// The load key deciding whether a turn's artifacts need a refetch:
    /// the turn status, how many of its jobs have left the
    /// pending/running/waiting set (podium's nonterminal statuses plus the
    /// wait state, api.md §4.2c), and the jobs' execution revisions. A long
    /// turn stays `running` while its steps finish one by one — the
    /// finished-job count changes each time — and a running job that writes
    /// the same artifact again pushes a job frame with a larger
    /// `execution_revision` (api.md §7: "记录写入推帧即修订号变大"), so
    /// version bumps surface without waiting for the turn to end (review
    /// findings: status alone missed mid-turn writes and rewrites).
    func artifactsLoadKey(for entry: TurnEntry) -> String {
        let finished = entry.jobs.filter {
            $0.status != "pending" && $0.status != "running" && $0.status != "waiting_human"
        }.count
        let revisions = entry.jobs.reduce(0) { $0 + ($1.executionRevision ?? 0) }
        return "\(entry.turn.status)|\(finished)|\(revisions)"
    }

    /// Loads a turn's artifacts once per load key (api.md §4.2c). The
    /// timeline calls this while rendering a turn section; a failed read
    /// leaves the previous value (usually none) and can retry on the next
    /// key change. Concurrent calls are safe: each bumps the turn's
    /// generation, and only the newest one stores — a cancelled or
    /// superseded read never overwrites fresher data.
    ///
    /// A key-changing frame can also race the server's write itself:
    /// podium publishes some step outputs' job frame before processing and
    /// persisting the artifact (engine.py publishes the frame, then runs
    /// the formatter and writes) — the follow-up work can take longer than
    /// any fixed delay, so a single re-check cannot guarantee it (review
    /// finding). Active turns therefore keep a re-check chain: one read
    /// per interval, re-armed while the turn stays active, stopped once it
    /// reaches a terminal state (its write window is closed, and the
    /// terminal transition runs its own keyed read after the turn frame
    /// that follows all writes).
    func loadArtifactsIfStale(turnID: String, loadKey: String) async {
        guard artifactsLoadedFor[turnID] != loadKey else { return }
        if await reloadArtifacts(turnID: turnID) {
            artifactsLoadedFor[turnID] = loadKey
            scheduleTrailingArtifactsCheck(turnID: turnID)
        }
    }

    /// Fetches and stores the turn's artifacts; false when the read failed
    /// or was superseded by a newer one.
    private func reloadArtifacts(turnID: String) async -> Bool {
        artifactFetchGenerations[turnID, default: 0] += 1
        let generation = artifactFetchGenerations[turnID] ?? 0
        if let items = try? await repository.artifacts(sessionID: sessionID, turnID: turnID) {
            guard artifactFetchGenerations[turnID] == generation else { return false }
            artifactsByTurn[turnID] = items
            return true
        }
        return false
    }

    /// Test seam: the re-check chain's interval.
    var artifactsTrailingCheckDelay: TimeInterval = 2.0

    /// The per-turn re-check chain task (canceled by a newer load, by
    /// leaving the session and on stop).
    private var artifactTrailingTasks: [String: Task<Void, Never>] = [:]

    private func scheduleTrailingArtifactsCheck(turnID: String) {
        artifactTrailingTasks[turnID]?.cancel()
        artifactTrailingTasks[turnID] = Task { [weak self] in
            while !Task.isCancelled {
                // The model is borrowed per iteration only: a strong hold
                // across the loop would keep it alive after the user left
                // the session, and neither the requests nor the model's own
                // deinit cancellation would ever stop (review finding).
                guard let self else { return }
                try? await Task.sleep(
                    nanoseconds: UInt64(self.artifactsTrailingCheckDelay * 1_000_000_000)
                )
                if Task.isCancelled { return }
                await self.reloadArtifacts(turnID: turnID)
                // The chain lives exactly as long as the turn can still
                // write: a terminal (or vanished) turn stops it.
                if !self.turnIsActive(turnID) { return }
            }
        }
    }

    private func turnIsActive(_ turnID: String) -> Bool {
        state.turns[turnID]?.turn.isActive ?? false
    }

    /// The artifacts of one turn, ordered by name (the server's order).
    func artifacts(forTurn turnID: String) -> [ArtifactItem] {
        artifactsByTurn[turnID] ?? []
    }

    /// The producing job's status for an artifact chip row ("Pending" while
    /// the job still runs — design plate 58's pending presentation).
    func jobStatus(jobID: String, turnID: String) -> String? {
        state.turns[turnID]?.jobs.first { $0.jobID == jobID }?.status
    }
}
