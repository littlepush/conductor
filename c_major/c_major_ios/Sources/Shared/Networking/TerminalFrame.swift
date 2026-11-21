import Foundation

/// The `/ws/terminal` frame protocol (api.md §16.1). Pure encode/decode so
/// the rules are directly testable; the session model owns ordering.
enum TerminalFrame {
    /// Decodes one text message. `hello` → the PTY process id; `output` →
    /// the raw chunk; `exit` → the shell's exit code (a signal death is
    /// 128 + signal number, the shell convention); `pong` and `error` as
    /// in the client channel; unknown-but-valid frames return nil without
    /// failing the connection.
    static func decode(_ text: String) -> TerminalFrameIn? {
        guard let data = text.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let name = object["frame"] as? String else {
            return nil
        }
        switch name {
        case "hello":
            let pid = object["pid"] as? Int
            return .hello(pid: pid)
        case "output":
            guard let chunk = object["data"] as? String else { return nil }
            return .output(chunk)
        case "exit":
            guard let code = object["code"] as? Int else { return nil }
            return .exit(code: code)
        case "pong":
            return .pong
        case "error":
            let code = object["code"] as? String ?? ""
            let message = object["message"] as? String ?? ""
            return .error(code: code, message: message)
        default:
            return nil
        }
    }

    /// Encodes `C→S {"frame":"input","data":…}`; an empty string stays a
    /// no-op and is not sent.
    static func encodeInput(_ data: String) -> String? {
        guard !data.isEmpty else { return nil }
        return encode(["frame": "input", "data": data])
    }

    /// Encodes `C→S {"frame":"resize","cols":…,"rows":…}`; values outside
    /// 1–999 would draw a protocol error, so they are clamped here.
    static func encodeResize(cols: Int, rows: Int) -> String {
        encode([
            "frame": "resize",
            "cols": max(1, min(cols, 999)),
            "rows": max(1, min(rows, 999)),
        ])
    }

    /// Encodes the keep-alive ping (answered by `pong`).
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

/// Server → client frames.
enum TerminalFrameIn: Equatable {
    case hello(pid: Int?)
    case output(String)
    case exit(code: Int)
    case pong
    case error(code: String, message: String)
}
