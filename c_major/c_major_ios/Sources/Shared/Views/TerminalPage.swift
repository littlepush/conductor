import SwiftUI
import UIKit

/// The full-screen terminal page (design §3.2, plates 27/28): the server
/// name sits right in the header, the output area keeps the last lines
/// visible with their ANSI colors, and the input line sends on return.
/// Leaving the page closes the connection — the server ends that shell —
/// and an exited or dropped session keeps its output on screen with the
/// "Open new terminal" action, never a silent reconnect.
struct TerminalPage: View {
    let server: ServerConnection
    let credential: PodiumCredential

    @StateObject private var model: TerminalModel
    @State private var inputText = ""
    @State private var sending = false
    @FocusState private var inputFocused: Bool

    @Environment(\.skinPalette) private var palette

    init(server: ServerConnection, credential: PodiumCredential) {
        self.server = server
        self.credential = credential
        _model = StateObject(wrappedValue: TerminalModel(server: server, credential: credential))
    }

    var body: some View {
        VStack(spacing: 0) {
            serverBar
            switch model.phase {
            case .connecting:
                VStack(spacing: 10) {
                    ProgressView()
                    Text("Connecting to \(server.displayName)")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            case .failed, .ended, .live:
                // Everything but the handshake keeps the output on screen:
                // an exit line explains a clean end (design plate 28), a
                // failure keeps its explanation above the reopen action —
                // what was shown is never hidden (design §3: failures keep
                // displayed content), and reopening always starts a fresh
                // PTY.
                TerminalOutputView(
                    attributed: model.attributedOutput,
                    revision: model.outputRevision,
                    truncationOffset: model.truncationOffset,
                    onGridChange: { cols, rows in
                        model.resize(cols: cols, rows: rows)
                    }
                )
                .overlay(alignment: .bottom) {
                    if !isLive {
                        reopenOverlay
                    }
                }
                if isLive {
                    inputBar
                }
            }
        }
        .navigationTitle("Terminal")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .task {
            model.open()
        }
        .onDisappear {
            model.close()
        }
    }

    private var isLive: Bool {
        if case .live = model.phase { return true }
        return false
    }

    /// The exited/dropped session's way back (design: every connection is a
    /// new terminal — reopening starts a fresh one), with the failure
    /// explanation kept visible above it.
    private var reopenOverlay: some View {
        VStack(alignment: .leading, spacing: 8) {
            if case .failed(let message) = model.phase {
                Label(message, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.err))
                    .lineLimit(3)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 12))
            }
            Button {
                model.open()
            } label: {
                Label("Open new terminal", systemImage: "plus.square.on.square")
                    .font(.footnote.weight(.medium))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(.thinMaterial, in: Capsule())
            }
            .accessibilityLabel("Open a new terminal")
        }
        .padding(.leading, 12)
        .padding(.trailing, 12)
        .padding(.bottom, 12)
    }

    /// The server identity stays visible for the whole session — the design
    /// requires that terminal operations visibly act on the selected server.
    private var serverBar: some View {
        HStack(spacing: 8) {
            Image(systemName: "terminal")
                .font(.footnote.weight(.semibold))
            Text(server.displayName)
                .font(.subheadline.weight(.semibold))
                .lineLimit(1)
            if case .live(let pid) = model.phase, let pid {
                Text("PTY \(pid)")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(palette.color(.textSecondary))
            }
            Spacer()
        }
        .padding(.horizontal)
        .padding(.vertical, 8)
        .background(palette.color(.bgPanel))
    }

    /// The input line: text field plus send; return sends, so multi-line
    /// input rides through paste. A failed delivery keeps the text in the
    /// field and explains the failure right above it — the command is
    /// retryable (review finding: a send dropped at submit time must not
    /// silently lose the input).
    private var inputBar: some View {
        VStack(spacing: 6) {
            if let error = model.sendError {
                Label(error, systemImage: "exclamationmark.triangle")
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
                    .lineLimit(2)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack(spacing: 8) {
                TextField("Command", text: $inputText)
                    .textFieldStyle(.plain)
                    .font(.system(.footnote, design: .monospaced))
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                    .focused($inputFocused)
                    .submitLabel(.send)
                    .onSubmit {
                        submit()
                    }
                Button {
                    submit()
                } label: {
                    Image(systemName: "return")
                }
                .disabled(inputText.isEmpty || sending)
                .accessibilityLabel("Send the command")
            }
        }
        .padding(.horizontal)
        .padding(.vertical, 10)
        .background(palette.color(.bgPanel))
    }

    private func submit() {
        let text = inputText
        guard !text.isEmpty, !sending else { return }
        sending = true
        Task {
            let delivered = await model.send("\(text)\n")
            sending = false
            guard delivered else { return }
            // Clear exactly what was sent. The field stays editable while
            // the send is in flight, so text typed meanwhile must survive
            // (review finding: an unconditional clear wipes it).
            inputText = TerminalInput.remainingAfterSend(current: inputText, sent: text)
        }
    }
}

/// What stays in the input field after a command was delivered: only the
/// sent part goes — text typed while the send was in flight survives, and a
/// field the user rewrote mid-send is left untouched (they decide).
enum TerminalInput {
    static func remainingAfterSend(current: String, sent: String) -> String {
        if current == sent {
            return ""
        }
        if current.hasPrefix(sent) {
            return String(current.dropFirst(sent.count))
        }
        return current
    }
}

/// The output surface: a dark monospaced text view showing the styled
/// buffer (SGR attributes render as real colors) that grows with the
/// output and keeps the reader pinned to the tail unless they scroll up —
/// the same reading rules as the timeline. Also reports the character grid
/// the view fits so the server-side PTY wraps its lines to match.
struct TerminalOutputView: UIViewRepresentable {
    /// The styled output buffer (the model owns it).
    let attributed: NSAttributedString
    /// Bumped on every output change; the view re-renders on it.
    let revision: Int
    /// UTF-16 units ever dropped from the front of the buffer (the model's
    /// counter); drives the truncation-aware scroll correction.
    let truncationOffset: Int
    /// Called when the view's size-derived column/row count changes.
    let onGridChange: (Int, Int) -> Void

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.isEditable = false
        view.isSelectable = true
        view.backgroundColor = UIColor(context.environment.skinPalette.color(.bgInset))
        view.textContainerInset = UIEdgeInsets(top: 8, left: 10, bottom: 8, right: 10)
        view.alwaysBounceVertical = true
        view.keyboardDismissMode = .interactive
        view.delegate = context.coordinator
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        // Follow the active skin's inset fill across appearance switches.
        view.backgroundColor = UIColor(context.environment.skinPalette.color(.bgInset))
        let truncationDelta = truncationOffset - context.coordinator.lastTruncationOffset
        context.coordinator.lastTruncationOffset = truncationOffset
        context.coordinator.syncOutput(
            view: view, attributed: attributed, revision: revision, truncationDelta: truncationDelta
        )
        let grid = TerminalGrid.grid(for: view.bounds.size, font: view.font)
        if let last = context.coordinator.lastGrid, last == grid { return }
        context.coordinator.lastGrid = grid
        onGridChange(grid.cols, grid.rows)
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    final class Coordinator: NSObject, UITextViewDelegate {
        /// True while the reader sits on the tail; scrolling up stops the
        /// pinning until they come back to the bottom.
        private var following = true
        /// The output revision this coordinator last rendered.
        private var lastRevision = -1
        /// The truncation counter this coordinator last saw (UTF-16 units
        /// ever dropped from the front of the buffer).
        var lastTruncationOffset: Int = 0
        var lastGrid: (cols: Int, rows: Int)?

        func scrollViewDidScroll(_ scrollView: UIScrollView) {
            let maxOffset = scrollView.contentSize.height
                + scrollView.adjustedContentInset.top
                + scrollView.adjustedContentInset.bottom
                - scrollView.bounds.height
            following = scrollView.contentOffset.y >= maxOffset - 24
        }

        /// Replaces the text only when the revision moved, and only in a
        /// way that keeps the reading position stable:
        /// - at the tail: replace, then pin the visible range to the end;
        /// - reading above, plain append: capture the content offset,
        ///   replace, restore it (new output only appends, so earlier
        ///   content stays in place);
        /// - reading above, front truncated: the restored pixel offset would
        ///   now point at different text, so instead keep the first visible
        ///   character in view — the same content shifts left by the
        ///   truncation delta.
        /// A negative delta means the buffer was reset (fresh terminal):
        /// pin to the tail like a first render.
        func syncOutput(
            view: UITextView, attributed: NSAttributedString, revision: Int, truncationDelta: Int
        ) {
            guard revision != lastRevision else { return }
            let hadPrevious = lastRevision >= 0
            lastRevision = revision
            if following || !hadPrevious || truncationDelta < 0 {
                view.attributedText = attributed
                let tail = NSRange(location: max(0, attributed.length - 1), length: 1)
                view.scrollRangeToVisible(tail)
            } else if truncationDelta > 0 {
                let firstVisible = Self.firstVisibleCharacterOffset(in: view)
                view.attributedText = attributed
                let target = max(0, firstVisible - truncationDelta)
                view.scrollRangeToVisible(NSRange(location: target, length: 1))
            } else {
                let offset = view.contentOffset
                view.attributedText = attributed
                view.contentOffset = offset
            }
        }

        /// The character offset (UTF-16 units) of the first visible line.
        private static func firstVisibleCharacterOffset(in view: UITextView) -> Int {
            let point = CGPoint(
                x: view.textContainerInset.left + 1,
                y: view.textContainerInset.top + 1
            )
            guard let position = view.closestPosition(to: point) else { return 0 }
            return view.offset(from: view.beginningOfDocument, to: position)
        }
    }
}

/// Terminal size math: how many columns and rows of the monospaced terminal
/// font fit a view, clamped to the protocol's 1–999 range (api.md §16.1).
enum TerminalGrid {
    static func grid(for size: CGSize, font: UIFont?) -> (cols: Int, rows: Int) {
        let resolvedFont = font ?? UIFont.monospacedSystemFont(ofSize: 12, weight: .regular)
        let charWidth = ("0" as NSString).size(withAttributes: [.font: resolvedFont]).width
        let lineHeight = resolvedFont.lineHeight
        let cols = charWidth > 0 ? Int(size.width / charWidth) : 80
        let rows = lineHeight > 0 ? Int(size.height / lineHeight) : 24
        return (max(1, min(cols, 999)), max(1, min(rows, 999)))
    }
}
