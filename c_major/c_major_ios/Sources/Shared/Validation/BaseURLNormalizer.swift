import Foundation

/// The single implementation of the server-address rules (design §3.1):
///
/// - Accepts a full `https://host[:port]` or `http://host[:port]` address.
///   The scheme must be included; the client never guesses it.
/// - IPv6 hosts must be written in square brackets.
/// - Query strings, fragments and user information embedded in the URL are
///   rejected, not silently stripped.
/// - Leading/trailing whitespace and trailing slashes are trimmed.
///
/// Two entry points share the origin rules: `normalize` for a plain
/// origin-only base (the manual connection form), and
/// `normalizeServiceBase` for a conductor service base that points at the
/// `/p/{service_id}` prefix (design §8).
enum BaseURLNormalizer {
    /// Why an address was rejected; the message goes straight to the form.
    struct InvalidAddressError: LocalizedError, Equatable {
        let reason: String
        var errorDescription: String? { reason }
    }

    static func normalize(_ raw: String) throws -> String {
        let parsed = try Self.parse(raw)
        if parsed.components.path.nilIfEmptyOrRoot != nil {
            throw InvalidAddressError(reason: "The address must not contain a path. Use the server base address only.")
        }
        return parsed.origin
    }

    /// Normalizes a conductor server origin with the transport rule from
    /// the design (§3: every remote entry uses HTTPS/WSS): the origin rules
    /// of `normalize` apply, and plain `http://` is accepted only for
    /// loopback hosts — the sign-in posts the account password, which must
    /// never travel unencrypted beyond the local machine.
    static func normalizeRemoteOrigin(_ raw: String) throws -> String {
        let origin = try normalize(raw)
        guard
            let components = URLComponents(string: origin),
            let scheme = components.scheme,
            let host = components.percentEncodedHost, !host.isEmpty
        else {
            throw InvalidAddressError(reason: "This is not a usable address. Enter it as https://host.")
        }
        if scheme == "https" {
            return origin
        }
        let loopback = ["localhost", "127.0.0.1", "::1"]
        if loopback.contains(host) || loopback.contains(host.trimmingCharacters(in: CharacterSet(charactersIn: "[]"))) {
            return origin
        }
        throw InvalidAddressError(
            reason: "The conductor address must use https:// — signing in sends the account password. Only loopback addresses may use http://."
        )
    }

    /// Normalizes a conductor service base address (design §4, §8): the
    /// origin rules of `normalize` apply, and the path must be exactly
    /// `/p/{serviceID}` — the shape of conductor's `app_base_url`. Returns
    /// the canonical base string, so a record saved through this entry
    /// always carries the lowercased `/p/{serviceID}` prefix.
    static func normalizeServiceBase(_ raw: String, serviceID: String) throws -> String {
        guard UUID(uuidString: serviceID) != nil else {
            throw InvalidAddressError(
                reason: "This conductor service has no usable service id, so its address cannot be saved."
            )
        }
        let parsed = try Self.parse(raw)
        guard parsed.components.path.lowercased() == "/p/\(serviceID.lowercased())" else {
            throw InvalidAddressError(
                reason: "The service address must point at the /p/\(serviceID) path of the conductor server."
            )
        }
        return parsed.origin + "/p/\(serviceID.lowercased())"
    }

    /// One parsed address: the URLComponents of the trimmed candidate and
    /// the canonical `scheme://host[:port]` origin rebuilt from them.
    private struct ParsedAddress {
        let components: URLComponents
        let origin: String
    }

    /// The checks every address entry shares: trim, trailing-slash cleanup,
    /// scheme, no user information, no query, no fragment, host present and
    /// a valid port. The path shape is decided by the entry points.
    private static func parse(_ raw: String) throws -> ParsedAddress {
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

        guard let host = components.percentEncodedHost, !host.isEmpty else {
            throw InvalidAddressError(
                reason: "The address is missing a host. Enter it as http://host[:port] or https://host[:port]."
            )
        }

        // Port rules, checked explicitly: URLComponents quietly reports an
        // out-of-range port as nil instead of failing, so the port part of
        // the typed address is scanned by hand. Only the authority is
        // scanned — a service base carries a path after the host, and
        // those characters are not port digits. The only colon allowed
        // outside square brackets separates the port, which must be a
        // number between 1 and 65535.
        let authority = candidate
            .droppingSchemePrefix(scheme + "://")
            .prefix(while: { $0 != "/" })
        let port = try Self.scanPort(remainder: authority)

        if let port {
            return ParsedAddress(components: components, origin: "\(scheme)://\(host):\(port)")
        }
        return ParsedAddress(components: components, origin: "\(scheme)://\(host)")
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
