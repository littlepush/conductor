import Foundation

/// Wire shapes of the conductor account APIs the app uses (design §6):
/// the token exchange, the account's service list. Error bodies share the
/// podium `{"error":{"code","message"}}` shape and are decoded by the
/// shared request module (`PodiumClient`).
struct ConductorTokenResponse: Decodable, Equatable, Sendable {
    let token: String
    let expiresAt: String
    let user: ConductorUser

    enum CodingKeys: String, CodingKey {
        case token
        case expiresAt = "expires_at"
        case user
    }
}

struct ConductorUser: Decodable, Equatable, Sendable {
    let id: String
    let email: String
}

struct ConductorServicesResponse: Decodable, Equatable, Sendable {
    let items: [ConductorService]
}

/// One service row of `GET /api/conductor/services`. `id` is the conductor
/// service id the `/p/{service_id}` prefix is built from; `appBaseURL` is
/// the base address a saved connection uses. Times arrive in the
/// conductor's fixed UTC text format and stay strings on the wire.
struct ConductorService: Decodable, Equatable, Identifiable, Sendable {
    let id: String
    let deviceID: String
    let name: String
    let online: Bool
    let lastSeenAt: String?
    let webURL: String
    let appBaseURL: String

    enum CodingKeys: String, CodingKey {
        case id
        case deviceID = "device_id"
        case name
        case online
        case lastSeenAt = "last_seen_at"
        case webURL = "web_url"
        case appBaseURL = "app_base_url"
    }

    /// The last-seen time as a date, or nil when the service never
    /// connected or the text cannot be read (display falls back then).
    var lastSeenDate: Date? {
        guard let lastSeenAt else { return nil }
        return ConductorDate.parse(lastSeenAt)
    }
}

/// Parsing for conductor's fixed UTC text format
/// `YYYY-MM-DDTHH:MM:SS.sssZ` (three fractional digits, `Z` suffix).
enum ConductorDate {
    /// One formatter per shape; `ISO8601DateFormatter` refuses fractional
    /// seconds unless the option is set, so the plain shape needs its own.
    private static let withFractionalSeconds: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    private static let withoutFractionalSeconds = ISO8601DateFormatter()

    /// Parses a conductor timestamp, tolerating the documented shape and
    /// the same shape without fractional digits. Returns nil when neither
    /// matches — callers keep their fallback display.
    static func parse(_ value: String) -> Date? {
        if let date = withFractionalSeconds.date(from: value) { return date }
        return withoutFractionalSeconds.date(from: value)
    }
}
