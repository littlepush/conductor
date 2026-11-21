import Foundation

/// One streaming message aggregation: the readable text being assembled
/// from `message_chunk` events until the closed `message` frame replaces it.
/// Chunks replay on reconnect, so every applied chunk is remembered by its
/// event id — a repeated chunk never doubles the text.
struct LiveMessage: Sendable, Equatable, Identifiable {
    let messageID: String
    /// `assistant` or `reasoning` (chunks carry no other roles).
    let role: String
    let subagent: String?
    /// Owning job from the frame wrapper — grouping uses (sub-agent, job),
    /// so two jobs running the same sub-agent name stay separate.
    let jobID: String?
    var text: String
    let startedAt: String
    var appliedEventIDs: Set<String>

    /// Streaming aggregations are keyed by the full persistent message
    /// identity (message id, role, sub-agent, job) — api.md §5: different
    /// jobs of one turn may reuse the same `message_id`, so leaving the job
    /// out would merge two streams into one row and let a closed frame from
    /// one job remove another job's aggregation. A closed frame only
    /// replaces its own identity's aggregation.
    static func key(messageID: String, role: String, subagent: String?, jobID: String?) -> String {
        "\(messageID)/\(role)/\(subagent ?? "-")/\(jobID ?? "-")"
    }

    var id: String {
        Self.key(messageID: messageID, role: role, subagent: subagent, jobID: jobID)
    }
}

/// Everything the console shows for one turn.
struct TurnEntry: Sendable, Equatable {
    var turn: Turn
    /// Step jobs, sorted by `seq` (missing seq sorts last, stable by time).
    var jobs: [Job]
    /// Closed messages, sorted by the server-assigned numeric id.
    var messages: [MessageItem]
    /// Streaming aggregations not yet closed by a `message` frame.
    var liveMessages: [LiveMessage]
    /// Tool calls keyed by `tool_call_id`; each new snapshot replaces the
    /// record in place (api.md §5: events are atomic full snapshots).
    var toolCalls: [ToolCallRecord]
    /// Human request records keyed by `request_id`, in arrival order.
    var humanRequests: [HumanRequestRecord]
    /// Context-usage samples keyed by event id (replays never double-count).
    var usage: [UsageSample]

    init(turn: Turn) {
        self.turn = turn
        self.jobs = []
        self.messages = []
        self.liveMessages = []
        self.toolCalls = []
        self.humanRequests = []
        self.usage = []
    }
}

/// The session console's data state. All mutations go through the reducer
/// below — every path is a keyed upsert (turn by id, job by id, message by
/// id, tool call by id, request by id), so duplicate or out-of-order
/// deliveries converge on one copy, which is what api.md §7 requires.
struct TimelineState: Sendable, Equatable {
    var turns: [String: TurnEntry] = [:]
    /// Turn ids in display order (oldest first, by `created_at` then id).
    var order: [String] = []
    /// The session's queued publishes, FIFO order (head first).
    var queue: [QueueItem] = []
    /// Latest session title seen in `session_title` frames.
    var title: String?

    /// The single active turn (api.md §4.3: at most one per session).
    var activeTurnEntry: TurnEntry? {
        order.compactMap { turns[$0] }.last { $0.turn.isActive }
    }

    /// The waiting request carried by the active turn, when one waits.
    /// An empty `request_id` (declared waits) still counts: the field binds
    /// agent questions to records, it does not gate declared waits.
    var waitingTurnEntry: TurnEntry? {
        activeTurnEntry.flatMap { entry in
            (entry.turn.waitKind != nil && entry.turn.waitingRequest != nil) ? entry : nil
        }
    }
}

/// Reducer entry points. Value mutations on the caller's state; every path
/// is idempotent under replay.
enum TimelineReducer {
    // MARK: - Frames

    static func apply(_ state: inout TimelineState, frame: SessionFrame, sessionID: String) {
        switch frame {
        case .turn(let turn):
            guard turn.sessionID == sessionID else { return }
            upsertTurn(&state, turn)
        case .job(let job):
            guard job.sessionID == sessionID else { return }
            upsertJob(&state, job)
        case .message(let message):
            guard message.sessionID == sessionID else { return }
            upsertMessage(&state, message)
        case .event(let event, let frameTurnID, let frameJobID):
            applyEvent(&state, event: event, frameTurnID: frameTurnID, frameJobID: frameJobID)
        case .queue(let action, let queueID, let item, _):
            applyQueue(&state, action: action, queueID: queueID, item: item)
        case .customSkinsChanged:
            // Server-scope skin notification — not timeline data (the
            // Appearance model consumes it).
            break
        case .sessionTitle(let frameSessionID, let title, _):
            guard frameSessionID == sessionID else { return }
            state.title = title
        case .sessionsChanged, .openedSessionsChanged, .unrecognized:
            break
        }
    }

    // MARK: - Turns

    static func upsertTurn(_ state: inout TimelineState, _ turn: Turn) {
        var entry = state.turns[turn.turnID] ?? TurnEntry(turn: turn)
        let previousStatus = entry.turn.status
        entry.turn = turn
        if turn.isTerminal, !isTerminalStatus(previousStatus) {
            finalizeOnTerminal(&entry, finishedAt: turn.finishedAt)
        }
        state.turns[turn.turnID] = entry
        if !state.order.contains(turn.turnID) {
            state.order.append(turn.turnID)
            resort(&state)
        }
    }

    /// Loads a history page of turns. Existing entries keep their live data
    /// (jobs, messages, tool calls) — only the turn snapshot is replaced,
    /// so frames that arrived during the load are never rolled back.
    static func loadTurns(_ state: inout TimelineState, _ turns: [Turn]) {
        for turn in turns {
            upsertTurn(&state, turn)
        }
    }

    private static func resort(_ state: inout TimelineState) {
        state.order.sort { a, b in
            let ta = state.turns[a]?.turn.createdAt ?? ""
            let tb = state.turns[b]?.turn.createdAt ?? ""
            if ta != tb { return ta < tb }
            return a < b
        }
    }

    /// A turn reaching terminal state closes its open records: tool calls
    /// still running get `cancelled` with the turn's end time (the server
    /// never sends their real end), matching the web console's behavior.
    private static func finalizeOnTerminal(_ entry: inout TurnEntry, finishedAt: String?) {
        entry.toolCalls = entry.toolCalls.map { call in
            guard !call.isTerminal else { return call }
            return ToolCallRecord(
                toolCallID: call.toolCallID, turnID: call.turnID, jobID: call.jobID,
                subagent: call.subagent, title: call.title, name: call.name, kind: call.kind,
                action: call.action, status: "cancelled", targets: call.targets,
                content: call.content, startedAt: call.startedAt,
                endedAt: call.endedAt ?? finishedAt, raw: call.raw
            )
        }
        entry.liveMessages = []
    }

    static func isTerminalStatus(_ status: String) -> Bool {
        ["completed", "failed", "cancelled", "incomplete", "terminated"].contains(status)
    }

    // MARK: - Jobs

    static func upsertJob(_ state: inout TimelineState, _ job: Job) {
        guard var entry = state.turns[job.turnID] else { return }
        if let index = entry.jobs.firstIndex(where: { $0.jobID == job.jobID }) {
            entry.jobs[index] = job
        } else {
            entry.jobs.append(job)
        }
        entry.jobs.sort { a, b in
            let sa = a.seq ?? Int.max
            let sb = b.seq ?? Int.max
            if sa != sb { return sa < sb }
            return a.createdAt < b.createdAt
        }
        // The turn's wait fields mirror the waiting job (the server composes
        // them the same way for REST reads, api.md §4.2f); recomputing from
        // the job list on every job frame keeps the banner in sync both when
        // a wait starts and when it is answered.
        let waiting = entry.jobs.first { $0.isWaitingHuman }
        entry.turn.waitKind = waiting?.waitKind
        entry.turn.waitingRequest = waiting?.waitingRequest
        state.turns[job.turnID] = entry
    }

    static func loadJobs(_ state: inout TimelineState, turnID: String, _ jobs: [Job]) {
        for job in jobs {
            upsertJob(&state, job)
        }
    }

    // MARK: - Messages

    static func upsertMessage(_ state: inout TimelineState, _ message: MessageItem) {
        guard var entry = state.turns[message.turnID] else { return }
        if let index = entry.messages.firstIndex(where: { $0.id == message.id }) {
            entry.messages[index] = message
        } else {
            entry.messages.append(message)
        }
        entry.messages.sort { $0.id < $1.id }
        // The closed message replaces its own streaming aggregation (same
        // persistent identity — api.md §5: message id + role + sub-agent +
        // job); other jobs' aggregations keep running.
        let key = LiveMessage.key(
            messageID: message.messageID, role: message.role,
            subagent: message.subagent, jobID: message.jobID
        )
        entry.liveMessages.removeAll { $0.id == key }
        state.turns[message.turnID] = entry
    }

    static func loadMessages(_ state: inout TimelineState, turnID: String, _ messages: [MessageItem]) {
        guard state.turns[turnID] != nil else { return }
        var entry = state.turns[turnID]!
        var byID = [Int: MessageItem]()
        for message in entry.messages { byID[message.id] = message }
        for message in messages { byID[message.id] = message }
        entry.messages = byID.values.sorted { $0.id < $1.id }
        state.turns[turnID] = entry
    }

    // MARK: - Events

    static func applyEvent(
        _ state: inout TimelineState,
        event: StoredEvent,
        frameTurnID: String,
        frameJobID: String?
    ) {
        switch event.event {
        case "message_chunk":
            applyChunk(&state, event: event, frameTurnID: frameTurnID, frameJobID: frameJobID)
        case "tool_call":
            guard let record = ToolCallRecord.fromEventData(
                event.dataObject, event: event, frameTurnID: frameTurnID, frameJobID: frameJobID
            ) else { return }
            upsertToolCall(&state, record)
        case "human_request":
            guard let record = humanRequestFromEvent(event, frameJobID: frameJobID) else { return }
            guard let target = resolveTarget(state, frameTurnID: frameTurnID),
                  var entry = state.turns[target] else { return }
            if !entry.humanRequests.contains(where: { $0.requestID == record.requestID }) {
                entry.humanRequests.append(record)
                state.turns[target] = entry
            }
        case "human_request_closed":
            let requestID = event.dataObject["request_id"]?.stringValue ?? ""
            guard !requestID.isEmpty else { return }
            guard let target = resolveTarget(state, frameTurnID: frameTurnID),
                  var entry = state.turns[target] else { return }
            guard let index = entry.humanRequests.firstIndex(
                where: { $0.requestID == requestID && $0.closedAt == nil }
            ) else { return }
            let request = entry.humanRequests[index]
            entry.humanRequests[index] = HumanRequestRecord(
                requestID: request.requestID, kind: request.kind, title: request.title,
                description: request.description, options: request.options,
                ts: request.ts, subagent: request.subagent, jobID: request.jobID,
                closedAt: event.ts
            )
            state.turns[target] = entry
        case "usage":
            applyUsage(&state, event: event, frameTurnID: frameTurnID)
        default:
            // notice / plan / session_title / turn_finished / error and any
            // future kinds: surfaced through turn and message frames instead.
            break
        }
    }

    /// Event ownership: the frame's turn id wins when that turn exists; a
    /// replayed event always carries its own turn id, which keeps history
    /// from piling onto the newest turn. Without any known turn (no frames
    /// and no active turn) the event is dropped.
    private static func resolveTarget(_ state: TimelineState, frameTurnID: String) -> String? {
        if state.turns[frameTurnID] != nil {
            return frameTurnID
        }
        return state.order.compactMap { state.turns[$0] }.last { $0.turn.isActive }?.turn.turnID
    }

    private static func humanRequestFromEvent(
        _ event: StoredEvent, frameJobID: String?
    ) -> HumanRequestRecord? {
        let data = event.dataObject
        guard let requestID = data["request_id"]?.stringValue, !requestID.isEmpty else {
            return nil
        }
        return HumanRequestRecord(
            requestID: requestID,
            kind: data["kind"]?.stringValue ?? "",
            title: data["title"]?.stringValue ?? "",
            description: data["description"]?.stringValue ?? "",
            options: data["options"]?.arrayValue?.compactMap { $0.stringValue } ?? [],
            ts: event.ts,
            subagent: event.subagent,
            jobID: frameJobID,
            closedAt: nil
        )
    }

    private static func upsertToolCall(_ state: inout TimelineState, _ record: ToolCallRecord) {
        // Event records always carry their owning turn; without one there
        // is no place to put the record.
        guard let ownerID = record.turnID, var entry = state.turns[ownerID] else { return }
        if let index = entry.toolCalls.firstIndex(where: { $0.toolCallID == record.toolCallID }) {
            entry.toolCalls[index] = record
        } else {
            entry.toolCalls.append(record)
        }
        state.turns[ownerID] = entry
    }

    private static func applyChunk(
        _ state: inout TimelineState,
        event: StoredEvent,
        frameTurnID: String,
        frameJobID: String?
    ) {
        let data = event.dataObject
        guard let messageID = data["message_id"]?.stringValue, !messageID.isEmpty else { return }
        let role = data["role"]?.stringValue == "reasoning" ? "reasoning" : "assistant"
        let subagent = event.subagent
        let text = event.data?.textBlockContent ?? ""
        guard let target = resolveTarget(state, frameTurnID: frameTurnID),
              var entry = state.turns[target] else { return }

        // A closed message with the same triple already present in a terminal
        // turn means the replay caught up — do not restart a stream there.
        let closed = entry.messages.contains {
            $0.messageID == messageID && $0.role == role && ($0.subagent ?? nil) == subagent
        }
        if closed, entry.turn.isTerminal {
            return
        }
        let key = LiveMessage.key(
            messageID: messageID, role: role, subagent: subagent, jobID: frameJobID
        )
        if let index = entry.liveMessages.firstIndex(where: { $0.id == key }) {
            guard !entry.liveMessages[index].appliedEventIDs.contains(event.eventID) else { return }
            entry.liveMessages[index].text += text
            entry.liveMessages[index].appliedEventIDs.insert(event.eventID)
        } else {
            entry.liveMessages.append(LiveMessage(
                messageID: messageID, role: role, subagent: subagent, jobID: frameJobID,
                text: text, startedAt: event.ts, appliedEventIDs: [event.eventID]
            ))
        }
        state.turns[entry.turn.turnID] = entry
    }

    private static func applyUsage(
        _ state: inout TimelineState,
        event: StoredEvent,
        frameTurnID: String
    ) {
        guard let used = event.dataObject["used"]?.doubleValue,
              let target = resolveTarget(state, frameTurnID: frameTurnID),
              var entry = state.turns[target] else { return }
        guard !entry.usage.contains(where: { $0.eventID == event.eventID }) else { return }
        entry.usage.append(UsageSample(
            eventID: event.eventID, ts: event.ts, used: used,
            size: event.dataObject["size"]?.doubleValue
        ))
        state.turns[entry.turn.turnID] = entry
    }

    // MARK: - Terminal snapshot

    /// Applies a snapshot for a terminal turn. The snapshot is a full
    /// replacement (api.md §5), so tool calls and request records are set,
    /// not merged; messages and jobs keep whatever frames and history
    /// already provided.
    static func loadSnapshot(_ state: inout TimelineState, turnID: String, snapshot: TurnSnapshotResponse) {
        guard var entry = state.turns[turnID] else { return }
        // The snapshot's tool items carry no turn id (the request path owns
        // that knowledge) — fill it in so the records land like event ones.
        entry.toolCalls = snapshot.toolCalls.map { $0.assigningTurnID(turnID) }
        var requests = snapshot.humanRequests.map { $0.record }
        // A live record with a closing time (set by a `human_request_closed`
        // event) beats the snapshot row, which never carries that time.
        for (index, request) in requests.enumerated() {
            if let live = entry.humanRequests.first(where: {
                $0.requestID == request.requestID && $0.closedAt != nil
            }) {
                requests[index] = live
            }
        }
        entry.humanRequests = requests
        entry.usage = (snapshot.usage ?? []).map {
            UsageSample(eventID: "snapshot-\(turnID)-\($0.ts)", ts: $0.ts, used: $0.used, size: $0.size)
        }
        state.turns[turnID] = entry
    }

    // MARK: - Queue

    /// Queue frames are not part of the gap-refill sequence (api.md §7) —
    /// after a reconnect the model replaces the whole list from
    /// `GET …/queue`; live frames apply incrementally.
    static func applyQueue(
        _ state: inout TimelineState,
        action: String,
        queueID: String?,
        item: QueueItem?
    ) {
        switch action {
        case "enqueue":
            guard let item else { return }
            if let index = state.queue.firstIndex(where: { $0.queueID == item.queueID }) {
                state.queue[index] = item
            } else {
                state.queue.append(item)
            }
        case "prefer":
            guard let queueID else { return }
            // Only the selected item keeps the mark ("later run wins");
            // repeated runs of the same item are idempotent.
            state.queue = state.queue.map { item in
                var updated = item
                updated.preferred = item.queueID == queueID
                return updated
            }
        case "dequeue", "withdraw":
            guard let queueID else { return }
            state.queue.removeAll { $0.queueID == queueID }
        default:
            break
        }
    }

    static func loadQueue(_ state: inout TimelineState, _ items: [QueueItem]) {
        state.queue = items
    }
}
