import Foundation

/// Raw user input from the connection form. This is pre-validation input,
/// not a saved record; the field checks live here and the address rules live
/// in `BaseURLNormalizer` (single implementation). `ConnectionStore.save`
/// applies the record rules again as the authoritative write entry.
struct ConnectionFormFields: Equatable, Sendable {
    var name: String = ""
    var address: String = ""
    var authKind: AuthKind = .none
    var token: String = ""
    var username: String = ""
    var password: String = ""

    /// The secret the form would store, or nil when the chosen kind carries
    /// no secret.
    var secret: String? {
        switch authKind {
        case .none: return nil
        case .token, .accountToken: return token
        case .basic: return password
        }
    }

    /// Checks the credential fields for the chosen authentication kind.
    /// Returns nil when the input is complete, otherwise a short message
    /// for the form.
    func credentialProblem() -> String? {
        switch authKind {
        case .none:
            return nil
        case .token:
            return token.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                ? "Enter the API token." : nil
        case .accountToken:
            return token.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                ? "Enter the account token." : nil
        case .basic:
            if username.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return "Enter the username."
            }
            return password.isEmpty ? "Enter the password." : nil
        }
    }

    /// The base URL string after paste cleanup and rule checks. Throws the
    /// same errors the form displays.
    func normalizedBaseURL() throws -> String {
        try BaseURLNormalizer.normalize(address)
    }
}

/// Which connection the form is working on. `.edit` carries the record being
/// edited so the form can prefill it and keep its identity on save.
enum ConnectionFormMode: Equatable {
    /// First launch: no connection records exist on this device yet.
    case firstLaunch
    /// Adding a server from the connection list.
    case create
    /// Editing an existing record; the credential field starts blank and
    /// means "keep the stored credential" when left untouched.
    case edit(ServerConnection)
}
