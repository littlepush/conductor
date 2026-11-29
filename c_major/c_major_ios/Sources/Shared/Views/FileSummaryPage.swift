import SwiftUI

/// The FILES page (design §3.2/§3.5, the pushed equivalent of the web's
/// FILES drawer tab): every file the session's tool calls touched, merged by
/// path. Tapping a row pushes the file content page.
struct FileSummaryPage: View {
    let server: ServerConnection
    let credential: PodiumCredential
    /// The session's timeline state, read for the aggregation.
    let state: TimelineState
    /// Pushes the content page for an absolute path.
    let onOpenAbsolutePath: (String, String?) -> Void

    @State private var rows: [FileSummary.Row] = []

    @Environment(\.skinPalette) private var palette

    var body: some View {
        List {
            if rows.isEmpty {
                Text("No file changes yet. Files the agent writes, edits or moves show up here.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                Section {
                    ForEach(rows) { row in
                        rowView(row)
                    }
                } header: {
                    Text("\(rows.count) file\(rows.count == 1 ? "" : "s") changed")
                        .font(.caption)
                }
            }
        }
        .listStyle(.plain)
        .navigationTitle("Files")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .task {
            let snapshot = state
            let result = await Task.detached(priority: .userInitiated) {
                FileSummary.sessionRows(from: snapshot)
            }.value
            guard !Task.isCancelled else { return }
            rows = result
        }
    }

    private func rowView(_ row: FileSummary.Row) -> some View {
        Button {
            onOpenAbsolutePath(row.path, workdir)
        } label: {
            CampusDataRow(
                title: FileTargets.basename(row.display),
                detail: row.outsideRoot ? row.path : row.display,
                systemImage: FSImages.isImageFile(row.path) ? "photo" : "doc.text",
                detailColor: row.outsideRoot
                    ? palette.color(.warn) : palette.color(.textSecondary)
            ) {
                countsView(row)
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(row.path)
    }

    /// Added / removed counts when the tool content carried them.
    @ViewBuilder
    private func countsView(_ row: FileSummary.Row) -> some View {
        HStack(spacing: 6) {
            if let added = row.added {
                Text("+\(added)")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(palette.color(.ok))
            }
            if let removed = row.removed {
                Text("-\(removed)")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(palette.color(.err))
            }
        }
    }

    /// The first turn's workdir — the context used to decide session-level
    /// vs workdir-level reads for rows. Rows outside any turn workdir open
    /// with their own directory as the root either way.
    private var workdir: String? {
        state.order.compactMap { state.turns[$0]?.turn.workdir }.first
    }
}

/// The DIFF view: the edit tool call's unified diff, lines colored by kind
/// (web S2.8 parity). Display only — no semantic merging.
///
/// Render caps (issue #315): a large edit's diff can hold thousands of
/// lines or single over-long lines; both were freezing the page. The parse
/// runs once at init and the rendered rows stay bounded.
struct DiffTextView: View {
    static let renderedLineLimit = 2_000
    static let renderedLineLengthLimit = 2_000

    private let displayLines: [FileSummary.DiffLine]
    private let totalLineCount: Int
    private let truncatedLineCount: Int

    @Environment(\.skinPalette) private var palette

    init(diffText: String) {
        let parsed = FileSummary.parseUnifiedDiff(FileSummary.coerceDiffText(diffText))
        totalLineCount = parsed.count
        var truncated = 0
        displayLines = parsed.prefix(Self.renderedLineLimit).map { line in
            guard line.text.count > Self.renderedLineLengthLimit else { return line }
            truncated += 1
            return FileSummary.DiffLine(
                kind: line.kind,
                text: String(line.text.prefix(Self.renderedLineLengthLimit))
                    + " … line cut for display (\(line.text.count) characters total)"
            )
        }
        truncatedLineCount = truncated
    }

    var body: some View {
        ScrollView {
            if displayLines.isEmpty {
                Text("This edit carries no diff.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
                    .padding()
            } else {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(displayLines.indices, id: \.self) { index in
                        let line = displayLines[index]
                        Text(line.text)
                            .font(.system(.footnote, design: .monospaced))
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.vertical, 1)
                            .padding(.horizontal, 8)
                            .background(background(for: line.kind))
                            .foregroundStyle(foreground(for: line.kind))
                    }
                    if totalLineCount > Self.renderedLineLimit || truncatedLineCount > 0 {
                        VStack(alignment: .leading, spacing: 4) {
                            if totalLineCount > Self.renderedLineLimit {
                                Label(
                                    "Showing the first \(Self.renderedLineLimit) of \(totalLineCount) diff lines.",
                                    systemImage: "scissors"
                                )
                            }
                            if truncatedLineCount > 0 {
                                Label(
                                    "\(truncatedLineCount) line(s) longer than \(Self.renderedLineLengthLimit) characters were cut for display.",
                                    systemImage: "scissors"
                                )
                            }
                        }
                        .font(.caption)
                        .foregroundStyle(palette.color(.warn))
                        .padding(.top, 8)
                        .padding(.horizontal, 8)
                    }
                }
                .padding(.vertical, 4)
                .textSelection(.enabled)
            }
        }
    }

    private func background(for kind: FileSummary.DiffLineKind) -> Color {
        switch kind {
        // The palette has no soft ok/err tokens, so the washes keep their
        // original opacity over the palette colors.
        case .add: return palette.color(.ok).opacity(0.12)
        case .remove: return palette.color(.err).opacity(0.12)
        case .header: return palette.color(.bgInset)
        case .context: return .clear
        }
    }

    private func foreground(for kind: FileSummary.DiffLineKind) -> Color {
        switch kind {
        case .add: return palette.color(.ok)
        case .remove: return palette.color(.err)
        case .header: return palette.color(.textSecondary)
        case .context: return palette.color(.textPrimary)
        }
    }
}

/// The Markdown preview for .md files (web S2.8: PREVIEW default). Rendered
/// with the system Markdown parser; file-shaped links hand back to the
/// content page flow, everything else keeps the system behavior.
struct MarkdownPreviewView: View {
    let text: String
    let onOpenLink: (URL) -> Void

    var body: some View {
        ScrollView {
            CampusMarkdownView(text: text)
                .padding()
        }
        .environment(\.openURL, OpenURLAction { url in
            if FileTargets.filePathFromHref(url.absoluteString) != nil {
                onOpenLink(url)
                return .handled
            }
            return .systemAction
        })
    }
}

/// Renders the block structure that SwiftUI's single Markdown `Text` drops:
/// headings, paragraphs, lists and code blocks keep separate lines while
/// inline emphasis and links still use Foundation's Markdown parser.
///
/// Render caps (issue #315): the file preview serves up to 2 MiB, and
/// parsing plus text-shaping that much on the main thread froze the page.
/// The parse runs once at init; blocks and block sizes are bounded.
struct CampusMarkdownView: View {
    static let blockLimit = 500
    static let blockLengthLimit = 5_000

    private let blocks: [CampusMarkdownBlock]
    private let truncated: Bool

    init(text: String) {
        let parsed = CampusMarkdownParser.parse(text)
        truncated = parsed.count > Self.blockLimit
        blocks = parsed.prefix(Self.blockLimit).map(Self.capped)
    }

    /// Cuts one block's content at the display limit, keeping its kind.
    private static func capped(_ block: CampusMarkdownBlock) -> CampusMarkdownBlock {
        switch block {
        case .heading(let level, let text):
            return .heading(level: level, text: String(text.prefix(blockLengthLimit)) + cutMark(text))
        case .paragraph(let text):
            return .paragraph(String(text.prefix(blockLengthLimit)) + cutMark(text))
        case .listItem(let marker, let text):
            return .listItem(marker: marker, text: String(text.prefix(blockLengthLimit)) + cutMark(text))
        case .code(let text):
            return .code(String(text.prefix(blockLengthLimit)) + cutMark(text))
        }
    }

    private static func cutMark(_ content: String) -> String {
        content.count > blockLengthLimit ? "\n… cut for display" : ""
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                blockView(block)
            }
            if truncated {
                Label("Showing the first \(Self.blockLimit) blocks of this document.", systemImage: "scissors")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .textSelection(.enabled)
    }

    @ViewBuilder
    private func blockView(_ block: CampusMarkdownBlock) -> some View {
        switch block {
        case .heading(let level, let content):
            inlineText(content)
                .font(headingFont(level))
        case .paragraph(let content):
            inlineText(content)
                .font(.body)
        case .listItem(let marker, let content):
            HStack(alignment: .top, spacing: 8) {
                Text(marker)
                    .font(.body.monospaced())
                inlineText(content)
                    .font(.body)
            }
        case .code(let content):
            Text(content)
                .font(.system(.footnote, design: .monospaced))
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))
        }
    }

    private func inlineText(_ content: String) -> Text {
        if let rendered = try? AttributedString(markdown: content) {
            return Text(rendered)
        }
        return Text(content)
    }

    private func headingFont(_ level: Int) -> Font {
        switch level {
        case 1: return .title2.weight(.semibold)
        case 2: return .headline.weight(.semibold)
        default: return .subheadline.weight(.semibold)
        }
    }
}

enum CampusMarkdownBlock: Equatable {
    case heading(level: Int, text: String)
    case paragraph(String)
    case listItem(marker: String, text: String)
    case code(String)
}

enum CampusMarkdownParser {
    static func parse(_ source: String) -> [CampusMarkdownBlock] {
        var blocks: [CampusMarkdownBlock] = []
        var paragraph: [String] = []
        var code: [String] = []
        var readingCode = false

        func flushParagraph() {
            guard !paragraph.isEmpty else { return }
            blocks.append(.paragraph(paragraph.joined(separator: " ")))
            paragraph.removeAll()
        }

        func flushCode() {
            guard !code.isEmpty else { return }
            blocks.append(.code(code.joined(separator: "\n")))
            code.removeAll()
        }

        for rawLine in source.components(separatedBy: "\n") {
            let trimmed = rawLine.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("```") {
                if readingCode {
                    flushCode()
                } else {
                    flushParagraph()
                }
                readingCode.toggle()
                continue
            }
            if readingCode {
                code.append(rawLine)
                continue
            }
            if trimmed.isEmpty {
                flushParagraph()
                continue
            }
            if let heading = heading(from: trimmed) {
                flushParagraph()
                blocks.append(.heading(level: heading.level, text: heading.text))
                continue
            }
            if let item = listItem(from: trimmed) {
                flushParagraph()
                blocks.append(.listItem(marker: item.marker, text: item.text))
                continue
            }
            paragraph.append(trimmed)
        }
        flushParagraph()
        flushCode()
        return blocks
    }

    private static func heading(from line: String) -> (level: Int, text: String)? {
        let prefix = line.prefix(while: { $0 == "#" })
        guard 1...6 ~= prefix.count else { return nil }
        let remainder = line.dropFirst(prefix.count)
        guard remainder.first == " " else { return nil }
        return (prefix.count, String(remainder.dropFirst()))
    }

    private static func listItem(from line: String) -> (marker: String, text: String)? {
        if line.hasPrefix("- ") || line.hasPrefix("* ") {
            return ("•", String(line.dropFirst(2)))
        }
        let digits = line.prefix(while: \.isNumber)
        guard !digits.isEmpty else { return nil }
        let suffix = line.dropFirst(digits.count)
        guard suffix.hasPrefix(". ") else { return nil }
        return ("\(digits).", String(suffix.dropFirst(2)))
    }
}
