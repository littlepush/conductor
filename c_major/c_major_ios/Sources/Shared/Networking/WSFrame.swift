import Foundation

/// The scope a `sub_ack` confirms, decoded exactly as api.md §7 documents
/// them: the server scope is `{"server": true}`; the session and turn
/// scopes carry the respective id. Anything else — including a missing
/// scope or `{"server": false}` — is `.other` and cannot pass as a
/// server-scope confirmation.
enum WSSubscriptionScope: Equatable, Sendable {
    case server
    case session(String)
    case turn(String)
    case other
}

/// Podium WebSocket frames (api.md §7). Phase 1 only interprets the
/// handshake frames (`hello`, `sub_ack`, `pong`, `error`); data frames such
/// as `turn`, `event`, `message` and `job` belong to later phases and are
/// surfaced as `.other(name)` without failing, so unknown-but-valid frames
/// never break the connection.
enum WSFrame: Equatable, Sendable {
    case hello(version: String, protocolValue: Int?)
    /// Subscription confirmation. `scope` is nil when the frame carries no
    /// scope field at all.
    case subAck(subID: String, scope: WSSubscriptionScope?)
    case pong
    case error(code: String, message: String)
    /// Any other frame name; payload decoding comes with later phases.
    case other(name: String)

    /// Decodes one text message. Returns nil for garbage that carries no
    /// `frame` field at all.
    static func decode(_ text: String) -> WSFrame? {
        guard let data = text.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let name = object["frame"] as? String else {
            return nil
        }
        switch name {
        case "hello":
            let version = object["version"] as? String
            let protocolValue = object["protocol"] as? Int
            return .hello(version: version ?? "", protocolValue: protocolValue)
        case "sub_ack":
            let subID = object["sub_id"] as? String ?? ""
            return .subAck(subID: subID, scope: decodeScope(object["scope"]))
        case "pong":
            return .pong
        case "error":
            let code = object["code"] as? String ?? ""
            let message = object["message"] as? String ?? ""
            return .error(code: code, message: message)
        default:
            return .other(name: name)
        }
    }

    /// Decodes the scope object. Only exactly `{"server": true}` counts as
    /// the server scope — the value is checked, not just the key, so
    /// `{"server": false}` decodes as `.other`.
    private static func decodeScope(_ scope: Any?) -> WSSubscriptionScope? {
        guard let scope else { return nil }
        guard let object = scope as? [String: Any] else { return .other }
        if object.count == 1, let flag = object["server"] as? Bool {
            return flag ? .server : .other
        }
        if let sessionID = object["session_id"] as? String {
            return .session(sessionID)
        }
        if let turnID = object["turn_id"] as? String {
            return .turn(turnID)
        }
        return .other
    }

    /// Encodes `C→S {"frame":"subscribe","scope":"server"}`.
    static func encodeSubscribeServerScope() -> String {
        encode(["frame": "subscribe", "scope": "server"])
    }

    /// Encodes the application-level keep-alive ping (`C→S {"frame":"ping"}`,
    /// answered by `pong`).
    static func encodePing() -> String {
        encode(["frame": "ping"])
    }

    private static func encode(_ object: [String: Any]) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]) else {
            return ""
        }
        return String(decoding: data, as: UTF8.self)
    }
}
