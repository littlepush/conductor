import Foundation

/// The single implementation of the server-address rules (design §3.1):
///
/// - Accepts a full `https://host[:port]` or `http://host[:port]` address.
///   The scheme must be included; the client never guesses it.
/// - IPv6 hosts must be written in square brackets.
/// - Paths, query strings, fragments and user information embedded in the
///   URL are rejected, not silently stripped.
/// - Leading/trailing whitespace and trailing slashes are trimmed.
///
/// Returns the normalized base URL string without a trailing slash.
enum BaseURLNormalizer {
    /// Why an address was rejected; the message goes straight to the form.
    struct InvalidAddressError: LocalizedError, Equatable {
        let reason: String
        var errorDescription: String? { reason }
    }

    static func normalize(_ raw: String) throws -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            throw InvalidAddressError(reason: "The server address is required.")
        }

        // Paste cleanup: only trailing slashes are removed, matching the
        // design rule "strip surrounding whitespace and the trailing /".
        var candidate = trimmed
        while candidate.hasSuffix("/") { candidate.removeLast() }

        guard let components = URLComponents(string: candidate) else {
            throw InvalidAddressError(
                reason: "This is not a usable address. Enter it as http://host[:port] or https://host[:port]."
            )
        }

        guard let scheme = components.scheme?.lowercased(), scheme == "http" || scheme == "https" else {
            throw InvalidAddressError(
                reason: "The address must include the scheme. Enter it as http://host[:port] or https://host[:port]."
            )
        }

        if components.user != nil || components.password != nil {
            throw InvalidAddressError(
                reason: "The address must not contain a username or password. Enter credentials in the authentication section below."
            )
        }

        // A bare "?" or "#" still marks a query string or fragment, so any
        // presence — with or without content — breaks the base-address rule.
        // For "http://host?" URLComponents reports the empty query as nil on
        // some OS versions, so the marker characters are checked in the raw
        // text as well.
        if components.query != nil {
            throw InvalidAddressError(reason: "The address must not contain a query string.")
        }
        if components.fragment != nil {
            throw InvalidAddressError(reason: "The address must not contain a fragment.")
        }
        if candidate.contains("?") {
            throw InvalidAddressError(reason: "The address must not contain a query string.")
        }
        if candidate.contains("#") {
            throw InvalidAddressError(reason: "The address must not contain a fragment.")
        }
        if components.path.nilIfEmptyOrRoot != nil {
            throw InvalidAddressError(reason: "The address must not contain a path. Use the server base address only.")
        }

        guard let host = components.percentEncodedHost, !host.isEmpty else {
            throw InvalidAddressError(
                reason: "The address is missing a host. Enter it as http://host[:port] or https://host[:port]."
            )
        }

        // Port rules, checked explicitly: URLComponents quietly reports an
        // out-of-range port as nil instead of failing, so the port part of
        // the typed address is scanned by hand. The only colon allowed
        // outside square brackets separates the port, which must be a
        // number between 1 and 65535.
        let port = try Self.scanPort(remainder: candidate.droppingSchemePrefix(scheme + "://"))

        if let port {
            return "\(scheme)://\(host):\(port)"
        }
        return "\(scheme)://\(host)"
    }

    /// Reads the port off the `host[:port]` remainder. Returns nil when no
    /// port colon is present.
    private static func scanPort(remainder: Substring) throws -> Int? {
        var inBrackets = false
        var portColonIndex: String.Index?
        for index in remainder.indices {
            switch remainder[index] {
            case "[": inBrackets = true
            case "]": inBrackets = false
            case ":" where !inBrackets: portColonIndex = index
            default: break
            }
        }
        guard let colon = portColonIndex else { return nil }
        let digits = remainder[remainder.index(after: colon)...]
        guard let port = Int(digits), (1...65535).contains(port) else {
            throw InvalidAddressError(reason: "The port must be a number between 1 and 65535.")
        }
        return port
    }
}

private extension String {
    /// The path check above only needs to know whether a non-root path is
    /// present; this keeps that intent readable at the call site.
    var nilIfEmptyOrRoot: String? {
        switch self {
        case "", "/": return nil
        default: return self
        }
    }
}

private extension String {
    /// Drops a lowercase-scheme prefix; the scheme was already validated to
    /// be http or https, possibly typed in a different letter case. The
    /// scheme part is ASCII, so lowercasing it never changes the length and
    /// the substring indices stay aligned.
    func droppingSchemePrefix(_ prefix: String) -> Substring {
        guard lowercased().hasPrefix(prefix) else { return self[...] }
        return dropFirst(prefix.count)
    }
}
