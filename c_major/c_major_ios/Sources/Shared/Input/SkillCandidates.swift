import Foundation

/// The input box's `/` skill candidates (design §6.2). Everything stays
/// plain text: the candidates come from `GET /api/providers/metadata`
/// (`ok = true` providers only), the query is the `/token` at the text
/// cursor, and picking one rewrites that token in the draft verbatim as
/// `/name ` with a trailing space. Send and queue then carry it like any
/// other text — no separate skill object exists on the wire.
///
/// Token rules match the web composer's `skillToken.ts`: tokens are
/// whitespace-delimited, the caret must sit inside the token and strictly
/// after the leading `/`, and only name-prefix positions open the menu
/// (`/etc/hosts` never matches a skill, it is just plain text unless a
/// skill named `etc/hosts` exists).
enum SkillCandidates {
    /// Upper bound on the visible rows (the web overlay filters at 30 as
    /// well; the rest stays reachable by narrowing the query).
    static let maxVisible = 30

    /// One candidate row: the provider's skill plus its provider, kept for
    /// the row caption when no single provider is selected.
    struct Candidate: Equatable, Identifiable, Sendable {
        let id: String
        let name: String
        let description: String
        let source: String
        let provider: String
    }

    /// Builds the candidate list from provider metadata: only `ok = true`
    /// providers contribute; with a selected provider only that provider's
    /// skills, without one the union over all usable providers. The order
    /// follows the metadata order — no re-sorting.
    static func build(providers: [ProviderMetadata], selectedProvider: String?) -> [Candidate] {
        var items: [Candidate] = []
        for entry in providers where entry.ok {
            if let selectedProvider, entry.provider != selectedProvider {
                continue
            }
            for skill in entry.skills ?? [] {
                items.append(Candidate(
                    id: skill.id,
                    name: skill.name,
                    description: skill.description,
                    source: skill.source,
                    provider: entry.provider
                ))
            }
        }
        return items
    }

    /// Substring filter over name and description (ASCII case-insensitive,
    /// the same rule as the web). An empty query returns the list capped.
    static func filter(_ items: [Candidate], query: String) -> [Candidate] {
        let needle = query.trimmingCharacters(in: .whitespaces).lowercased()
        let matched = needle.isEmpty ? items : items.filter { item in
            item.name.lowercased().contains(needle)
                || item.description.lowercased().contains(needle)
        }
        return Array(matched.prefix(maxVisible))
    }

    /// The state that drives the candidate panel: the typed part of the
    /// token (`query`, text after the `/` up to the cursor) and the token's
    /// full span, so picking or dismissing can rewrite the whole word even
    /// when the caret sits mid-token.
    struct Query: Equatable {
        let typed: String
        let tokenStart: Int
        let tokenEnd: Int
    }

    /// Finds the slash token at the cursor. `cursor` is a UTF-16 offset
    /// (the unit UITextField and UITextView report). Returns nil when the
    /// cursor is outside the text, not inside a token, or sits on or before
    /// the token's `/`.
    static func slashQuery(text: String, cursor: Int) -> Query? {
        let units = text.utf16.count
        guard cursor > 0, cursor <= units else { return nil }
        let cursorIndex = String.Index(utf16Offset: cursor, in: text)
        let whitespace = CharacterSet.whitespacesAndNewlines
        // Walk back to the token start: the first position whose preceding
        // character is whitespace (or the text start).
        var startIndex = cursorIndex
        while startIndex > text.startIndex {
            let previous = text.index(before: startIndex)
            if text[previous].unicodeScalars.allSatisfy({ whitespace.contains($0) }) {
                break
            }
            startIndex = previous
        }
        // The token start must be the `/` itself for a slash token. The
        // cursor can sit at the text end with a trailing whitespace before
        // it — then the scan left `startIndex` on the end index, which is
        // never subscriptable, hence the range guard first.
        guard startIndex < text.endIndex, text[startIndex] == "/" else { return nil }
        guard startIndex < cursorIndex else { return nil }
        // Walk forward from the cursor to the token end (next whitespace).
        var endIndex = cursorIndex
        while endIndex < text.endIndex {
            if text[endIndex].unicodeScalars.allSatisfy({ whitespace.contains($0) }) {
                break
            }
            endIndex = text.index(after: endIndex)
        }
        return Query(
            typed: String(text[text.index(after: startIndex)..<cursorIndex]),
            tokenStart: startIndex.utf16Offset(in: text),
            tokenEnd: endIndex.utf16Offset(in: text)
        )
    }

    /// Replaces the whole token at the cursor with `/name ` (trailing
    /// space) and puts the cursor right after the space. Returns nil when
    /// there is no slash token at the cursor — the caller keeps the text.
    static func insert(name: String, text: String, cursor: Int) -> (text: String, cursor: Int)? {
        guard let query = slashQuery(text: text, cursor: cursor) else { return nil }
        let startIndex = String.Index(utf16Offset: query.tokenStart, in: text)
        let endIndex = String.Index(utf16Offset: query.tokenEnd, in: text)
        let replacement = "/\(name) "
        var output = text
        output.replaceSubrange(startIndex..<endIndex, with: replacement)
        let newCursor = query.tokenStart + (replacement as NSString).length
        return (output, newCursor)
    }

    /// Removes the unconfirmed token at the cursor and leaves the cursor at
    /// its place (the dismiss-without-picking path; the rest of the text is
    /// untouched). Returns nil when there is no token to remove.
    static func deleteToken(text: String, cursor: Int) -> (text: String, cursor: Int)? {
        guard let query = slashQuery(text: text, cursor: cursor) else { return nil }
        let startIndex = String.Index(utf16Offset: query.tokenStart, in: text)
        let endIndex = String.Index(utf16Offset: query.tokenEnd, in: text)
        var output = text
        output.removeSubrange(startIndex..<endIndex)
        return (output, query.tokenStart)
    }
}
