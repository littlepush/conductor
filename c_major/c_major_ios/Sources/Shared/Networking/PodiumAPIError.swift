import Foundation

/// The credential-bearing identity of one connection. Both REST and
/// WebSocket requests build the same header from it (design §4.2); the
/// WebSocket never passes credentials in the query string.
struct PodiumCredential: Equatable, Sendable {
    var authKind: AuthKind
    var username: String?
    var credential: String?

    init(authKind: AuthKind, username: String? = nil, credential: String? = nil) {
        self.authKind = authKind
        self.username = username
        self.credential = credential
    }

    /// The `Authorization` header value, or nil when the kind sends none.
    /// `none` → no header; `token` and the reserved `accountToken` →
    /// `Bearer <token>`; `basic` → `Basic base64(UTF-8(username:password))`
    /// (api.md §1.1).
    var authorizationHeader: String? {
        switch authKind {
        case .none:
            return nil
        case .token, .accountToken:
            guard let token = credential, !token.isEmpty else { return nil }
            return "Bearer \(token)"
        case .basic:
            guard let user = username, let secret = credential,
                  !user.isEmpty, !secret.isEmpty else { return nil }
            let raw = Data("\(user):\(secret)".utf8).base64EncodedString()
            return "Basic \(raw)"
        }
    }
}

/// Errors surfaced by the request module. Each case maps to one short
/// user-facing explanation, matching the failure categories the design
/// requires: timeout, unreachable, certificate, unauthorized, protocol and
/// WebSocket failures.
enum PodiumAPIError: Error, LocalizedError, Equatable {
    /// The address itself is not usable.
    case invalidAddress(String)
    /// No answer within the per-step time limit.
    case timeout
    /// Connection refused, host unknown, network down.
    case unreachable
    /// TLS verification failed. Never bypassed; the user is pointed at
    /// a valid certificate or https.
    case certificate
    /// 401 from the server.
    case unauthorized
    /// A documented podium error body with its code and message. `details`
    /// carries the optional structured extra payload (for example
    /// `template_in_use`'s `references`, api.md §11.3).
    case api(code: String, message: String, details: JSONValue?)
    /// 2xx but the body does not match the podium response shape.
    case decoding(String)
    /// Any other transport-level failure.
    case transport(String)
    /// The request was cancelled (for example the user left the screen).
    case cancelled

    var errorDescription: String? {
        switch self {
        case .invalidAddress(let reason):
            return reason
        case .timeout:
            return "The server did not respond in time. Check the address and the network."
        case .unreachable:
            return "The server address could not be reached. Check the address and the network."
        case .certificate:
            return "The server certificate could not be verified. Connect over https:// with a valid certificate; certificate errors are not bypassed."
        case .unauthorized:
            return "The server rejected the credentials (401). Check the token or the username and password."
        case .api(let code, let message, _):
            return "\(message) (\(code))"
        case .decoding:
            return "The server response could not be read. Is this address a podium server?"
        case .transport(let message):
            return "The connection failed: \(message)"
        case .cancelled:
            return "The request was cancelled."
        }
    }

    /// True for the per-request time limit. The timeout path is special for
    /// writes (design §5): the request may still have gone through, so the
    /// caller queries the server whether it was accepted instead of
    /// letting the user blind-retry into a double send.
    var isTimeout: Bool {
        if case .timeout = self { return true }
        return false
    }

    /// Maps a transport error to the closest explained case, following the
    /// design's failure categories.
    static func map(_ error: Error) -> PodiumAPIError {
        if let podiumError = error as? PodiumAPIError { return podiumError }
        guard let urlError = error as? URLError else {
            return .transport(error.localizedDescription)
        }
        switch urlError.code {
        case .timedOut:
            return .timeout
        case .serverCertificateUntrusted, .secureConnectionFailed, .clientCertificateRequired:
            return .certificate
        case .cannotConnectToHost, .cannotFindHost, .dnsLookupFailed,
             .networkConnectionLost, .notConnectedToInternet, .dataNotAllowed,
             .internationalRoamingOff:
            return .unreachable
        case .cancelled:
            return .cancelled
        default:
            return .transport(urlError.localizedDescription)
        }
    }
}

extension Error {
    /// The user-facing explanation for a failed request: the explained
    /// `LocalizedError` text when available, otherwise the default
    /// description. One shared implementation for every screen.
    var requestMessage: String {
        (self as? LocalizedError)?.errorDescription ?? localizedDescription
    }
}
