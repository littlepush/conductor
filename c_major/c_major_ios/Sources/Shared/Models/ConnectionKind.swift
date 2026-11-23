import Foundation

/// The two connection types the design reserves (design §6.1 `kind`).
/// `direct` talks to a podium server the user configured by hand and is the
/// only kind the first version can create. `conductor` is reserved for the
/// relay service (#288): its `baseURL` then carries the relay path prefix
/// (`/p/{service_id}`) and its credential is the account token, but no
/// screen offers it until that service is available.
enum ConnectionKind: String, Codable, CaseIterable, Identifiable, Sendable {
    case direct
    case conductor

    var id: String { rawValue }

    /// The kinds a connection form may create. The relay kind stays out of
    /// every picker until #288 is available (design §6.3).
    static var creatable: [ConnectionKind] { [.direct] }
}
