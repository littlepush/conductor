import Foundation

/// Podium WebSocket frames (api.md §7). Phase 1 only interprets the
/// handshake frames (`hello`, `sub_ack`, `pong`, `error`); data frames such
/// as `turn`, `event`, `message` and `job` belong to later phases and are
/// surfaced as `.other(name)` without failing, so unknown-but-valid frames
/// never break the connection.
enum WSFrame: Equatable, Sendable {
    case hello(version: String, protocolValue: Int?)
    /// Subscription confirmation. `scopeDescription` is "server" for a
    /// server-scope ack, otherwise a readable rendering of the scope object.
    case subAck(subID: String, scopeDescription: String)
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
            return .subAck(subID: subID, scopeDescription: Self.describeScope(object["scope"]))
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

    /// api.md §7: the server-scope ack arrives as `{"server": true}`; the
    /// session and turn scopes arrive as id objects. Rendered readably for
    /// tests and later-phase matching.
    private static func describeScope(_ scope: Any?) -> String {
        guard let scope else { return "" }
        if let flag = scope as? String { return flag }
        if let object = scope as? [String: Any] {
            return object.keys.sorted().joined(separator: ",")
        }
        return ""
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
