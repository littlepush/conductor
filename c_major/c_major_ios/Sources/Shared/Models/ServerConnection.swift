import Foundation

/// One saved server connection: local metadata only. The secret itself is
/// never stored here — it lives in the iOS Keychain, indexed by `id`
/// (see `CredentialStore`). Fields follow the design's local field table
/// (§4.1 of the design document).
struct ServerConnection: Codable, Equatable, Identifiable, Hashable, Sendable {
    /// Client-generated UUID; one value per connection, unchanged by renames.
    let id: UUID
    /// Which service type this record points at. `direct` is the only kind
    /// the first version creates; `conductor` is reserved (design §6.1).
    /// The default keeps hand-built records (tests) on the direct kind.
    var kind: ConnectionKind = .direct
    /// Non-empty display name; falls back to the address host name.
    var name: String
    /// Normalized `http`/`https` base URL: no trailing slash and no query,
    /// fragment or embedded user information. A direct connection carries
    /// no path; a reserved `conductor` record keeps the relay path prefix
    /// (`/p/{service_id}`) so every request URL is built after it.
    var baseURL: String
    /// Which authentication header this connection sends.
    var authKind: AuthKind
    /// Only kept when `authKind == .basic`; cleared on save otherwise.
    var username: String
    /// UTC timestamp written once when the connection is created and
    /// preserved across edits.
    var createdAt: Date
    /// The conductor service this record was added from (`GET
    /// /api/conductor/services` item id), or nil for a manually added
    /// local server. Remote records keep their conductor base address
    /// (`…/p/{service_id}`) and send the conductor account token, which
    /// `ConnectionManager` resolves from the account store — the record
    /// itself stores no secret.
    var remoteServiceID: String? = nil

    /// Host portion of the base URL, used for display and name fallbacks.
    var host: String {
        URL(string: baseURL)?.host ?? baseURL
    }

    /// The `scheme://host[:port]` origin of the base address, or nil when
    /// the address cannot be read. Remote records compare this against the
    /// signed-in account's server origin: a record saved under a previous
    /// account points at a different conductor and must not receive the
    /// current account's token.
    var origin: String? {
        guard
            let components = URLComponents(string: baseURL),
            let scheme = components.scheme?.lowercased(),
            let encodedHost = components.percentEncodedHost, !encodedHost.isEmpty
        else {
            return nil
        }
        if let port = components.port {
            return "\(scheme)://\(encodedHost):\(port)"
        }
        return "\(scheme)://\(encodedHost)"
    }

    /// The display name with the host fallback applied.
    var displayName: String {
        Self.resolvedName(name, host: host)
    }

    /// Single implementation of the display-name rule: a blank or
    /// whitespace-only name falls back to the address host name.
    static func resolvedName(_ name: String, host: String) -> String {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? host : trimmed
    }
}
