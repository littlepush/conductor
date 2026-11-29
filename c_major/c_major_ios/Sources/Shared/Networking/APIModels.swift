import Foundation

/// Responses used in Phase 1. Shapes follow `podium/docs/api.md`; that file
/// stays the single authority for fields and error codes.

/// `GET /api/health` (api.md §3). The health endpoint never authenticates,
/// so a successful answer proves reachability only — never credentials.
struct HealthResponse: Codable, Equatable, Sendable {
    let status: String
    let version: String?
    /// JSON key `protocol`; `protocol` is a Swift keyword so the property
    /// is named around it.
    let protocolValue: Int
    let batonVersion: String?

    enum CodingKeys: String, CodingKey {
        case status
        case version
        case protocolValue = "protocol"
        case batonVersion = "baton_version"
    }

    /// The only wire protocol this client speaks (api.md §3/§7).
    static let expectedProtocol = 1
}

/// `GET /api/opened-sessions` (api.md §4.6). Phase 1 only uses it to prove
/// the credentials work; the list contents feed the session home later.
struct OpenedSessionsResponse: Codable, Equatable, Sendable {
    struct Item: Codable, Equatable, Sendable {
        let sessionID: String
        let openedAt: String
        let session: SessionItem?

        enum CodingKeys: String, CodingKey {
            case sessionID = "session_id"
            case openedAt = "opened_at"
            case session
        }
    }

    let items: [Item]
    let total: Int
}

/// Podium's documented error body (api.md §1.2):
/// `{"error": {"code": "…", "message": "…"}}`; some errors add a
/// structured `details` key (e.g. template_in_use references, §11.3).
struct PodiumErrorBody: Decodable, Sendable {
    struct Detail: Decodable, Sendable {
        let code: String
        let message: String
    }

    let error: Detail
    let details: JSONValue?

    enum CodingKeys: String, CodingKey {
        case error, details
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        error = try container.decode(Detail.self, forKey: .error)
        details = try? container.decodeIfPresent(JSONValue.self, forKey: .details)
    }
}
