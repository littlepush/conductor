import SwiftUI
import UIKit

/// The full-screen terminal page (design §3.2, web M2.12): the server name
/// sits right in the header, the output area keeps the last lines visible,
/// and the input line sends on return. Leaving the page closes the
/// connection — the server ends that shell — and the page offers a new
/// terminal after an exit or a drop, never a silent reconnect.
struct TerminalPage: View {
    let server: ServerConnection
    let credential: PodiumCredential

    @StateObject private var model: TerminalModel
    @State private var inputText = ""
    @State private var sending = false
    @FocusState private var inputFocused: Bool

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
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            case .failed(let message):
                terminalNotice(
                    title: "The terminal connection failed",
                    detail: message,
                    systemImage: "exclamationmark.triangle",
                    color: .red
                )
            case .ended(let code):
                terminalNotice(
                    title: "The shell exited (code \(code))",
                    detail: "Every connection is a new shell. Opening a new terminal starts a fresh one.",
                    systemImage: "terminal",
                    color: .orange
                )
            case .live:
                TerminalOutputView(
                    output: model.output,
                    truncationOffset: model.truncationOffset,
                    onGridChange: { cols, rows in
                        model.resize(cols: cols, rows: rows)
                    }
                )
                inputBar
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
                Text("PID \(pid)")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            Spacer()
        }
        .padding(.horizontal)
        .padding(.vertical, 8)
        .background(Color.secondary.opacity(0.08))
    }

    private func terminalNotice(title: String, detail: String, systemImage: String, color: Color) -> some View {
        VStack(spacing: 12) {
            Image(systemName: systemImage)
                .font(.largeTitle)
                .foregroundStyle(color)
            Text(title)
                .font(.headline)
            Text(detail)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            Button("Open a new terminal") {
                model.open()
            }
            .buttonStyle(.borderedProminent)
        }
        .padding()
        .frame(maxWidth: .infinity, maxHeight: .infinity)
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
                    .foregroundStyle(.red)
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
        .background(.bar)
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

/// The output surface: a monospaced text view that grows with the output
/// and keeps the reader pinned to the tail unless they scroll up — the same
/// reading rules as the timeline. Also reports the character grid the view
/// fits so the server-side PTY wraps its lines to match.
struct TerminalOutputView: UIViewRepresentable {
    let output: String
    /// UTF-16 units ever dropped from the front of `output` (the model's
    /// counter); drives the truncation-aware scroll correction.
    let truncationOffset: Int
    /// Called when the view's size-derived column/row count changes.
    let onGridChange: (Int, Int) -> Void

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.isEditable = false
        view.isSelectable = true
        view.font = UIFont.monospacedSystemFont(ofSize: 12, weight: .regular)
        view.backgroundColor = .clear
        view.textContainerInset = UIEdgeInsets(top: 8, left: 10, bottom: 8, right: 10)
        view.alwaysBounceVertical = true
        view.keyboardDismissMode = .interactive
        view.delegate = context.coordinator
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        let truncationDelta = truncationOffset - context.coordinator.lastTruncationOffset
        context.coordinator.lastTruncationOffset = truncationOffset
        context.coordinator.syncOutput(view: view, output: output, truncationDelta: truncationDelta)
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
        private var lastRenderedOutput: String?
        /// The truncation counter this coordinator last saw (UTF-16 units
        /// ever dropped from the front of the output).
        var lastTruncationOffset: Int = 0
        var lastGrid: (cols: Int, rows: Int)?

        func scrollViewDidScroll(_ scrollView: UIScrollView) {
            let maxOffset = scrollView.contentSize.height
                + scrollView.adjustedContentInset.top
                + scrollView.adjustedContentInset.bottom
                - scrollView.bounds.height
            following = scrollView.contentOffset.y >= maxOffset - 24
        }

        /// Replaces the text only when it changed, and only in a way that
        /// keeps the reading position stable:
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
        func syncOutput(view: UITextView, output: String, truncationDelta: Int) {
            let hadPrevious = lastRenderedOutput != nil
            guard output != lastRenderedOutput else { return }
            lastRenderedOutput = output
            if following || !hadPrevious || truncationDelta < 0 {
                view.text = output
                let tail = NSRange(location: max(0, (output as NSString).length - 1), length: 1)
                view.scrollRangeToVisible(tail)
            } else if truncationDelta > 0 {
                let firstVisible = Self.firstVisibleCharacterOffset(in: view)
                view.text = output
                let target = max(0, firstVisible - truncationDelta)
                view.scrollRangeToVisible(NSRange(location: target, length: 1))
            } else {
                let offset = view.contentOffset
                view.text = output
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
