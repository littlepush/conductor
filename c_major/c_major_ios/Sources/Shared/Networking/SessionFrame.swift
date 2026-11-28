import Foundation

/// Wrapper for decoding a nested JSON part through the typed decoder.
private struct DecodedPart<T: Decodable>: Decodable {
    let v: T
}

/// The `/ws/client` data frames the session console consumes (api.md §7):
/// turn / event / message / job snapshots, queue changes, plus the
/// session-title and server-scope list notifications. Handshake frames
/// (hello, sub_ack, pong, error) stay in `WSFrame`; unknown frame names
/// decode as `.unrecognized` without failing the connection.
enum SessionFrame: Equatable, Sendable {
    case turn(Turn)
    case event(event: StoredEvent, frameTurnID: String, frameJobID: String?)
    case message(MessageItem)
    case job(Job)
    /// Queue change in session scope. `enqueue` carries the item;
    /// `prefer` / `dequeue` / `withdraw` carry the queue id; `dequeue` also
    /// carries the turn id of the turn the item produced.
    case queue(action: String, queueID: String?, item: QueueItem?, turnID: String?)
    case sessionTitle(sessionID: String, title: String, source: String?)
    case sessionsChanged(action: String, sessionID: String)
    case openedSessionsChanged(action: String, sessionID: String, openedAt: String?)
    /// Server-scope notification (api.md §4.8): a custom skin was created,
    /// updated or deleted. The frame carries no snapshot — the Appearance
    /// page refetches the list.
    case customSkinsChanged(action: String, skinID: String)
    /// Server-scope notification (api.md §7): one provider metadata
    /// collection finished. The frame carries status only, so consumers
    /// refetch the metadata envelope and provider list.
    case metadataUpdated(provider: String, ok: Bool, collectedAt: String)
    case unrecognized

    /// Decodes one text message. Nil means the text carried no `frame`
    /// field at all (handshake handling treats that as garbage, same rule
    /// as `WSFrame.decode`).
    static func decode(_ text: String) -> SessionFrame? {
        guard let data = text.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let name = object["frame"] as? String else {
            return nil
        }
        let decoder = JSONDecoder()
        // JSONSerialization only serializes arrays and dictionaries at the
        // top level, so the part is nested under a wrapper key before the
        // typed decoder reads it.
        func decodePart<T: Decodable>(_ key: String) -> T? {
            guard let any = object[key],
                  JSONSerialization.isValidJSONObject(["v": any]) else {
                return nil
            }
            guard let partData = try? JSONSerialization.data(withJSONObject: ["v": any]) else {
                return nil
            }
            return try? decoder.decode(DecodedPart<T>.self, from: partData).v
        }
        switch name {
        case "turn":
            guard let turn: Turn = decodePart("turn") else { return .unrecognized }
            return .turn(turn)
        case "event":
            // The baton envelope sits under the `event` key, forwarded
            // verbatim (it carries its own `frame` field, which the typed
            // decode drops); podium adds the owning turn and frame-level
            // job around it.
            guard var envelope = object["event"] as? [String: Any] else {
                return .unrecognized
            }
            envelope.removeValue(forKey: "frame")
            guard let envelopeData = try? JSONSerialization.data(withJSONObject: envelope),
                  let event = try? decoder.decode(StoredEvent.self, from: envelopeData) else {
                return .unrecognized
            }
            return .event(
                event: event,
                frameTurnID: object["turn_id"] as? String ?? "",
                frameJobID: object["job_id"] as? String
            )
        case "message":
            guard let message: MessageItem = decodePart("message") else { return .unrecognized }
            return .message(message)
        case "job":
            guard let job: Job = decodePart("job") else { return .unrecognized }
            return .job(job)
        case "queue":
            let action = object["action"] as? String ?? ""
            return .queue(
                action: action,
                queueID: object["queue_id"] as? String,
                item: decodePart("item"),
                turnID: object["turn_id"] as? String
            )
        case "session_title":
            return .sessionTitle(
                sessionID: object["session_id"] as? String ?? "",
                title: object["title"] as? String ?? "",
                source: object["source"] as? String
            )
        case "sessions_changed":
            return .sessionsChanged(
                action: object["action"] as? String ?? "",
                sessionID: object["session_id"] as? String ?? ""
            )
        case "opened_sessions_changed":
            return .openedSessionsChanged(
                action: object["action"] as? String ?? "",
                sessionID: object["session_id"] as? String ?? "",
                openedAt: object["opened_at"] as? String
            )
        case "custom_skins_changed":
            return .customSkinsChanged(
                action: object["action"] as? String ?? "",
                skinID: object["id"] as? String ?? ""
            )
        case "metadata_updated":
            return .metadataUpdated(
                provider: object["provider"] as? String ?? "",
                ok: object["ok"] as? Bool ?? false,
                collectedAt: object["collected_at"] as? String ?? ""
            )
        default:
            return .unrecognized
        }
    }
}
