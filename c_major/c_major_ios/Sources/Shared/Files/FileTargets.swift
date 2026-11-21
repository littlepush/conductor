import Foundation

/// File path rules shared by every entry point that opens the file content
/// page (tool-row file chips, FILES rows and markdown links in assistant
/// messages — api.md §13.4). One implementation for all of them: a blocklist
/// that rejects tokens which clearly cannot be real file paths (URLs, globs,
/// shell metacharacters, plain-number names) without restricting the rest of
/// the character set — non-ASCII file names and names containing spaces pass
/// through untouched (Phase 3 requires space-containing names to open; the
/// shell-junk tokens are still caught by their metacharacters, and a false
/// positive costs only a content page whose read answers 404 with a retry).
enum FileTargets {
    /// Tokens containing these characters (`2>/dev/null;`, `$(ls …`,
    /// `src/*.py`) cannot be file paths. Interior plain spaces are not in
    /// the list — real file names carry them ("Untitled Folder 2"); only
    /// leading/trailing whitespace is rejected (padded junk, not a name).
    private static let implausibleCharacters: Set<Character> = [
        ";", "|", "&", "<", ">", "(", ")", "{", "}", "$", "*", "?", "[", "]", "'", "\"", "`", "\\",
        "\t", "\n", "\r",
    ]
    /// A scheme segment (`http:`); real file names contain no colon segment
    /// ending right there.
    private static let schemeLike = try! NSRegularExpression(pattern: "^[A-Za-z][A-Za-z0-9+.-]*:$")
    /// A host:port segment (`localhost:5173`).
    private static let hostPortLike = try! NSRegularExpression(pattern: "^[A-Za-z0-9.-]+:[0-9]+$")
    /// A plain-number basename (`0.5`).
    private static let numberLike = try! NSRegularExpression(pattern: "^[0-9][0-9.,]*$")

    /// Segment-level filter. After normalization no double slashes remain —
    /// one means a URL (`http://`) leaked into the path. A `~` segment is a
    /// leftover of old un-expanded home joins (current baton expands it).
    /// `allowHomeLead` is only for markdown links written as `~/x` or
    /// `~user/x`: the home directory is expanded on the server (the phone
    /// may not be the server machine), so the client must pass it through.
    private static func plausibleSegments(_ path: String, allowHomeLead: Bool) -> Bool {
        if path.contains("//") || path == "/dev/null" || path.hasSuffix("/dev/null") {
            return false
        }
        let segments = path.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        guard let basename = segments.last else { return false }
        if matches(numberLike, basename) {
            return false
        }
        for (index, segment) in segments.enumerated() {
            if segment.isEmpty { continue }
            if segment == "~" {
                if allowHomeLead && index == 0 { continue }
                return false
            }
            if segment.contains("::") || matches(schemeLike, segment) || matches(hostPortLike, segment) {
                return false
            }
        }
        return true
    }

    private static func matches(_ regex: NSRegularExpression, _ text: String) -> Bool {
        regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil
    }

    /// Display filter for tool targets and link candidates: false when the
    /// token clearly is not a file path.
    static func isPlausibleFilePath(_ path: String) -> Bool {
        if path.isEmpty || path == "." || path == ".." {
            return false
        }
        // Padded tokens are junk, not names; interior spaces are fine.
        if path != path.trimmingCharacters(in: .whitespaces) {
            return false
        }
        if path.contains(where: { implausibleCharacters.contains($0) }) {
            return false
        }
        // Tool targets are absolute paths with the home directory already
        // expanded; a leading `~` is old data and stays filtered.
        if path.hasPrefix("~") {
            return false
        }
        return plausibleSegments(path, allowHomeLead: false)
    }

    /// A markdown link href → the file path on the server; nil when the href
    /// is not file-shaped. Only three spellings are accepted: an absolute
    /// `/` path, the `~/` or `~user/` home spelling, and a local `file://`
    /// URI. Everything else (http(s), relative links, anchors, the remote
    /// `file://host` form) returns nil. Percent-encoding is decoded before
    /// the check, so `/a%20b` opens as `/a b` — spaces are legal in names.
    static func filePathFromHref(_ href: String?) -> String? {
        guard var path = href, !path.isEmpty else { return nil }
        if path.hasPrefix("file://") {
            // `file://host/path` is the remote form, not a local path.
            if path.range(of: "^file://[^/]", options: .regularExpression) != nil {
                return nil
            }
            path = String(path.dropFirst("file://".count))
        }
        let decoded = path.removingPercentEncoding ?? ""
        // Padded results are junk; interior spaces survive the decode.
        if decoded.isEmpty || decoded != decoded.trimmingCharacters(in: .whitespaces) {
            return nil
        }
        if decoded.contains(where: { implausibleCharacters.contains($0) }) {
            return nil
        }
        if decoded.hasPrefix("/") {
            return plausibleSegments(decoded, allowHomeLead: false) ? decoded : nil
        }
        if decoded.hasPrefix("~") {
            return plausibleSegments(decoded, allowHomeLead: true) ? decoded : nil
        }
        return nil
    }

    /// One path target split for the file content page (api.md §13.4):
    /// - inside the workdir: browse root = the workdir, the file is read
    ///   through the session-level endpoints (§13.1/13.2);
    /// - outside: root = the file's directory, the file name becomes the
    ///   relative path and reads go through the workdir-level endpoints
    ///   (§13.6). The tree browsing that root cannot go above it.
    /// A trailing slash (a directory link) yields an empty relative path and
    /// the page lists the directory.
    static func splitViewerRoot(absolutePath: String, workdir: String) -> (inside: Bool, root: String, rel: String) {
        let trimmedWorkdir = dropTrailingSlashes(workdir)
        if !trimmedWorkdir.isEmpty,
           absolutePath == trimmedWorkdir || absolutePath.hasPrefix("\(trimmedWorkdir)/") {
            let rel = absolutePath == trimmedWorkdir ? "" : String(absolutePath.dropFirst(trimmedWorkdir.count + 1))
            return (true, trimmedWorkdir, rel)
        }
        guard let slash = absolutePath.lastIndex(of: "/") else {
            return (false, absolutePath, "")
        }
        let root = slash == absolutePath.startIndex ? "/" : String(absolutePath[..<slash])
        let rel = String(absolutePath[absolutePath.index(after: slash)...])
        return (false, root, rel)
    }

    private static func dropTrailingSlashes(_ value: String) -> String {
        var result = Substring(value)
        while result.count > 1 && result.hasSuffix("/") {
            result = result.dropLast()
        }
        return String(result)
    }

    /// The display form of an absolute path relative to the workdir; paths
    /// outside the workdir come back unchanged with `outside` set.
    static func relativize(_ absolutePath: String, workdir: String) -> (display: String, outside: Bool) {
        let split = splitViewerRoot(absolutePath: absolutePath, workdir: workdir)
        if split.inside {
            return (split.rel.isEmpty ? absolutePath : split.rel, false)
        }
        return (absolutePath, true)
    }

    /// The last path segment, for titles and chips.
    static func basename(_ path: String) -> String {
        let trimmed = path.hasSuffix("/") ? String(path.dropLast()) : path
        return trimmed.split(separator: "/").last.map(String.init) ?? trimmed
    }
}
