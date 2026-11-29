import Foundation

/// A baton event envelope as stored by podium (api.md §5 events endpoint and
/// §7 event frames). `event_id` is the dedup key everywhere; only events
/// read back from the events endpoint carry `seq` — live WebSocket frames do
/// not, so they register dedup but never advance the gap-refill cursor.
struct StoredEvent: Codable, Equatable, Sendable {
    let seq: Int?
    let eventID: String
    let turnID: String?
    let sessionID: String?
    let event: String
    let ts: String
    let jobID: String?
    let stepID: String?
    let subagent: String?
    let data: JSONValue?

    enum CodingKeys: String, CodingKey {
        case seq
        case eventID = "event_id"
        case turnID = "turn_id"
        case sessionID = "session_id"
        case event, ts
        case jobID = "job_id"
        case stepID = "step_id"
        case subagent, data
    }

    /// The `data` object, or an empty object when the event carries none.
    var dataObject: [String: JSONValue] {
        data?.objectValue ?? [:]
    }
}

/// One `/events` list item as the REST endpoint returns it (api.md §5): the
/// baton envelope travels under `payload` (`{data, subagent, …}`), unlike
/// WebSocket event frames whose envelope sits at the top level. The client
/// reads the body from `payload`, not from a top-level `data` key.
struct StoredEventItem: Codable, Equatable, Sendable {
    let seq: Int?
    let eventID: String
    let turnID: String?
    let sessionID: String?
    let event: String
    let ts: String
    let jobID: String?
    let stepID: String?
    /// The stored baton envelope; its `data` is the event body.
    let payload: StoredEvent?

    enum CodingKeys: String, CodingKey {
        case seq
        case eventID = "event_id"
        case turnID = "turn_id"
        case sessionID = "session_id"
        case event, ts
        case jobID = "job_id"
        case stepID = "step_id"
        case payload
    }

    /// Flattens the REST item into the shared `StoredEvent` shape the
    /// reducer consumes, lifting `data` and `subagent` out of the payload.
    var storedEvent: StoredEvent {
        StoredEvent(
            seq: seq,
            eventID: eventID,
            turnID: turnID,
            sessionID: sessionID,
            event: event,
            ts: ts,
            jobID: jobID,
            stepID: stepID,
            subagent: payload?.subagent,
            data: payload?.data
        )
    }
}

/// A tool call record. Live updates arrive as `tool_call` events whose
/// `data` holds a full snapshot (api.md §5: events are atomic records —
/// replaying replaces the record for the same `tool_call_id`); terminal
/// turns read the same shape from the snapshot endpoint.
struct ToolCallRecord: Codable, Equatable, Identifiable, Sendable {
    let toolCallID: String
    /// Envelope turn id when known (authoritative ownership). The snapshot
    /// endpoint's items carry no `turn_id` — the owning turn is already in
    /// the request path — so loaders fill it from that context; event
    /// records always carry it.
    let turnID: String?
    let jobID: String?
    let subagent: String?
    let title: String?
    let name: String?
    let kind: String?
    let action: String
    let status: String
    let targets: JSONValue?
    let content: JSONValue?
    let startedAt: String?
    let endedAt: String?
    let raw: JSONValue?

    enum CodingKeys: String, CodingKey {
        case toolCallID = "tool_call_id"
        case turnID = "turn_id"
        case jobID = "job_id"
        case subagent
        case title, name, kind, action, status, targets, content
        case startedAt = "started_at"
        case endedAt = "ended_at"
        case raw
    }

    var id: String { toolCallID }

    /// Copy with the owning turn id filled in (the snapshot's items omit
    /// it; the request path knows the turn). An id already present wins.
    func assigningTurnID(_ ownerID: String) -> ToolCallRecord {
        ToolCallRecord(
            toolCallID: toolCallID, turnID: turnID ?? ownerID, jobID: jobID,
            subagent: subagent, title: title, name: name, kind: kind,
            action: action, status: status, targets: targets,
            content: content, startedAt: startedAt, endedAt: endedAt, raw: raw
        )
    }

    func replacingTiming(startedAt: String?, endedAt: String?) -> ToolCallRecord {
        ToolCallRecord(
            toolCallID: toolCallID, turnID: turnID, jobID: jobID,
            subagent: subagent, title: title, name: name, kind: kind,
            action: action, status: status, targets: targets,
            content: content, startedAt: startedAt, endedAt: endedAt, raw: raw
        )
    }

    /// Terminal tool statuses (same set the web client treats as closed).
    var isTerminal: Bool {
        // The baton protocol's five tool states are pending / in_progress /
        // completed / failed / cancelled (baton events.py TOOL_STATUS_*);
        // nothing else is ever sent, so closed = the last three.
        ["completed", "failed", "cancelled"].contains(status)
    }

    /// Builds a record from a `tool_call` event's payload data. Returns nil
    /// when the snapshot carries no usable `tool_call_id`.
    static func fromEventData(
        _ data: [String: JSONValue],
        event: StoredEvent,
        frameTurnID: String?,
        frameJobID: String?
    ) -> ToolCallRecord? {
        guard let toolCallID = data["tool_call_id"]?.stringValue, !toolCallID.isEmpty else {
            return nil
        }
        let status = data["status"]?.stringValue ?? "pending"
        return ToolCallRecord(
            toolCallID: toolCallID,
            // The event envelope's turn id is authoritative when podium
            // stored it; the frame wrapper is the fallback.
            turnID: event.turnID ?? frameTurnID,
            jobID: frameJobID ?? data["job_id"]?.stringValue,
            subagent: event.subagent,
            title: data["title"]?.stringValue,
            name: data["name"]?.stringValue,
            kind: data["kind"]?.stringValue,
            action: data["action"]?.stringValue ?? "other",
            status: status,
            targets: data["targets"],
            content: data["content"],
            // Baton tool events do not normally carry these fields. Their
            // envelope timestamp is the only ordering information until the
            // terminal snapshot synthesizes the first and last timestamps.
            startedAt: data["started_at"]?.stringValue ?? event.ts,
            endedAt: data["ended_at"]?.stringValue
                ?? (["completed", "failed", "cancelled"].contains(status) ? event.ts : nil),
            raw: data["raw"]
        )
    }
}

/// A human request record extracted from a `human_request` event (api.md
/// §4.2e/§4.2f) or read from the terminal snapshot. Keyed by `request_id`.
struct HumanRequestRecord: Codable, Equatable, Identifiable, Sendable {
    let requestID: String
    let kind: String
    let title: String
    let description: String
    let options: [String]
    let ts: String
    let subagent: String?
    let jobID: String?
    /// When the agent ended its own question (e.g. an internal timer), the
    /// closing event's timestamp; nil while the question still waits.
    let closedAt: String?

    var id: String { requestID }
}

/// One context-usage sample from a `usage` event (api.md §4.2b: the console
/// surface only; the statistics page aggregates server-side later).
struct UsageSample: Codable, Equatable, Identifiable, Sendable {
    let eventID: String
    let ts: String
    let used: Double
    let size: Double?

    var id: String { eventID }
}

/// `GET …/snapshot` (api.md §5): structured final state for a turn in one
/// response. The client uses it for terminal turns; it also answers for
/// running turns, but the live path stays on events.
struct TurnSnapshotResponse: Codable, Equatable, Sendable {
    let toolCalls: [ToolCallRecord]
    let usage: [UsageEntry]?
    let humanRequests: [SnapshotHumanRequest]

    struct UsageEntry: Codable, Equatable, Sendable {
        let ts: String
        let used: Double
        let size: Double?
    }

    struct SnapshotHumanRequest: Codable, Equatable, Sendable {
        let requestID: String
        let kind: String
        let title: String
        let description: String
        let options: [String]
        let ts: String
        let subagent: String?
        let jobID: String?

        enum CodingKeys: String, CodingKey {
            case requestID = "request_id"
            case kind, title, description, options, ts, subagent
            case jobID = "job_id"
        }

        /// Converts to the same record shape the live path produces, so the
        /// reducer merges both sources through one code path.
        var record: HumanRequestRecord {
            HumanRequestRecord(
                requestID: requestID,
                kind: kind,
                title: title,
                description: description,
                options: options,
                ts: ts,
                subagent: subagent,
                jobID: jobID,
                closedAt: nil
            )
        }
    }

    enum CodingKeys: String, CodingKey {
        case toolCalls = "tool_calls"
        case usage
        case humanRequests = "human_requests"
    }
}
