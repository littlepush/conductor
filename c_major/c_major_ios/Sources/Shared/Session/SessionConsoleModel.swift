import Combine
import Foundation

/// One short-lived request made before a newly created session navigates to
/// its console. The console model consumes it during initialization so the
/// first timeline fill follows the message that created the session.
@MainActor
enum TimelineFollowRequestStore {
    private struct Key: Hashable {
        let serverID: UUID
        let sessionID: String
    }

    private static let lifetime: TimeInterval = 10
    private static var requests: [Key: Date] = [:]

    static func request(serverID: UUID, sessionID: String, at date: Date = Date()) {
        requests = requests.filter { date.timeIntervalSince($0.value) <= lifetime }
        requests[Key(serverID: serverID, sessionID: sessionID)] = date
    }

    static func consume(serverID: UUID, sessionID: String, at date: Date = Date()) -> Bool {
        let requestedAt = requests.removeValue(
            forKey: Key(serverID: serverID, sessionID: sessionID)
        )
        guard let requestedAt else { return false }
        let age = date.timeIntervalSince(requestedAt)
        return age >= 0 && age <= lifetime
    }
}

/// Orchestrates one session's message console: owns the WebSocket channel,
/// loads history after the subscription is confirmed, merges buffered and
/// live frames by key, refills missed events after a reconnect, and sends
/// the control requests (publish, stop, human answers, queue actions).
///
/// Ordering guarantee (api.md §7 "subscribe first, then load history"):
/// the channel's event stream holds frames while the first complete page is
/// fetched. Later updates are keyed upserts, so a stale REST turn cannot
/// replace a newer terminal frame.
@MainActor
final class SessionConsoleModel: ObservableObject {
    struct WaitingContext: Equatable {
        let turn: Turn
        let jobID: String?
        let request: WaitingRequest

        /// Stable identity for one editable answer. Repeated frames for the
        /// same job keep the draft, while a new job, request, or declared
        /// phase cannot reuse an earlier answer.
        var identityKey: String {
            let requestIdentity = jobID == nil
                ? request.editableIdentityKey
                : request.usableRequestID ?? ""
            return [
                turn.turnID,
                jobID ?? "",
                turn.waitKind ?? "",
                requestIdentity,
                request.phase ?? "",
            ].joined(separator: "\u{0000}")
        }

        /// A turn-level wait is replaced by the matching job-level record
        /// when that job arrives. This is the same editable request, so the
        /// text already entered for it must remain.
        func representsSameWait(as other: WaitingContext) -> Bool {
            if identityKey == other.identityKey { return true }
            return jobID == nil
                && other.jobID != nil
                && turn.turnID == other.turn.turnID
                && (turn.waitKind ?? "declared") == (other.turn.waitKind ?? "declared")
                && request.representsSameEditableRequest(as: other.request)
        }
    }

    /// Connection phase shown in the console header.
    enum Phase: Equatable {
        case connecting
        case loading
        case live
        case offline
    }

    /// Requests currently in flight; the matching buttons stay locked until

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
        case preempting(label: String)
        case started
        case failed(label: String, queueID: String)
    }

    let sessionID: String
    let server: ServerConnection
    private let repository: SessionRepository
    private let channel: SessionChannel

    @Published private(set) var state = TimelineState()
    private(set) var timelineContentUpdateID = 0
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
    /// Saved routing results, keyed by the turn that produced them.
    @Published private(set) var transitionsByTurn: [String: [TransitionRecord]] = [:]
    /// Increases after a successful send. A value already present at model
    /// creation represents the first send that created this session.
    @Published private(set) var timelineFollowRequestID = 0

    /// The session title, from the detail response and `session_title` frames.
    var title: String? { state.title }

    private var deduper = EventDeduper()
    /// Gap-refill cursor per running turn: the highest `seq` applied for it.
    private var seqCursors: [String: Int] = [:]
    private var historyLoaded = false
    private var consumeTask: Task<Void, Never>?
    private var historyLoadTask: Task<Void, Never>?
    private var loadGeneration = 0
    private var queueFrameRevision = 0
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
    private var transitionFetchGenerations: [String: Int] = [:]
    private var transitionsLoadedFor: [String: String] = [:]
    /// On-disk content cache (issue #315): nil in tests that script the
    /// channel and repository directly.
    private let contentCache: SessionContentCache?
    private let cacheWriter: SessionCacheWriter?
    private let terminalCache: TerminalTurnCache?
    private var cacheRevision = 0
    /// Total turn count from the newest page — decides whether older pages
    /// exist for an explicit history request.
    private var olderTurnsTotal: Int?
    private var loadedFromTurnPages = 0
    /// One explicit older-page fetch at a time.
    private var olderFetchInFlight = false
    private var terminalCaptureInFlight: Set<String> = []
    /// Coalesced cache write scheduled by live frames.
    private var cacheSaveTask: Task<Void, Never>?

    /// Production wiring: REST client and WebSocket channel for one server.
    convenience init(server: ServerConnection, credential: PodiumCredential, sessionID: String) {
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let client = PodiumClient(baseURL: base, auth: credential, timeout: 15)
        self.init(
            server: server,
            sessionID: sessionID,
            repository: SessionRepository(client: client),
            channel: SessionChannel(server: server, credential: credential, target: .session(sessionID)),
            contentCache: SessionContentCache()
        )
    }

    /// Explicit wiring for tests: a custom repository (mock transport) and a
    /// scripted channel.
    init(
        server: ServerConnection,
        sessionID: String,
        repository: SessionRepository,
        channel: SessionChannel,
        contentCache: SessionContentCache? = nil
    ) {
        self.server = server
        self.sessionID = sessionID
        self.repository = repository
        self.channel = channel
        self.contentCache = contentCache
        self.cacheWriter = contentCache.map { SessionCacheWriter(cache: $0) }
        self.terminalCache = contentCache.map { cache in
            cache.directory == SessionContentCache.defaultDirectory()
                ? TerminalTurnCache.shared
                : TerminalTurnCache(directory: cache.directory)
        }
        if TimelineFollowRequestStore.consume(
            serverID: server.id, sessionID: sessionID
        ) {
            timelineFollowRequestID = 1
        }
        if SettingsVisualFixture.usesStopThisTurnData {
            loadStopThisTurnVisualData()
        } else if SettingsVisualFixture.usesQueueDeckData {
            loadQueueDeckVisualData()
        } else if SettingsVisualFixture.usesRunningSessionData {
            loadRunningSessionVisualData()
        }
    }

    deinit {
        consumeTask?.cancel()
        historyLoadTask?.cancel()
        queueStatusClearTask?.cancel()
        withdrawnToastTask?.cancel()
        cacheSaveTask?.cancel()
        for task in artifactTrailingTasks.values {
            task.cancel()
        }
        channel.stop()
    }

    // MARK: - Lifecycle

    /// Opens the channel and starts consuming. The disk cache applies
    /// synchronously first (issue #315): a reopen shows its content with no
    /// request, and the subscription's refresh merges the newest page on
    /// top. Registers the session as opened on the server (api.md §4.6);
    /// registration failure is not fatal — the console still works.
    func start() {
        if SettingsVisualFixture.usesRunningSessionData || SettingsVisualFixture.usesQueueDeckData {
            return
        }
        applyCachedContentIfAvailable()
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
        loadGeneration += 1
        consumeTask?.cancel()
        consumeTask = nil
        historyLoadTask?.cancel()
        historyLoadTask = nil
        queueStatusClearTask?.cancel()
        withdrawnToastTask?.cancel()
        for task in artifactTrailingTasks.values {
            task.cancel()
        }
        artifactTrailingTasks.removeAll()
        writeCacheNow()
        channel.stop()
    }

    // MARK: - Content cache

    /// Retains completed recent turns for a failed connection. A running
    /// turn's old stream is incomplete and must be fetched again.
    private func applyCachedContentIfAvailable() {
        guard contentCache != nil else { return }
        let memory = RecentSessionStateStore.load(
            serverID: server.id.uuidString, sessionID: sessionID
        )
        guard let cached = memory ?? contentCache?.load(serverID: server.id.uuidString, sessionID: sessionID),
              !cached.state.order.isEmpty else { return }
        let recent = memory == nil
            ? Self.cacheableState(cached.state) : Self.recentState(cached.state)
        state = recent
        seqCursors = cached.seqCursors.filter { recent.turns[$0.key] != nil }
        historyLoaded = true
    }

    static func recentState(_ source: TimelineState) -> TimelineState {
        var recent = TimelineState()
        recent.order = Array(source.order.suffix(SessionRepository.turnPageSize))
        for turnID in recent.order {
            recent.turns[turnID] = source.turns[turnID]
        }
        recent.queue = source.queue
        recent.title = source.title
        return recent
    }

    /// Old app versions may have saved an unfinished turn. Exclude it on
    /// read as well as write so an offline reopen cannot show stale Writing
    /// rows or tool calls without their start times.
    static func cacheableState(_ source: TimelineState) -> TimelineState {
        var recent = TimelineState()
        recent.order = source.order.suffix(SessionRepository.turnPageSize).filter {
            source.turns[$0]?.turn.isTerminal == true
        }
        for turnID in recent.order {
            recent.turns[turnID] = source.turns[turnID]
        }
        recent.queue = source.queue
        recent.title = source.title
        return recent
    }

    /// Copies the current value and writes it off the main actor. Encoding
    /// a long session and replacing its cache file can take longer than a
    /// frame, so neither operation belongs on the interface thread.
    private func writeCacheNow() {
        guard let cacheWriter else { return }
        cacheRevision += 1
        let revision = cacheRevision
        let visible = Self.recentState(state)
        if !visible.order.isEmpty {
            RecentSessionStateStore.save(
                SessionContentCache.Entry(
                    schema: SessionContentCache.contentSchemaVersion,
                    savedAt: Date(), state: visible,
                    seqCursors: seqCursors.filter { visible.turns[$0.key] != nil }
                ),
                serverID: server.id.uuidString, sessionID: sessionID
            )
        }
        let recent = Self.cacheableState(state)
        let newest = Set(recent.order)
        let entry = SessionContentCache.Entry(
            schema: SessionContentCache.contentSchemaVersion,
            savedAt: Date(),
            state: recent,
            seqCursors: seqCursors.filter { newest.contains($0.key) }
        )
        let serverID = server.id.uuidString
        let sessionID = sessionID
        Task.detached(priority: .utility) {
            await cacheWriter.save(
                entry, revision: revision, serverID: serverID, sessionID: sessionID
            )
        }
    }

    /// Live frames schedule one coalesced write a beat later — a streaming
    /// turn can apply many frames a second, and each rewrite of the whole
    /// cache file is exactly the kind of work that must not run per frame.
    private func scheduleCacheSave() {
        guard contentCache != nil else { return }
        cacheSaveTask?.cancel()
        cacheSaveTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 1_500_000_000)
            guard !Task.isCancelled else { return }
            self?.writeCacheNow()
        }
    }

    private func loadRunningSessionVisualData() {
        let earlierTurn = Turn(
            turnID: "campus-turn-1",
            sessionID: sessionID,
            provider: "conductor",
            agent: nil,
            thoughtLevel: nil,
            model: nil,
            workdir: "~/projects/conductor",
            status: "completed",
            stopReason: nil,
            errorCode: nil,
            errorMessage: nil,
            createdAt: "2026-10-25T09:00:00Z",
            startedAt: "2026-10-25T09:00:00Z",
            finishedAt: "2026-10-25T09:02:00Z",
            usage: nil,
            response: nil,
            resumedFrom: nil,
            waitKind: nil,
            waitingRequest: nil,
            stepsTotal: 1,
            templateName: "dev-pipeline"
        )
        let runningTurn = Turn(
            turnID: "campus-turn-2",
            sessionID: sessionID,
            provider: "conductor",
            agent: nil,
            thoughtLevel: nil,
            model: nil,
            workdir: "~/projects/conductor",
            status: "running",
            stopReason: nil,
            errorCode: nil,
            errorMessage: nil,
            createdAt: "2026-10-25T11:56:49Z",
            startedAt: "2026-10-25T11:56:49Z",
            finishedAt: nil,
            usage: nil,
            response: nil,
            resumedFrom: nil,
            waitKind: nil,
            waitingRequest: nil,
            stepsTotal: 1,
            templateName: "dev-pipeline"
        )
        TimelineReducer.loadTurns(&state, [earlierTurn, runningTurn])
        state.title = "支付模块重构"

        let textBlock: (String) -> JSONValue = { text in
            .object(["type": .string("text"), "text": .string(text)])
        }
        let attachmentBlock: (String) -> JSONValue = { name in
            .object([
                "type": .string("resource_link"),
                "uri": .string("file:///uploads/sessions/campus-payment-storage/\(name)"),
                "name": .string(name),
            ])
        }
        let userText = "补充：迁移章节加回滚策略"
        let messages = [
            MessageItem(
                id: 1,
                turnID: runningTurn.turnID,
                sessionID: sessionID,
                messageID: "campus-user-input",
                role: "user",
                subagent: nil,
                origin: "podium",
                content: [
                    textBlock(userText),
                    attachmentBlock("migration-check.png"),
                    attachmentBlock("spec.txt"),
                    attachmentBlock("ledger.bin"),
                ],
                text: userText,
                startedAt: "2026-10-25T11:56:49Z",
                endedAt: "2026-10-25T11:56:49Z",
                jobID: nil,
                requestID: nil
            ),
            MessageItem(
                id: 2,
                turnID: runningTurn.turnID,
                sessionID: sessionID,
                messageID: "campus-cody-thinking",
                role: "reasoning",
                subagent: "cody",
                origin: "agent",
                content: [textBlock("需要先确认 pg_dump 的窗口期…")],
                text: "需要先确认 pg_dump 的窗口期…",
                startedAt: "2026-10-25T11:57:10Z",
                endedAt: "2026-10-25T11:57:14Z",
                jobID: "campus-cody-job",
                requestID: nil
            ),
            MessageItem(
                id: 3,
                turnID: runningTurn.turnID,
                sessionID: sessionID,
                messageID: "campus-cody-response",
                role: "assistant",
                subagent: "cody",
                origin: "agent",
                content: [textBlock("双写窗口期建议避开周五峰值，先在影子库校验。")],
                text: "双写窗口期建议避开周五峰值，先在影子库校验。",
                startedAt: "2026-10-25T11:59:00Z",
                endedAt: "2026-10-25T11:59:30Z",
                jobID: "campus-cody-job",
                requestID: nil
            ),
        ]
        TimelineReducer.loadMessages(&state, turnID: runningTurn.turnID, messages)

        guard var entry = state.turns[runningTurn.turnID] else { return }
        entry.toolCalls = [
            ToolCallRecord(
                toolCallID: "campus-tool-read",
                turnID: runningTurn.turnID,
                jobID: "campus-cody-job",
                subagent: "cody",
                title: "Read migration/runbook.md",
                name: "Read",
                kind: "read",
                action: "read",
                status: "completed",
                targets: nil,
                content: nil,
                startedAt: "2026-10-25T11:57:20Z",
                endedAt: "2026-10-25T11:57:24.2Z",
                raw: nil
            ),
            ToolCallRecord(
                toolCallID: "campus-tool-bash",
                turnID: runningTurn.turnID,
                jobID: "campus-cody-job",
                subagent: "cody",
                title: "Bash pg_dump --schema-only",
                name: "Bash",
                kind: "shell",
                action: "execute",
                status: "completed",
                targets: nil,
                content: nil,
                startedAt: "2026-10-25T11:57:30Z",
                endedAt: "2026-10-25T11:57:48.6Z",
                raw: nil
            ),
            ToolCallRecord(
                toolCallID: "campus-tool-schema",
                turnID: runningTurn.turnID,
                jobID: "campus-cody-job",
                subagent: "cody",
                title: "Read schema.sql",
                name: "Read",
                kind: "read",
                action: "read",
                status: "completed",
                targets: nil,
                content: nil,
                startedAt: "2026-10-25T11:58:00Z",
                endedAt: "2026-10-25T11:58:03Z",
                raw: nil
            ),
            ToolCallRecord(
                toolCallID: "campus-tool-verify",
                turnID: runningTurn.turnID,
                jobID: "campus-cody-job",
                subagent: "cody",
                title: "Bash verify migration",
                name: "Bash",
                kind: "shell",
                action: "execute",
                status: "completed",
                targets: nil,
                content: nil,
                startedAt: "2026-10-25T11:58:10Z",
                endedAt: "2026-10-25T11:58:18Z",
                raw: nil
            ),
        ]
        state.turns[runningTurn.turnID] = entry
        phase = .live
        historyLoaded = true
    }

    private func loadStopThisTurnVisualData() {
        loadRunningSessionVisualData()

        let turnID = "campus-turn-1"
        let jobsJSON = """
        [
          {"job_id":"campus-stop-job-1","turn_id":"\(turnID)","session_id":"\(sessionID)","kind":"step","step_id":"archer","iteration":1,"seq":1,"provider":"conductor","agent":"archer","status":"completed","created_at":"2026-10-25T09:00:00Z","started_at":"2026-10-25T09:00:00Z","finished_at":"2026-10-25T09:00:38.2Z","step_type":"agent"},
          {"job_id":"campus-stop-job-2","turn_id":"\(turnID)","session_id":"\(sessionID)","kind":"step","step_id":"formatter","iteration":1,"seq":2,"provider":"conductor","agent":"archer__formatter","status":"completed","created_at":"2026-10-25T09:00:38.2Z","started_at":"2026-10-25T09:00:38.2Z","finished_at":"2026-10-25T09:00:42.1Z","step_type":"agent"}
        ]
        """
        if let jobs = try? JSONDecoder().decode([Job].self, from: Data(jobsJSON.utf8)) {
            TimelineReducer.loadJobs(&state, turnID: turnID, jobs)
        }

        let request = MessageItem(
            id: 10,
            turnID: turnID,
            sessionID: sessionID,
            messageID: "campus-stop-earlier-user",
            role: "user",
            subagent: nil,
            origin: "podium",
            content: [],
            text: "把对账模块的存储引擎改为 PostgreSQL 方案",
            startedAt: "2026-10-25T09:00:00Z",
            endedAt: "2026-10-25T09:00:00Z",
            jobID: nil,
            requestID: nil
        )
        TimelineReducer.loadMessages(&state, turnID: turnID, [request])

        guard var entry = state.turns[turnID] else { return }
        entry.toolCalls = [
            ToolCallRecord(
                toolCallID: "campus-stop-edit",
                turnID: turnID,
                jobID: "campus-stop-job-1",
                subagent: "archer",
                title: "Edit src/payment/core.py",
                name: "Edit",
                kind: "edit",
                action: "edit",
                status: "success",
                targets: nil,
                content: nil,
                startedAt: "2026-10-25T09:00:02Z",
                endedAt: "2026-10-25T09:00:14Z",
                raw: nil
            ),
            ToolCallRecord(
                toolCallID: "campus-stop-write",
                turnID: turnID,
                jobID: "campus-stop-job-1",
                subagent: "archer",
                title: "Write .opencode/plans/payment-refactor.md",
                name: "Write",
                kind: "write",
                action: "write",
                status: "success",
                targets: nil,
                content: nil,
                startedAt: "2026-10-25T09:00:16Z",
                endedAt: "2026-10-25T09:00:38.2Z",
                raw: nil
            ),
        ]
        state.turns[turnID] = entry
    }

    private func loadQueueDeckVisualData() {
        state = TimelineState()
        let earlierTurn = Turn(
            turnID: "campus-queue-turn-1",
            sessionID: sessionID,
            provider: "conductor",
            agent: nil,
            thoughtLevel: nil,
            model: nil,
            workdir: "~/projects/conductor",
            status: "completed",
            stopReason: nil,
            errorCode: nil,
            errorMessage: nil,
            createdAt: "2026-10-25T09:00:00Z",
            startedAt: "2026-10-25T09:00:00Z",
            finishedAt: "2026-10-25T09:00:42.1Z",
            usage: nil,
            response: nil,
            resumedFrom: nil,
            waitKind: nil,
            waitingRequest: nil,
            stepsTotal: 1,
            templateName: "dev-pipeline"
        )
        let runningTurn = Turn(
            turnID: "campus-queue-turn-2",
            sessionID: sessionID,
            provider: "conductor",
            agent: nil,
            thoughtLevel: nil,
            model: nil,
            workdir: "~/projects/conductor",
            status: "running",
            stopReason: nil,
            errorCode: nil,
            errorMessage: nil,
            createdAt: "2026-10-25T11:56:49Z",
            startedAt: "2026-10-25T11:56:49Z",
            finishedAt: nil,
            usage: nil,
            response: nil,
            resumedFrom: nil,
            waitKind: nil,
            waitingRequest: nil,
            stepsTotal: 3,
            templateName: "dev-pipeline"
        )
        TimelineReducer.loadTurns(&state, [earlierTurn, runningTurn])
        state.title = "支付模块重构"

        let jobsJSON = """
        [
          {"job_id":"campus-queue-job-1","turn_id":"campus-queue-turn-2","session_id":"\(sessionID)","kind":"step","step_id":"schema","iteration":1,"seq":1,"provider":"conductor","agent":"schema","status":"completed","created_at":"2026-10-25T11:56:50Z","started_at":"2026-10-25T11:56:50Z","finished_at":"2026-10-25T11:56:54Z","step_type":"agent"},
          {"job_id":"campus-queue-job-2","turn_id":"campus-queue-turn-2","session_id":"\(sessionID)","kind":"step","step_id":"migration","iteration":1,"seq":2,"provider":"conductor","agent":"migration","status":"completed","created_at":"2026-10-25T11:56:55Z","started_at":"2026-10-25T11:56:55Z","finished_at":"2026-10-25T11:56:59Z","step_type":"agent"},
          {"job_id":"campus-queue-job-3","turn_id":"campus-queue-turn-2","session_id":"\(sessionID)","kind":"step","step_id":"review","iteration":1,"seq":3,"provider":"conductor","agent":"clara_review","status":"running","created_at":"2026-10-25T11:57:00Z","started_at":"2026-10-25T11:57:00Z","step_type":"agent"}
        ]
        """
        if let jobs = try? JSONDecoder().decode([Job].self, from: Data(jobsJSON.utf8)) {
            TimelineReducer.loadJobs(&state, turnID: runningTurn.turnID, jobs)
        }

        let messages = [
            MessageItem(
                id: 1,
                turnID: earlierTurn.turnID,
                sessionID: sessionID,
                messageID: "campus-queue-earlier-user",
                role: "user",
                subagent: nil,
                origin: "podium",
                content: [],
                text: "把对账模块的存储引擎改为 PostgreSQL 方案",
                startedAt: "2026-10-25T09:00:00Z",
                endedAt: "2026-10-25T09:00:00Z",
                jobID: nil,
                requestID: nil
            ),
            MessageItem(
                id: 2,
                turnID: runningTurn.turnID,
                sessionID: sessionID,
                messageID: "campus-queue-current-user",
                role: "user",
                subagent: nil,
                origin: "podium",
                content: [],
                text: "补充：数据库选型确定后更新迁移章节",
                startedAt: "2026-10-25T11:56:49Z",
                endedAt: "2026-10-25T11:56:49Z",
                jobID: nil,
                requestID: nil
            ),
            MessageItem(
                id: 3,
                turnID: runningTurn.turnID,
                sessionID: sessionID,
                messageID: "campus-queue-thinking",
                role: "reasoning",
                subagent: nil,
                origin: "agent",
                content: [],
                text: "需要先确认数据库迁移步骤。",
                startedAt: "2026-10-25T11:57:00Z",
                endedAt: "2026-10-25T11:57:06.8Z",
                jobID: nil,
                requestID: nil
            ),
        ]
        TimelineReducer.loadMessages(
            &state,
            turnID: earlierTurn.turnID,
            [messages[0]]
        )
        TimelineReducer.loadMessages(
            &state,
            turnID: runningTurn.turnID,
            Array(messages.dropFirst())
        )

        var queue = [
            QueueItem(
                queueID: "campus-queue-1",
                sessionID: sessionID,
                createdAt: "2026-10-25T11:57:10Z",
                provider: "conductor",
                agent: nil,
                thoughtLevel: nil,
                model: nil,
                workdir: "~/projects/conductor",
                prompt: [
                    .text("把对账模块的存储引擎改为 PostgreSQL 方案"),
                    .resourceLink(uri: "file:///migration.png", name: "migration.png"),
                    .resourceLink(uri: "file:///runbook.md", name: "runbook.md"),
                ],
                conductorTemplate: .init(name: "dev-pipeline"),
                autoChooseEnabled: false,
                preferred: true
            ),
            QueueItem(
                queueID: "campus-queue-2",
                sessionID: sessionID,
                createdAt: "2026-10-25T11:57:20Z",
                provider: "conductor",
                agent: nil,
                thoughtLevel: nil,
                model: nil,
                workdir: "~/projects/conductor",
                prompt: [
                    .text("更新 README 安装章节，补充从备份恢复的步骤"),
                    .resourceLink(uri: "file:///runbook.md", name: "runbook.md"),
                ],
                conductorTemplate: .init(name: "dev-pipeline"),
                autoChooseEnabled: false,
                preferred: false
            ),
            QueueItem(
                queueID: "campus-queue-3",
                sessionID: sessionID,
                createdAt: "2026-10-25T11:57:30Z",
                provider: "conductor",
                agent: nil,
                thoughtLevel: nil,
                model: nil,
                workdir: "~/projects/conductor",
                prompt: [.text("跑完这轮后把迁移脚本提交到 dev 分支")],
                conductorTemplate: .init(name: "dev-pipeline"),
                autoChooseEnabled: false,
                preferred: false
            ),
        ]
        if SettingsVisualFixture.usesQueueDeckTallData {
            queue.append(contentsOf: [
                QueueItem(
                    queueID: "campus-queue-4",
                    sessionID: sessionID,
                    createdAt: "2026-10-25T11:57:40Z",
                    provider: "conductor",
                    agent: nil,
                    thoughtLevel: nil,
                    model: nil,
                    workdir: "~/projects/conductor",
                    prompt: [.text("给 ledger.bin 的解析加上单元测试")],
                    conductorTemplate: .init(name: "dev-pipeline"),
                    autoChooseEnabled: false,
                    preferred: false
                ),
                QueueItem(
                    queueID: "campus-queue-5",
                    sessionID: sessionID,
                    createdAt: "2026-10-25T11:57:50Z",
                    provider: "conductor",
                    agent: nil,
                    thoughtLevel: nil,
                    model: nil,
                    workdir: "~/projects/conductor",
                    prompt: [
                        .text("核对 rollback.md 里的回滚顺序"),
                        .resourceLink(uri: "file:///rollback.md", name: "rollback.md"),
                    ],
                    conductorTemplate: .init(name: "dev-pipeline"),
                    autoChooseEnabled: false,
                    preferred: false
                ),
                QueueItem(
                    queueID: "campus-queue-6",
                    sessionID: sessionID,
                    createdAt: "2026-10-25T11:58:00Z",
                    provider: "conductor",
                    agent: nil,
                    thoughtLevel: nil,
                    model: nil,
                    workdir: "~/projects/conductor",
                    prompt: [.text("发布前更新 VERSION.md 和变更日志")],
                    conductorTemplate: .init(name: "dev-pipeline"),
                    autoChooseEnabled: false,
                    preferred: false
                ),
                QueueItem(
                    queueID: "campus-queue-7",
                    sessionID: sessionID,
                    createdAt: "2026-10-25T11:58:10Z",
                    provider: "conductor",
                    agent: nil,
                    thoughtLevel: nil,
                    model: nil,
                    workdir: "~/projects/conductor",
                    prompt: [.text("检查发布清单并准备回滚说明")],
                    conductorTemplate: .init(name: "dev-pipeline"),
                    autoChooseEnabled: false,
                    preferred: false
                ),
            ])
        }
        state.queue = queue
        phase = .live
        historyLoaded = true
    }

    private func handle(_ event: SessionChannelEvent) async {
        switch event {
        case .subscribed:
            historyLoadTask?.cancel()
            if historyLoaded {
                // Keep the existing table visible while missed changes are
                // fetched. Only the first history load needs a loading view.
                phase = .live
                historyLoadTask = Task { [weak self] in
                    await self?.refillAfterReconnect()
                }
            } else {
                phase = .loading
                historyLoadTask = Task { [weak self] in
                    await self?.loadHistory()
                }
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
        // Frames apply immediately, exactly like the web console: every
        // reducer path is a keyed upsert, and the event deduper keeps the
        // later history/replay of the same events from doubling anything.
        // Holding frames until the whole paged history finishes froze the
        // message area on large sessions (issue #313 D1).
        applyNow(frame)
    }

    private func applyNow(_ frame: SessionFrame) {
        if case .queue = frame {
            queueFrameRevision += 1
        }
        if case .event(let event, let frameTurnID, _) = frame {
            if event.seq == nil {
                // Live frames register dedup only; the cursor stays on REST
                // values so a reconnect refetches them (api.md §7).
                guard deduper.noteLive(eventID: event.eventID) else { return }
            }
        }
        TimelineReducer.apply(&state, frame: frame, sessionID: sessionID)
        timelineContentUpdateID += 1
        objectWillChange.send()
        scheduleCacheSave()
        if case .turn(let turn) = frame, turn.isTerminal,
           terminalCache != nil, terminalCaptureInFlight.insert(turn.turnID).inserted {
            let generation = loadGeneration
            Task { [weak self] in
                guard let self else { return }
                defer { self.terminalCaptureInFlight.remove(turn.turnID) }
                guard let history = try? await self.fetchTurnHistory(turn),
                      generation == self.loadGeneration else { return }
                self.applyHistories([history])
                self.writeCacheNow()
            }
        }
    }

    // MARK: - History load (subscribe → load → merge)

    // The old full-session readers (paged loops over every turn, every
    // message) are gone: opens read the disk cache and one newest turn
    // page, older pages arrive on demand (issue #315).

    private struct TurnHistory: Sendable {
        let turn: Turn
        let messages: [MessageItem]
        let jobs: [Job]
        let snapshot: TurnSnapshotResponse?
        let events: [StoredEvent]
        let lastSeq: Int
        let hasMoreEvents: Bool
        let cachedEntry: TurnEntry?
    }

    /// Fetches one turn. Its independent message, job, and history requests
    /// run together. Running turns fetch only the first event page here.
    private func fetchTurnHistory(_ turn: Turn) async throws -> TurnHistory {
        if turn.isTerminal,
           let cached = await terminalCache?.load(
               serverID: server.id.uuidString,
               sessionID: sessionID,
               turnID: turn.turnID
           ) {
            return TurnHistory(
                turn: turn, messages: [], jobs: [], snapshot: nil,
                events: [], lastSeq: 0, hasMoreEvents: false, cachedEntry: cached
            )
        }
        async let messages = fetchMessages(turnID: turn.turnID)
        async let jobs = fetchJobs(turnID: turn.turnID)
        if turn.isTerminal {
            async let snapshot = repository.snapshot(
                sessionID: sessionID, turnID: turn.turnID
            )
            return try await TurnHistory(
                turn: turn, messages: messages, jobs: jobs,
                snapshot: snapshot, events: [], lastSeq: 0,
                hasMoreEvents: false, cachedEntry: nil
            )
        }
        async let eventHistory = fetchEvents(turnID: turn.turnID)
        let (events, lastSeq, hasMoreEvents) = try await eventHistory
        return try await TurnHistory(
            turn: turn, messages: messages, jobs: jobs,
            snapshot: nil, events: events, lastSeq: lastSeq,
            hasMoreEvents: hasMoreEvents, cachedEntry: nil
        )
    }

    private func fetchMessages(turnID: String) async throws -> [MessageItem] {
        var messages: [MessageItem] = []
        var offset = 0
        while true {
            let page = try await repository.turnMessagesPage(
                sessionID: sessionID, turnID: turnID,
                limit: SessionRepository.turnDetailPageSize, offset: offset
            )
            messages.append(contentsOf: page.items)
            offset += page.items.count
            if page.items.isEmpty || offset >= page.total { break }
        }
        return messages
    }

    private func fetchJobs(turnID: String) async throws -> [Job] {
        var jobs: [Job] = []
        var offset = 0
        while true {
            let page = try await repository.jobPage(
                sessionID: sessionID, turnID: turnID,
                limit: SessionRepository.turnDetailPageSize, offset: offset
            )
            jobs.append(contentsOf: page.items)
            offset += page.items.count
            if page.items.isEmpty || offset >= page.total { break }
        }
        return jobs
    }

    private func fetchEvents(turnID: String) async throws -> ([StoredEvent], Int, Bool) {
        // A running turn may have hundreds of events. The first small page
        // makes the turn visible; the remaining pages join the live timeline.
        let page = try await repository.events(
            sessionID: sessionID, turnID: turnID, afterSeq: 0, limit: 100
        )
        let cursor = page.compactMap(\.seq).max() ?? 0
        return (page, cursor, page.count == 100 && cursor > 0)
    }

    private func applyHistories(_ histories: [TurnHistory]) {
        var updated = state
        for history in histories.reversed() {
            let turnID = history.turn.turnID
            if let cached = history.cachedEntry {
                updated.turns[turnID] = cached
            }
            TimelineReducer.upsertTurn(&updated, history.turn)
            TimelineReducer.loadMessages(&updated, turnID: turnID, history.messages)
            TimelineReducer.loadJobs(&updated, turnID: turnID, history.jobs)
            for event in deduper.mergeBackfill(history.events) {
                TimelineReducer.applyEvent(
                    &updated, event: event, frameTurnID: turnID, frameJobID: event.jobID
                )
            }
            if let snapshot = history.snapshot {
                TimelineReducer.loadSnapshot(&updated, turnID: turnID, snapshot: snapshot)
            }
            seqCursors[turnID] = max(seqCursors[turnID] ?? 0, history.lastSeq)
            if history.hasMoreEvents {
                let generation = loadGeneration
                let sessionID = sessionID
                Task { [weak self] in
                    await self?.replayEvents(
                        sessionID: sessionID, turnID: turnID,
                        fromSeq: history.lastSeq, generation: generation
                    )
                }
            }
            if history.turn.isTerminal, history.cachedEntry == nil,
               let entry = updated.turns[turnID], let terminalCache {
                let serverID = server.id.uuidString
                let sessionID = sessionID
                Task.detached(priority: .utility) {
                    await terminalCache.save(
                        entry, serverID: serverID, sessionID: sessionID
                    )
                }
            }
        }
        state = updated
    }

    /// Publishes the newest turn first, then the other turns as they are
    /// ready. Older pages still require a pull from the top.
    private func loadHistory() async {
        loadGeneration += 1
        let generation = loadGeneration
        let loadStarted = Date()
        defer {
            SessionConsoleModel.logLoadStep("history total", since: loadStarted)
        }
        do {
            // 1. The newest turn page — the server lists turns newest-first
            // (store.py `ORDER BY rowid DESC`), so offset 0 is exactly the
            // page the reader lands on.
            let page = try await repository.turnPage(
                sessionID: sessionID,
                limit: SessionRepository.turnPageSize,
                offset: 0
            )
            guard generation == loadGeneration else { return }
            olderTurnsTotal = page.total
            loadedFromTurnPages = page.items.count
            historyLoaded = true
            if page.items.isEmpty {
                phase = .live
            }
            let queueRevision = queueFrameRevision
            let queueTask = Task { try? await repository.queue(sessionID: sessionID) }
            let detailTask = Task { try? await repository.sessionDetail(sessionID: sessionID) }
            defer {
                queueTask.cancel()
                detailTask.cancel()
            }
            var failedTurns = 0
            if let newest = page.items.first {
                if let history = try? await fetchTurnHistory(newest) {
                    guard generation == loadGeneration, !Task.isCancelled else { return }
                    applyHistories([history])
                    phase = .live
                    objectWillChange.send()
                } else {
                    failedTurns += 1
                }
            }
            await withTaskGroup(of: TurnHistory?.self) { group in
                for turn in page.items.dropFirst() {
                    group.addTask { [self] in
                        try? await fetchTurnHistory(turn)
                    }
                }
                for await history in group {
                    guard generation == loadGeneration, !Task.isCancelled else {
                        group.cancelAll()
                        return
                    }
                    guard let history else {
                        failedTurns += 1
                        continue
                    }
                    applyHistories([history])
                    phase = .live
                    objectWillChange.send()
                }
            }
            guard generation == loadGeneration, !Task.isCancelled else { return }
            if let queue = await queueTask.value,
               queueRevision == queueFrameRevision {
                TimelineReducer.loadQueue(&state, queue)
            }
            if let detail = await detailTask.value, state.title == nil {
                state.title = detail.title
            }
            loadError = failedTurns == 0 ? nil : "Some turns could not be loaded. Try again."
            phase = state.order.isEmpty && !page.items.isEmpty ? .offline : .live
            writeCacheNow()
        } catch {
            loadError = (error as? LocalizedError)?.errorDescription ?? "Loading the session history failed."
            phase = .offline
        }
        objectWillChange.send()
    }

    /// Loads one older page only after the reader pulls at the top. The
    /// existing timeline remains visible until the complete page is ready.
    func loadOlderTurns() async {
        guard !olderFetchInFlight else { return }
        guard let total = olderTurnsTotal, loadedFromTurnPages < total else { return }
        olderFetchInFlight = true
        defer { olderFetchInFlight = false }
        let generation = loadGeneration
        do {
            let page = try await repository.turnPage(
                sessionID: sessionID,
                limit: SessionRepository.turnPageSize,
                offset: loadedFromTurnPages
            )
            let histories = try await withThrowingTaskGroup(of: TurnHistory.self) { group in
                for turn in page.items {
                    group.addTask { [self] in
                        try await fetchTurnHistory(turn)
                    }
                }
                var collected: [TurnHistory] = []
                for try await history in group {
                    collected.append(history)
                }
                return collected
            }
            guard generation == loadGeneration else { return }
            olderTurnsTotal = page.total
            loadedFromTurnPages += page.items.count
            applyHistories(histories)
            loadError = nil
            writeCacheNow()
        } catch {
            loadError = (error as? LocalizedError)?.errorDescription
                ?? "Loading older turns failed. Pull down to retry."
        }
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
            guard generation == loadGeneration, !Task.isCancelled else { return }
            let fresh = deduper.mergeBackfill(items)
            for event in fresh {
                TimelineReducer.applyEvent(&state, event: event, frameTurnID: turnID, frameJobID: event.jobID)
            }
            if items.isEmpty { break }
            if let maxSeq = items.compactMap({ $0.seq }).max() {
                cursor = maxSeq
                seqCursors[turnID] = max(seqCursors[turnID] ?? 0, cursor)
            } else {
                // Items without seq cannot advance the cursor; avoid looping.
                break
            }
            objectWillChange.send()
            if items.count < 500 {
                break
            }
        }
        seqCursors[turnID] = max(seqCursors[turnID] ?? 0, cursor)
    }

    // MARK: - Reconnect refill

    /// After a reconnect (and after a cache-first open): refresh the newest
    /// turn page and the queue, pull details for turns this console has not
    /// seen, replay the event gap for known running turns and re-snapshot
    /// known turns that finished while offline. Messages of known turns are
    /// immutable rows, so they are never re-read. Displayed content is
    /// never cleared.
    private func refillAfterReconnect() async {
        loadGeneration += 1
        let generation = loadGeneration
        // Which turns this console already knew, captured before the fresh
        // page lands — merging inserts every turn into the state, so a
        // check against the state afterwards would never find a "new" turn.
        let knownTurnIDs = Set(state.turns.keys)
        let previouslyActive = Set(state.turns.values.filter { !$0.turn.isTerminal }.map { $0.turn.turnID })
        do {
            let page = try await repository.turnPage(
                sessionID: sessionID,
                limit: SessionRepository.turnPageSize,
                offset: 0
            )
            guard generation == loadGeneration else { return }
            olderTurnsTotal = page.total
            loadedFromTurnPages = max(
                loadedFromTurnPages + page.items.filter { !knownTurnIDs.contains($0.turnID) }.count,
                page.items.count
            )
            TimelineReducer.loadTurns(&state, page.items.filter {
                knownTurnIDs.contains($0.turnID)
            })
            objectWillChange.send()

            let changed = page.items.filter {
                !knownTurnIDs.contains($0.turnID)
                    || (previouslyActive.contains($0.turnID) && $0.isTerminal)
            }
            await withTaskGroup(of: TurnHistory?.self) { group in
                for turn in changed {
                    group.addTask { [self] in
                        try? await fetchTurnHistory(turn)
                    }
                }
                for await history in group {
                    guard generation == loadGeneration, !Task.isCancelled else {
                        group.cancelAll()
                        return
                    }
                    guard let history else { continue }
                    applyHistories([history])
                    objectWillChange.send()
                }
            }
            guard generation == loadGeneration, !Task.isCancelled else { return }

            for turn in page.items where knownTurnIDs.contains(turn.turnID)
                && !turn.isTerminal {
                    await replayEvents(
                        sessionID: sessionID,
                        turnID: turn.turnID,
                        fromSeq: seqCursors[turn.turnID] ?? 0,
                        generation: generation
                    )
            }
            let queueRevision = queueFrameRevision
            let queue = try await repository.queue(sessionID: sessionID)
            guard generation == loadGeneration else { return }
            if queueRevision == queueFrameRevision {
                TimelineReducer.loadQueue(&state, queue)
            }
            loadError = nil
            writeCacheNow()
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
        historyLoadTask?.cancel()
        if historyLoaded {
            historyLoadTask = Task { [weak self] in
                await self?.refillAfterReconnect()
            }
        } else {
            historyLoadTask = Task { [weak self] in
                await self?.loadHistory()
            }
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
    var waiting: WaitingContext? {
        guard let entry = state.activeTurnEntry else { return nil }
        let job = entry.waitingJobID.flatMap { jobID in
            entry.jobs.first(where: {
                $0.jobID == jobID && $0.isWaitingHuman
            })
        }
        guard let request = job?.waitingRequest ?? entry.turn.waitingRequest else {
            return nil
        }
        var turn = entry.turn
        turn.waitKind = job?.waitKind ?? turn.waitKind ?? "declared"
        turn.waitingRequest = request
        return WaitingContext(
            turn: turn,
            jobID: job?.jobID,
            request: request
        )
    }

    /// The waiting state's change key for view observers. Declared waits
    /// may carry no `request_id`, and two-phase declared waits move between
    /// `choice` and `input` — so the key folds the turn, job, wait kind,
    /// phase and request id together. Any of them changing (including
    /// entering or leaving the wait) means the composer must re-sync.
    var waitingKey: String {
        waiting?.identityKey ?? ""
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
            let response = try await repository.appendTurn(sessionID: sessionID, body)
            if response.isQueued {
                // A queued publish is not a turn yet. Refresh the queue so a
                // missed live frame cannot make it look like a new turn.
                if let queue = try? await repository.queue(sessionID: sessionID) {
                    TimelineReducer.loadQueue(&state, queue)
                    objectWillChange.send()
                }
            } else {
                timelineFollowRequestID += 1
            }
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
            sessionID: sessionID, limit: SessionRepository.turnDetailPageSize, offset: 0
        ) {
            TimelineReducer.loadTurns(&state, page.items)
            for turn in page.items {
                guard state.turns[turn.turnID]?.messages.isEmpty == true else { continue }
                if let messages = try? await repository.turnMessagesPage(
                    sessionID: sessionID, turnID: turn.turnID,
                    limit: SessionRepository.turnDetailPageSize, offset: 0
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
            sessionID: sessionID, limit: SessionRepository.turnDetailPageSize, offset: 0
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
        let submittedWait = waiting.flatMap {
            $0.turn.turnID == turnID ? $0 : nil
        }
        busyActions.insert(.answering)
        defer { busyActions.remove(.answering) }
        do {
            actionError = nil
            let response = try await repository.submitHumanInput(
                sessionID: sessionID, turnID: turnID, body: body
            )
            await refreshAfterHumanInput(turnID: turnID, jobID: response.jobID)
            return true
        } catch let error as PodiumAPIError where error.isTimeout {
            if await timedOutTurnStopsWaiting(turnID: turnID) {
                return true
            }
            actionError = "The answer timed out and the step still waits. Your entries are kept — check the timeline, then try again."
            return false
        } catch let error as PodiumAPIError {
            if case .api(let code, let message, _) = error, code == "not_waiting" {
                await refreshAfterHumanInput(turnID: turnID, jobID: nil)
                let currentWait = waiting.flatMap {
                    $0.turn.turnID == turnID ? $0 : nil
                }
                if let submittedWait {
                    if let currentWait,
                       submittedWait.representsSameWait(as: currentWait) {
                        actionError = message.isEmpty ? error.errorDescription : message
                        return false
                    }
                    return true
                }
                actionError = message.isEmpty ? error.errorDescription : message
                return false
            }
            actionError = error.errorDescription
            return false
        } catch {
            actionError = (error as? LocalizedError)?.errorDescription ?? "Submitting the answer failed."
            return false
        }
    }

    /// Refreshes the resources changed by a human answer. The response only
    /// carries a job id and status; the current turn and job records carry
    /// the next declared phase, cleared wait fields, and the saved answer.
    private func refreshAfterHumanInput(turnID: String, jobID: String?) async {
        if let turn = try? await repository.turn(sessionID: sessionID, turnID: turnID) {
            TimelineReducer.upsertTurn(&state, turn)
        }
        if let jobs = try? await repository.jobPage(
            sessionID: sessionID,
            turnID: turnID,
            limit: SessionRepository.turnDetailPageSize,
            offset: 0
        ) {
            let ordered = jobID == nil
                ? jobs.items
                : jobs.items.sorted { ($0.jobID == jobID) && ($1.jobID != jobID) }
            TimelineReducer.loadJobs(&state, turnID: turnID, ordered)
        }
        if let messages = try? await repository.turnMessagesPage(
            sessionID: sessionID,
            turnID: turnID,
            limit: SessionRepository.turnDetailPageSize,
            offset: 0
        ) {
            TimelineReducer.loadMessages(&state, turnID: turnID, messages.items)
        }
        objectWillChange.send()
    }

    /// Re-reads one turn after an answer timeout; true when the turn was
    /// found and no longer carries a waiting request.
    private func timedOutTurnStopsWaiting(turnID: String) async -> Bool {
        guard let page = try? await repository.turnPage(
            sessionID: sessionID, limit: SessionRepository.turnDetailPageSize, offset: 0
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
            let response = try await repository.runQueued(
                sessionID: sessionID, queueID: item.queueID
            )
            // `dequeue` / `prefer` frames update the list; a refresh keeps
            // the view exact even if a frame was missed.
            if let queue = try? await repository.queue(sessionID: sessionID) {
                TimelineReducer.loadQueue(&state, queue)
                objectWillChange.send()
            }
            if let turnID = response.turnID,
               let turn = try? await repository.turn(sessionID: sessionID, turnID: turnID) {
                TimelineReducer.upsertTurn(&state, turn)
                timelineFollowRequestID += 1
                objectWillChange.send()
            }
            if response.isFailed {
                queueRunStatus = .idle
                actionError = "The queued item produced a failed turn. Open the turn to read the error."
                return
            }
            if response.isPreempting {
                queueRunStatus = .preempting(label: label)
                scheduleQueueStatusClear()
                return
            }
            queueRunStatus = .started
            scheduleQueueStatusClear()
        } catch {
            queueRunStatus = .failed(label: label, queueID: item.queueID)
            actionError = (error as? LocalizedError)?.errorDescription
                ?? "Running the queued item failed."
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
        if SettingsVisualFixture.usesQueueEditData {
            TimelineReducer.applyQueue(
                &state, action: "withdraw", queueID: item.queueID, item: nil
            )
            if refill {
                refillCandidate = item
                editingQueuePrompt = item.promptText
            }
            objectWillChange.send()
            return
        }
        do {
            actionError = nil
            try await repository.withdrawQueued(sessionID: sessionID, queueID: item.queueID)
            TimelineReducer.applyQueue(
                &state, action: "withdraw", queueID: item.queueID, item: nil
            )
            if refill {
                refillCandidate = item
                editingQueuePrompt = item.promptText
            } else {
                withdrawnPrompt = item.promptText
                scheduleWithdrawnToastClear()
            }
            if let queue = try? await repository.queue(sessionID: sessionID) {
                TimelineReducer.loadQueue(&state, queue)
            }
            objectWillChange.send()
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
            switch self?.queueRunStatus ?? .idle {
            case .started, .preempting:
                self?.queueRunStatus = .idle
            case .idle, .starting, .failed:
                break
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

    /// Loads saved routing results when a job or turn reaches a new state.
    func loadTransitionsIfStale(turnID: String, loadKey: String) async {
        guard transitionsLoadedFor[turnID] != loadKey else { return }
        transitionFetchGenerations[turnID, default: 0] += 1
        let generation = transitionFetchGenerations[turnID] ?? 0
        guard let items = try? await repository.transitions(
            sessionID: sessionID, turnID: turnID
        ), transitionFetchGenerations[turnID] == generation else { return }
        transitionsByTurn[turnID] = items
        transitionsLoadedFor[turnID] = loadKey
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



extension SessionConsoleModel {
    /// Issue #314 P3: one-line per-step timing so a hanging history load is
    /// visible in Console.app on a real device.
    static func logLoadStep(_ name: String, since start: Date) {
        let ms = Int(Date().timeIntervalSince(start) * 1000)
        print("[session-load] \(name): \(ms)ms")
    }
}
