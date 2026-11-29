import Foundation

/// The FILES summary (design §3.5): the session's changed files, aggregated
/// from `tool_call` targets — the same source and rules as the web client.
/// Pure computation over the timeline state, so both devices and the tests
/// share one implementation.
enum FileSummary {
    /// Tool actions that count as file changes (the web's FILE_ACTIONS set).
    static let fileActions: Set<String> = ["write_file", "edit_file", "delete_file", "move_file"]

    /// One FILES row.
    struct Row: Identifiable, Equatable, Hashable, Sendable {
        /// Absolute path on the server.
        let path: String
        /// Display form: relative to the turn workdir when inside it,
        /// otherwise the absolute path (row then shows the full path).
        let display: String
        /// True when the file lives outside the turn workdir (api.md §13.4):
        /// the content page opens it through the workdir-level endpoints
        /// with the file's own directory as the browse root.
        let outsideRoot: Bool
        /// Added / removed line counts derived from the tool content where
        /// possible; nil when the content carries no usable diff or text.
        let added: Int?
        let removed: Int?

        var id: String { path }
    }

    // MARK: - Session aggregation

    /// Session-level FILES rows: every turn's rows merged by path, one row
    /// per file. Counts add up when both sides know them; the job ordinal
    /// keeps the last known value.
    static func sessionRows(from state: TimelineState) -> [Row] {
        var merged = [String: Row]()
        var order = [String]()
        for turnID in state.order {
            guard let entry = state.turns[turnID] else { continue }
            for row in rows(for: entry) {
                if let existing = merged[row.path] {
                    merged[row.path] = Row(
                        path: row.path,
                        display: row.display,
                        outsideRoot: existing.outsideRoot || row.outsideRoot,
                        added: sum(existing.added, row.added),
                        removed: sum(existing.removed, row.removed)
                    )
                } else {
                    merged[row.path] = row
                    order.append(row.path)
                }
            }
        }
        return order.compactMap { merged[$0] }
    }

    private static func sum(_ a: Int?, _ b: Int?) -> Int? {
        switch (a, b) {
        case let (a?, b?): return a + b
        case let (a?, nil): return a
        case let (nil, b?): return b
        default: return nil
        }
    }

    // MARK: - Per turn

    /// One turn's FILES rows: file-action tool calls' targets, filtered,
    /// workdir-relative and annotated with the derived counts.
    static func rows(for entry: TurnEntry) -> [Row] {
        var rows = [Row]()
        let workdir = entry.turn.workdir
        for tool in entry.toolCalls {
            guard fileActions.contains(tool.action) else { continue }
            let targets = tool.targets?.arrayValue?.compactMap { $0.stringValue } ?? []
            for target in targets {
                // The workdir itself is not a changed file (shell tools report
                // the current directory as a target).
                if target == workdir || target == workdir.trimmingCharacters(in: CharacterSet(charactersIn: "/")) {
                    continue
                }
                // Display filter for junk targets that survive in stored
                // history (the producer-side fix keeps new events clean).
                guard FileTargets.isPlausibleFilePath(target) else { continue }
                let display = FileTargets.relativize(target, workdir: workdir)
                let stats = diffStats(for: tool)
                rows.append(Row(
                    path: target,
                    display: display.display,
                    outsideRoot: display.outside,
                    added: stats.added,
                    removed: stats.removed
                ))
            }
        }
        return rows
    }

    /// Added / removed counts from the tool content, best effort: a write
    /// counts every content line as added; an edit counts `+` / `-` lines of
    /// a unified diff. Anything else reports nil.
    static func diffStats(for tool: ToolCallRecord) -> (added: Int?, removed: Int?) {
        let text = Self.contentText(tool.content)
        switch tool.action {
        case "write_file":
            guard !text.isEmpty else { return (nil, nil) }
            return (text.split(separator: "\n", omittingEmptySubsequences: false).count, 0)
        case "edit_file":
            guard !text.isEmpty else { return (nil, nil) }
            var added = 0
            var removed = 0
            for line in text.split(separator: "\n", omittingEmptySubsequences: false) {
                if line.hasPrefix("+") && !line.hasPrefix("+++") {
                    added += 1
                } else if line.hasPrefix("-") && !line.hasPrefix("---") {
                    removed += 1
                }
            }
            if added > 0 || removed > 0 {
                return (added, removed)
            }
            return (nil, nil)
        default:
            return (nil, nil)
        }
    }

    /// Tool content (a string, a block array or an object) → plain text,
    /// joining text blocks. Mirrors the web's `extractContentText`.
    static func contentText(_ content: JSONValue?) -> String {
        switch content {
        case .string(let value):
            return value
        case .array(let items):
            return items.map { chunkText($0) }.joined()
        case .some(let value):
            return chunkText(value)
        case nil:
            return ""
        }
    }

    private static func chunkText(_ value: JSONValue) -> String {
        value.textBlockContent ?? ""
    }

    // MARK: - Unified diff display

    enum DiffLineKind: Equatable {
        case header
        case add
        case remove
        case context
    }

    struct DiffLine: Equatable {
        let kind: DiffLineKind
        /// The raw line text including its leading `+` / `-` / space.
        let text: String
    }

    /// Parses unified diff text into display lines: `@@` and `+++`/`---`
    /// heads → header, `+` → add, `-` → remove, the rest → context. Display
    /// only — no semantic merging.
    static func parseUnifiedDiff(_ text: String) -> [DiffLine] {
        guard !text.isEmpty else { return [] }
        return text.split(separator: "\n", omittingEmptySubsequences: false).map { line in
            if line.hasPrefix("@@") || line.hasPrefix("+++") || line.hasPrefix("---") {
                return DiffLine(kind: .header, text: String(line))
            }
            if line.hasPrefix("+") {
                return DiffLine(kind: .add, text: String(line))
            }
            if line.hasPrefix("-") {
                return DiffLine(kind: .remove, text: String(line))
            }
            return DiffLine(kind: .context, text: String(line))
        }
    }

    /// Normalizes the text extracted from an edit tool's content into
    /// displayable diff text. Some providers wrap the diff in a JSON envelope
    /// (`display.structuredPatch[].lines`, already prefixed); when that parses,
    /// the patch lines are used, otherwise the raw text passes through.
    static func coerceDiffText(_ raw: String) -> String {
        guard raw.trimmingCharacters(in: .whitespaces).hasPrefix("{") else { return raw }
        guard let data = raw.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let display = object["display"] as? [String: Any],
              let patches = display["structuredPatch"] as? [[String: Any]] else {
            return raw
        }
        var lines = [String]()
        for patch in patches {
            if let patchLines = patch["lines"] as? [String] {
                lines.append(contentsOf: patchLines)
            }
        }
        return lines.isEmpty ? raw : lines.joined(separator: "\n")
    }

    /// The unified diff text an edit tool call carries (for the content
    /// page's DIFF view); nil when the content holds no diff.
    static func diffText(for tool: ToolCallRecord) -> String? {
        guard tool.action == "edit_file" else { return nil }
        let raw = contentText(tool.content)
        guard !raw.isEmpty else { return nil }
        return coerceDiffText(raw)
    }
}
