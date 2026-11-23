import Foundation

/// Authentication methods a podium server accepts.
/// Field names follow the design's local field table; the wire behavior is
/// defined in `podium/docs/api.md` §1.1: `none` sends no header, `token`
/// sends `Authorization: Bearer <token>`, `basic` sends
/// `Authorization: Basic base64(username:password)`. `accountToken` sends
/// the same Bearer header shape but is reserved for the relay connection
/// kind (`kind=conductor`): the first version never creates a record that
/// uses it (design §6.1, §6.3).
enum AuthKind: String, Codable, CaseIterable, Identifiable, Sendable {
    case none
    case token
    case basic
    case accountToken = "account_token"

    var id: String { rawValue }

    /// Human-readable name shown in the connection form and lists.
    var label: String {
        switch self {
        case .none: return "No authentication"
        case .token: return "API token"
        case .basic: return "Basic"
        case .accountToken: return "Account token"
        }
    }

    /// Whether this kind carries a secret (token or password).
    var needsCredential: Bool {
        switch self {
        case .none: return false
        case .token, .basic, .accountToken: return true
        }
    }

    /// The kinds the direct-connection form offers. The relay-only
    /// `accountToken` stays out of the picker until #288 is available.
    static var directChoices: [AuthKind] { [.none, .token, .basic] }
}
