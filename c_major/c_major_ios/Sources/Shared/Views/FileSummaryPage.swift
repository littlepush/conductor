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
        .onAppear {
            rows = FileSummary.sessionRows(from: state)
        }
    }

    private func rowView(_ row: FileSummary.Row) -> some View {
        Button {
            onOpenAbsolutePath(row.path, workdir)
        } label: {
            HStack(spacing: 8) {
                Image(systemName: FSImages.isImageFile(row.path) ? "photo" : "doc.text")
                    .foregroundStyle(palette.color(.textSecondary))
                VStack(alignment: .leading, spacing: 2) {
                    Text(FileTargets.basename(row.display))
                        .font(.subheadline)
                        .lineLimit(1)
                    Text(row.outsideRoot ? row.path : row.display)
                        .font(.caption2.monospaced())
                        .foregroundStyle(row.outsideRoot ? palette.color(.warn) : palette.color(.textSecondary))
                        .lineLimit(1)
                        .truncationMode(.head)
                }
                Spacer()
                countsView(row)
            }
        }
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
struct DiffTextView: View {
    let diffText: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        let lines = FileSummary.parseUnifiedDiff(FileSummary.coerceDiffText(diffText))
        ScrollView {
            if lines.isEmpty {
                Text("This edit carries no diff.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
                    .padding()
            } else {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(lines.indices, id: \.self) { index in
                        let line = lines[index]
                        Text(line.text)
                            .font(.system(.footnote, design: .monospaced))
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.vertical, 1)
                            .padding(.horizontal, 8)
                            .background(background(for: line.kind))
                            .foregroundStyle(foreground(for: line.kind))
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
            Group {
                if let rendered = try? AttributedString(
                    markdown: text,
                    options: AttributedString.MarkdownParsingOptions(
                        interpretedSyntax: .inlineOnlyPreservingWhitespace
                    )
                ) {
                    Text(rendered)
                } else {
                    Text(text)
                        .font(.system(.footnote, design: .monospaced))
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.enabled)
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
