import Foundation

/// The single implementation of the server-address rules (design §3.1, §6.1):
///
/// - Accepts a full `http` or `https` address. The scheme must be included;
///   the client never guesses it.
/// - IPv6 hosts must be written in square brackets.
/// - Query strings, fragments and user information embedded in the URL are
///   rejected, not silently stripped.
/// - Leading/trailing whitespace and trailing slashes are trimmed.
/// - The path rule follows the connection kind: a direct base is the server
///   address alone (`http(s)://host[:port]`); a reserved `conductor` base
///   keeps a path prefix such as the #288 `/p/{service_id}` form, and every
///   request URL is then built after that prefix.
///
/// Returns the normalized base URL string without a trailing slash.
enum BaseURLNormalizer {
    /// Why an address was rejected; the message goes straight to the form.
    struct InvalidAddressError: LocalizedError, Equatable {
        let reason: String
        var errorDescription: String? { reason }
    }

    static func normalize(_ raw: String, kind: ConnectionKind = .direct) throws -> String {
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

        // Split the authority (host and port) from any path that follows,
        // so the port scan below never reads a colon inside the path.
        let remainder = candidate.droppingSchemePrefix(scheme + "://")
        let authority: Substring
        let pathPart: Substring
        if let slash = remainder.firstIndex(of: "/") {
            authority = remainder[..<slash]
            pathPart = remainder[slash...]
        } else {
            authority = remainder[...]
            pathPart = ""
        }

        // Host rules first, then the kind-specific path rule, then the port
        // scan — the same order the messages present to the user.
        guard let host = components.percentEncodedHost, !host.isEmpty else {
            throw InvalidAddressError(
                reason: "The address is missing a host. Enter it as http://host[:port] or https://host[:port]."
            )
        }

        switch kind {
        case .direct:
            // A direct base is the server address alone; API paths are
            // appended by the request layer.
            if !pathPart.isEmpty {
                throw InvalidAddressError(reason: "The address must not contain a path. Use the server base address only.")
            }
        case .conductor:
            // The relay base keeps its path prefix; validate its shape but
            // keep it exactly as typed.
            try Self.validatePrefixPath(pathPart)
        }

        // Port rules, checked explicitly: URLComponents quietly reports an
        // out-of-range port as nil instead of failing, so the authority part
        // of the typed address is scanned by hand. The only colon allowed
        // outside square brackets separates the port, which must be a
        // number between 1 and 65535.
        let port = try Self.scanPort(remainder: authority)

        let base = port.map { "\(scheme)://\(host):\($0)" } ?? "\(scheme)://\(host)"
        return base + pathPart
    }

    /// Normalizes a conductor server origin (the #288 sign-in address):
    /// the origin rules of `normalize` apply, and the scheme must be
    /// `https` — the sign-in posts the account password, which must never
    /// travel unencrypted. The path rule stays the direct one (origin
    /// only), because the relay prefix belongs to the service base a
    /// remote record stores, not to the server the user signs in on.
    static func normalizeRemoteOrigin(_ raw: String) throws -> String {
        let origin = try normalize(raw)
        guard
            let components = URLComponents(string: origin),
            let scheme = components.scheme?.lowercased()
        else {
            throw InvalidAddressError(reason: "This is not a usable address. Enter it as https://host.")
        }
        guard scheme == "https" else {
            throw InvalidAddressError(
                reason: "The conductor address must use https:// — signing in sends the account password."
            )
        }
        return origin
    }

    /// Validates the path prefix of a relay base address (reserved
    /// `kind=conductor`, the #288 `/p/{service_id}` form). The prefix is
    /// optional (a bare host is fine); when present it must be plain path
    /// segments: no empty segments (`//`) and no `.` or `..` segments that
    /// would climb out of the prefix. Query and fragment markers are
    /// already rejected before this runs.
    private static func validatePrefixPath(_ path: Substring) throws {
        guard !path.isEmpty else { return }
        guard path.hasPrefix("/") else {
            throw InvalidAddressError(reason: "The address path must start with a slash.")
        }
        let segments = path.dropFirst().split(separator: "/", omittingEmptySubsequences: false)
        for segment in segments {
            if segment.isEmpty {
                throw InvalidAddressError(reason: "The address path must not contain an empty segment (//).")
            }
            if segment == "." || segment == ".." {
                throw InvalidAddressError(reason: "The address path must not contain . or .. segments.")
            }
        }
    }

    /// Reads the port off the `host[:port]` authority. Returns nil when no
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
    /// Drops a lowercase-scheme prefix; the scheme was already validated to
    /// be http or https, possibly typed in a different letter case. The
    /// scheme part is ASCII, so lowercasing it never changes the length and
    /// the substring indices stay aligned.
    func droppingSchemePrefix(_ prefix: String) -> Substring {
        guard lowercased().hasPrefix(prefix) else { return self[...] }
        return dropFirst(prefix.count)
    }
}
