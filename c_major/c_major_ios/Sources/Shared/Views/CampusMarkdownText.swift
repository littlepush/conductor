import SwiftUI

/// Block-level markdown rendering for message text (issue #314 P2).
///
/// `AttributedString(markdown:)` only styles inline spans, so headings,
/// lists, code fences and quotes collapsed into dense paragraphs. This
/// renderer first splits the text into blocks, then renders each block with
/// the Campus typography mapping from the plan §5.2: headings use the label
/// role, code blocks sit on an inset surface, lists indent with markers,
/// and every block gets breathing room. Inline styles still come from
/// `AttributedString(markdown:)`.
struct CampusMarkdownText: View {
    let text: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            let blocks = MarkdownBlockParser.parse(text)
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                blockView(block)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private func blockView(_ block: MarkdownBlock) -> some View {
        switch block {
        case .heading(let level, let inline):
            inlineText(inline, fontRole: level <= 2 ? .sessionTitle : .control,
                       weight: .semibold)
                .padding(.top, level <= 2 ? 6 : 2)
        case .paragraph(let inline):
            inlineText(inline, fontRole: .body, weight: .regular)
        case .codeLine(let line, let fenced):
            Text(line.isEmpty ? " " : line)
                .campusTextStyle(.command)
                .foregroundStyle(palette.color(.primaryText))
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 12)
                .padding(.vertical, 2)
                .background(
                    palette.color(.fieldBackground),
                    in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                )
                .opacity(fenced ? 1 : 0.85)
        case .codeBlock(let lines):
            // One surface for the whole fence, not per line.
            VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                    Text(line.isEmpty ? " " : line)
                        .campusTextStyle(.command)
                        .foregroundStyle(palette.color(.primaryText))
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 9)
            .background(
                palette.color(.fieldBackground),
                in: RoundedRectangle(cornerRadius: 7, style: .continuous)
            )
        case .listItems(let items, let ordered):
            VStack(alignment: .leading, spacing: 3) {
                ForEach(Array(items.enumerated()), id: \.offset) { index, inline in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(ordered ? "\(index + 1)." : "•")
                            .campusTextStyle(.body)
                            .foregroundStyle(palette.color(.textSecondary))
                        inlineText(inline, fontRole: .body, weight: .regular)
                    }
                }
            }
            .padding(.leading, 10)
        case .quote(let lines):
            VStack(alignment: .leading, spacing: 3) {
                ForEach(Array(lines.enumerated()), id: \.offset) { _, inline in
                    inlineText(inline, fontRole: .caption, weight: .regular)
                }
            }
            .padding(.leading, 10)
            .overlay(alignment: .leading) {
                RoundedRectangle(cornerRadius: 1)
                    .fill(palette.color(.textSecondary))
                    .frame(width: 2)
            }
        }
    }

    private func inlineText(_ inline: String, fontRole: CampusTypography, weight: Font.Weight) -> some View {
        Text(inlineStyled(inline))
            .campusTextStyle(fontRole)
            .foregroundStyle(palette.color(.primaryText))
    }

    /// Inline markdown (bold/italic/code/links) through AttributedString,
    /// kept only for spans inside one block.
    private func inlineStyled(_ raw: String) -> AttributedString {
        var attributed = (try? AttributedString(
            markdown: raw,
            options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        )) ?? AttributedString(raw)
        attributed.foregroundColor = palette.color(.primaryText)
        return attributed
    }
}

/// One parsed block of markdown source.
enum MarkdownBlock {
    case heading(level: Int, inline: String)
    case paragraph(inline: String)
    /// A single code line outside a fence (e.g. a lone `path/to/file`).
    case codeLine(line: String, fenced: Bool)
    case codeBlock(lines: [String])
    case listItems(items: [String], ordered: Bool)
    case quote(lines: [String])
}

enum MarkdownBlockParser {
    static func parse(_ text: String) -> [MarkdownBlock] {
        var blocks: [MarkdownBlock] = []
        let lines = text.components(separatedBy: "\n")
        var index = 0

        while index < lines.count {
            let line = lines[index]
            let trimmed = line.trimmingCharacters(in: .whitespaces)

            // Fenced code block
            if trimmed.hasPrefix("```") {
                var body: [String] = []
                index += 1
                while index < lines.count {
                    let fenceClose = lines[index].trimmingCharacters(in: .whitespaces)
                    if fenceClose.hasPrefix("```") { index += 1; break }
                    body.append(lines[index])
                    index += 1
                }
                blocks.append(.codeBlock(lines: body))
                continue
            }

            // Heading
            if let level = headingLevel(trimmed) {
                blocks.append(.heading(level: level, inline: String(trimmed.drop(while: { $0 == "#" })).trimmingCharacters(in: .whitespaces)))
                index += 1
                continue
            }

            // Block quote run
            if trimmed.hasPrefix(">") {
                var quoted: [String] = []
                while index < lines.count {
                    let t = lines[index].trimmingCharacters(in: .whitespaces)
                    guard t.hasPrefix(">") else { break }
                    quoted.append(String(t.dropFirst()).trimmingCharacters(in: .whitespaces))
                    index += 1
                }
                blocks.append(.quote(lines: quoted))
                continue
            }

            // List run (ordered or unordered, not mixed within one run)
            if let ordered = listMarker(trimmed) {
                var items: [String] = []
                while index < lines.count {
                    let t = lines[index].trimmingCharacters(in: .whitespaces)
                    guard let marker = listMarker(t) else {
                        // Continuation lines indent under the item.
                        if !t.isEmpty, t.count > trimmed.count, lineIndented(lines[index]) {
                            items[items.count - 1] += " " + t
                            index += 1
                            continue
                        }
                        break
                    }
                    if marker != ordered { break }
                    items.append(content(afterListMarker: t))
                    index += 1
                }
                blocks.append(.listItems(items: items, ordered: ordered))
                continue
            }

            // Blank line ends a paragraph
            if trimmed.isEmpty {
                index += 1
                continue
            }

            // Paragraph: consume until a blank line or another block starter
            var paragraph: [String] = [trimmed]
            index += 1
            while index < lines.count {
                let t = lines[index].trimmingCharacters(in: .whitespaces)
                if t.isEmpty || headingLevel(t) != nil || t.hasPrefix("```")
                    || t.hasPrefix(">") || listMarker(t) != nil {
                    break
                }
                paragraph.append(t)
                index += 1
            }
            blocks.append(.paragraph(inline: paragraph.joined(separator: "\n")))
        }

        return blocks
    }

    private static func headingLevel(_ line: String) -> Int? {
        guard line.hasPrefix("#") else { return nil }
        let hashes = line.prefix(while: { $0 == "#" }).count
        guard hashes <= 6, line.count > hashes,
              line[line.index(line.startIndex, offsetBy: hashes)] == " " else { return nil }
        return hashes
    }

    /// Returns true for an unordered marker and false for an ordered one;
    /// nil when the line is not a list item.
    private static func listMarker(_ line: String) -> Bool? {
        if line.hasPrefix("- ") || line.hasPrefix("* ") || line.hasPrefix("+ ") {
            return true
        }
        if let match = line.range(of: #"^\d{1,3}[.)] "#, options: .regularExpression) {
            _ = match
            return false
        }
        return nil
    }

    private static func content(afterListMarker line: String) -> String {
        if line.hasPrefix("- ") || line.hasPrefix("* ") || line.hasPrefix("+ ") {
            return String(line.dropFirst(2))
        }
        if let match = line.range(of: #"^\d{1,3}[.)] "#, options: .regularExpression) {
            return String(line[match.upperBound...])
        }
        return line
    }

    private static func lineIndented(_ line: String) -> Bool {
        line.hasPrefix("  ") || line.hasPrefix("\t")
    }
}
