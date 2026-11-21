import Foundation

/// Authentication methods a podium server accepts.
/// Field names follow the design's local field table; the wire behavior is
/// defined in `podium/docs/api.md` §1.1: `none` sends no header, `token`
/// sends `Authorization: Bearer <token>`, `basic` sends
/// `Authorization: Basic base64(username:password)`.
enum AuthKind: String, Codable, CaseIterable, Identifiable, Sendable {
    case none
    case token
    case basic

    var id: String { rawValue }

    /// Human-readable name shown in the connection form and lists.
    var label: String {
        switch self {
        case .none: return "No authentication"
        case .token: return "API token"
        case .basic: return "Basic"
        }
    }

    /// Whether this kind carries a secret (token or password).
    var needsCredential: Bool {
        switch self {
        case .none: return false
        case .token, .basic: return true
        }
    }
}
