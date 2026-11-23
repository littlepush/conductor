import Foundation
@testable import c_major_ios

/// Builds wire models from JSON strings so tests read like protocol
/// samples. The decoder matches the production one (snake_case keys).
/// Optional string fields are rendered through `jsonOptional` to keep the
/// interpolations flat.
enum Fixtures {
    static let decoder: JSONDecoder = JSONDecoder()

    /// JSON literal for an optional string field.
    static func jsonOptional(_ value: String?) -> String {
        guard let value else { return "null" }
        return "\"\(value)\""
    }

    static func turn(_ json: String) -> Turn {
        try! decoder.decode(Turn.self, from: Data(json.utf8))
    }

    static func message(_ json: String) -> MessageItem {
        try! decoder.decode(MessageItem.self, from: Data(json.utf8))
    }

    static func job(_ json: String) -> Job {
        try! decoder.decode(Job.self, from: Data(json.utf8))
    }

    static func queueItem(_ json: String) -> QueueItem {
        try! decoder.decode(QueueItem.self, from: Data(json.utf8))
    }

    static func event(_ json: String) -> StoredEvent {
        try! decoder.decode(StoredEvent.self, from: Data(json.utf8))
    }

    /// A REST `/events` list item (the envelope rides under `payload`).
    static func eventItem(_ json: String) -> StoredEventItem {
        try! decoder.decode(StoredEventItem.self, from: Data(json.utf8))
    }

    static func snapshot(_ json: String) -> TurnSnapshotResponse {
        try! decoder.decode(TurnSnapshotResponse.self, from: Data(json.utf8))
    }

    /// A plain completed turn fixture.
    static func completedTurn(id: String = "tn_1", createdAt: String = "2026-11-01T10:00:00.000Z", response: String? = "done") -> Turn {
        turn("""
        {"turn_id": "\(id)", "session_id": "cs_1", "provider": "opencode", "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "completed",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "\(createdAt)", "started_at": null, "finished_at": null,
         "usage": null, "response": \(jsonOptional(response)),
         "resumed_from": null, "wait_kind": null, "waiting_request": null, "steps_total": 1}
        """)
    }

    /// A running turn fixture with optional wait fields.
    static func runningTurn(id: String = "tn_2", waitKind: String? = nil, waitJSON: String? = nil) -> Turn {
        turn("""
        {"turn_id": "\(id)", "session_id": "cs_1", "provider": "opencode", "agent": null,
         "thought_level": null, "model": null, "workdir": "/tmp", "status": "running",
         "stop_reason": null, "error_code": null, "error_message": null,
         "created_at": "2026-11-01T10:05:00.000Z", "started_at": null, "finished_at": null,
         "usage": null, "response": null, "resumed_from": null,
         "wait_kind": \(jsonOptional(waitKind)),
         "waiting_request": \(waitJSON ?? "null"), "steps_total": 1}
        """)
    }

    /// A message fixture with sensible defaults.
    static func messageItem(
        id: Int,
        text: String,
        subagent: String? = nil,
        role: String = "assistant",
        origin: String = "agent",
        messageID: String = "",
        turnID: String = "tn_1",
        requestID: String? = nil,
        jobID: String? = nil
    ) -> MessageItem {
        let resolvedMessageID = messageID.isEmpty ? "m\(id)" : messageID
        let second = min(max(id, 0), 9)
        return message("""
        {"id": \(id), "turn_id": "\(turnID)", "session_id": "cs_1",
         "message_id": "\(resolvedMessageID)", "role": "\(role)", "subagent": \(jsonOptional(subagent)),
         "origin": "\(origin)", "content": [{"type": "text", "text": "\(text)"}], "text": "\(text)",
         "synthetic_message_id": false, "started_at": "2026-11-01T10:00:0\(second).000Z",
         "ended_at": null, "job_id": \(jsonOptional(jobID)), "request_id": \(jsonOptional(requestID))}
        """)
    }

    static func toolCallEvent(seq: Int, eventID: String, toolCallID: String, status: String, subagent: String? = nil) -> StoredEvent {
        event("""
        {"seq": \(seq), "event_id": "\(eventID)", "turn_id": "tn_2", "session_id": "cs_1",
         "event": "tool_call", "ts": "2026-11-01T10:05:00.000Z", "job_id": "jb_1",
         "step_id": null, "subagent": \(jsonOptional(subagent)),
         "data": {"tool_call_id": "\(toolCallID)", "name": "Read", "status": "\(status)",
                  "action": "read", "title": "Read file"}}
        """)
    }

    static func chunkEvent(seq: Int, eventID: String, messageID: String, text: String, role: String = "assistant", subagent: String? = nil) -> StoredEvent {
        event("""
        {"seq": \(seq), "event_id": "\(eventID)", "turn_id": "tn_2", "session_id": "cs_1",
         "event": "message_chunk", "ts": "2026-11-01T10:05:00.000Z", "job_id": "jb_1",
         "step_id": null, "subagent": \(jsonOptional(subagent)),
         "data": {"message_id": "\(messageID)", "role": "\(role)",
                  "content": {"type": "text", "text": "\(text)"}}}
        """)
    }
}
