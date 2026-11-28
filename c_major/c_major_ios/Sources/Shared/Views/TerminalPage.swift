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
    let onClose: (() -> Void)?

    @StateObject private var workspace: TerminalWorkspaceModel

    @Environment(\.skinPalette) private var palette

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        onClose: (() -> Void)? = nil
    ) {
        self.server = server
        self.credential = credential
        self.onClose = onClose
        _workspace = StateObject(
            wrappedValue: TerminalWorkspaceModel(server: server, credential: credential)
        )
    }

    var body: some View {
        VStack(spacing: 0) {
            if !isPad {
                Text("Terminal")
                    .font(.title3.weight(.semibold))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16)
                    .padding(.bottom, 2)
            }
            if !isPad, let tab = workspace.selectedTab {
                TerminalIdentityBar(tab: tab)
            }
            terminalTabs
            if let tab = workspace.selectedTab {
                TerminalSessionView(server: server, tab: tab)
                    .id(tab.id)
            } else {
                ContentUnavailableView {
                    Label("No terminal is open", systemImage: "terminal")
                } actions: {
                    CampusButton(
                        title: "Open terminal",
                        systemImage: "terminal",
                        style: .primary
                    ) {
                        workspace.openTerminal()
                    }
                }
            }
        }
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .task {
            workspace.openInitialTerminal()
        }
        .onDisappear {
            workspace.closeAll()
        }
    }

    private var terminalTabs: some View {
        HStack(spacing: 4) {
            Image(systemName: "terminal")
                .font(.caption.weight(.semibold))
            Text(server.displayName)
                .font(.caption.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
            ForEach(workspace.tabs) { tab in
                Button {
                    workspace.select(tab.id)
                } label: {
                    Text(tab.title)
                        .font(.caption.monospaced())
                        .padding(.horizontal, 10)
                        .frame(minHeight: TerminalControlLayout.minimumTouchSize)
                        .background(
                            workspace.selectedID == tab.id ? palette.color(.selectedBackground) : .clear,
                            in: Capsule()
                        )
                }
                .buttonStyle(.plain)
            }
            CampusIconButton(
                systemImage: "plus",
                accessibilityLabel: "Open another terminal",
                style: .quiet
            ) {
                workspace.openTerminal()
            }
            Spacer()
            if isPad, let tab = workspace.selectedTab {
                TerminalPIDLabel(tab: tab)
            }
            if let selectedID = workspace.selectedID {
                CampusIconButton(
                    systemImage: "xmark",
                    accessibilityLabel: onClose == nil
                        ? "Close the selected terminal" : "Close the terminal panel",
                    style: .quiet
                ) {
                    if let onClose {
                        onClose()
                    } else {
                        workspace.close(selectedID)
                    }
                }
            }
        }
        .padding(.horizontal, 12)
        .background(palette.color(.bgPanel))
    }

    private var isPad: Bool {
        UIDevice.current.userInterfaceIdiom == .pad
    }
}

private struct TerminalIdentityBar: View {
    @ObservedObject var tab: TerminalWorkspaceModel.Tab
    @Environment(\.skinPalette) private var palette

    init(tab: TerminalWorkspaceModel.Tab) {
        self.tab = tab
    }

    var body: some View {
        HStack(spacing: 10) {
            Text("local")
            Text("/")
            TerminalPIDLabel(tab: tab)
            Spacer()
        }
        .font(.caption2.monospaced())
        .foregroundStyle(palette.color(.textSecondary))
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
        .background(palette.color(.bgPanel))
    }
}

private struct TerminalPIDLabel: View {
    @ObservedObject var tab: TerminalWorkspaceModel.Tab
    @ObservedObject private var model: TerminalModel

    init(tab: TerminalWorkspaceModel.Tab) {
        self.tab = tab
        _model = ObservedObject(wrappedValue: tab.model)
    }

    var body: some View {
        Group {
            if case .live(let pid) = model.phase, let pid {
                Text("PTY \(pid)")
            } else {
                Text("PTY —")
            }
        }
        .font(.caption2.monospaced())
    }
}

/// Owns the terminal tabs for one visible terminal page. Each tab has its
/// own connection and output buffer, so opening a second shell does not
/// replace or disconnect the first one.
@MainActor
final class TerminalWorkspaceModel: ObservableObject {
    final class Tab: ObservableObject, Identifiable {
        let id: UUID
        let title: String
        let model: TerminalModel
        @Published var inputText = ""

        init(id: UUID, title: String, model: TerminalModel) {
            self.id = id
            self.title = title
            self.model = model
        }
    }

    @Published private(set) var tabs: [Tab] = []
    @Published private(set) var selectedID: UUID?

    private let server: ServerConnection
    private let credential: PodiumCredential
    private var nextNumber = 1

    init(server: ServerConnection, credential: PodiumCredential) {
        self.server = server
        self.credential = credential
    }

    var selectedTab: Tab? {
        tabs.first(where: { $0.id == selectedID })
    }

    func openInitialTerminal() {
        guard tabs.isEmpty else { return }
        openTerminal()
    }

    func openTerminal() {
        let model = TerminalModel(server: server, credential: credential)
        let tab = Tab(id: UUID(), title: "sh \(nextNumber)", model: model)
        nextNumber += 1
        tabs.append(tab)
        selectedID = tab.id
        model.open()
    }

    func select(_ id: UUID) {
        guard tabs.contains(where: { $0.id == id }) else { return }
        selectedID = id
    }

    func close(_ id: UUID) {
        guard let index = tabs.firstIndex(where: { $0.id == id }) else { return }
        tabs[index].model.close()
        tabs.remove(at: index)
        if selectedID == id {
            selectedID = tabs.indices.contains(index) ? tabs[index].id : tabs.last?.id
        }
    }

    func closeAll() {
        tabs.forEach { $0.model.close() }
        tabs.removeAll()
        selectedID = nil
    }
}

private struct TerminalSessionView: View {
    let server: ServerConnection
    @ObservedObject var tab: TerminalWorkspaceModel.Tab
    @ObservedObject private var model: TerminalModel

    @State private var sending = false
    @State private var controlEnabled = false
    @FocusState private var inputFocused: Bool

    @Environment(\.skinPalette) private var palette

    init(server: ServerConnection, tab: TerminalWorkspaceModel.Tab) {
        self.server = server
        _tab = ObservedObject(wrappedValue: tab)
        _model = ObservedObject(wrappedValue: tab.model)
    }

    var body: some View {
        VStack(spacing: 0) {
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
                TerminalOutputView(
                    attributed: displayedOutput,
                    revision: displayedRevision,
                    truncationOffset: model.truncationOffset,
                    onGridChange: { cols, rows in
                        model.resize(cols: cols, rows: rows)
                    }
                )
                .contentShape(Rectangle())
                .onTapGesture {
                    if isLive { inputFocused = true }
                }
                .overlay(alignment: .bottom) {
                    if !isLive {
                        reopenOverlay
                    } else if let error = model.sendError {
                        Label(error, systemImage: "exclamationmark.triangle")
                            .font(.caption)
                            .foregroundStyle(palette.color(.err))
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(10)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(palette.color(.bgPanel))
                    }
                }
                if isLive {
                    hiddenInput
                    if !isPad, !inputFocused {
                        terminalKeys
                    }
                }
            }
        }
    }

    private var isLive: Bool {
        if case .live = model.phase { return true }
        return false
    }

    private var isPad: Bool {
        UIDevice.current.userInterfaceIdiom == .pad
    }

    private var reopenOverlay: some View {
        VStack(alignment: .leading, spacing: 8) {
            if case .failed(let message) = model.phase {
                Label(message, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.err))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(10)
                    .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 12))
            }
            CampusButton(
                title: "Open new terminal",
                systemImage: "plus.square.on.square",
                style: .secondary
            ) {
                model.open()
            }
        }
        .padding(12)
    }

    private var hiddenInput: some View {
        TextField("Terminal command", text: $tab.inputText)
            .textFieldStyle(.plain)
            .font(.system(.footnote, design: .monospaced))
            .autocorrectionDisabled()
            .textInputAutocapitalization(.never)
            .focused($inputFocused)
            .submitLabel(.send)
            .onSubmit { submit() }
            .frame(height: 1)
            .opacity(0.01)
            .accessibilityLabel("Terminal command")
    }

    private var displayedOutput: NSAttributedString {
        let output = NSMutableAttributedString(attributedString: model.attributedOutput)
        guard isLive else { return output }
        let font = UIFont.monospacedSystemFont(ofSize: 12, weight: .regular)
        if !tab.inputText.isEmpty {
            output.append(NSAttributedString(
                string: tab.inputText,
                attributes: [.font: font, .foregroundColor: UIColor.label]
            ))
        }
        output.append(NSAttributedString(
            string: "▌",
            attributes: [.font: font, .foregroundColor: UIColor(palette.color(.accent))]
        ))
        return output
    }

    private var displayedRevision: Int {
        model.outputRevision &* 31 &+ tab.inputText.hashValue
    }

    private var terminalKeys: some View {
        HStack(spacing: 4) {
            keyButton("esc", text: "\u{1B}")
            keyButton("tab", text: "\t")
            Button {
                controlEnabled.toggle()
            } label: {
                Text("ctrl")
                    .font(.caption.monospaced())
                    .frame(maxWidth: .infinity, minHeight: TerminalControlLayout.minimumTouchSize)
                    .background(
                        controlEnabled ? palette.color(.selectedBackground) : .clear,
                        in: Capsule()
                    )
            }
            .buttonStyle(.plain)
            keyButton("`", text: "`")
            keyButton("↑", text: "\u{1B}[A")
            keyButton("↓", text: "\u{1B}[B")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(palette.color(.bgInset), in: RoundedRectangle(cornerRadius: 8))
        .padding(.horizontal, 12)
        .padding(.bottom, 8)
    }

    private func keyButton(_ label: String, text: String) -> some View {
        Button {
            let value = controlEnabled ? TerminalControlKey.encode(text) : text
            controlEnabled = false
            Task { _ = await model.send(value) }
        } label: {
            Text(label)
                .font(.caption.monospaced())
                .frame(maxWidth: .infinity, minHeight: TerminalControlLayout.minimumTouchSize)
        }
        .buttonStyle(.plain)
    }

    private func submit() {
        let text = tab.inputText
        guard !text.isEmpty, !sending else { return }
        sending = true
        Task {
            let delivered = await model.send("\(text)\n")
            sending = false
            guard delivered else { return }
            // Clear exactly what was sent. The field stays editable while
            // the send is in flight, so text typed meanwhile must survive
            // (review finding: an unconditional clear wipes it).
            tab.inputText = TerminalInput.remainingAfterSend(current: tab.inputText, sent: text)
        }
    }
}

enum TerminalControlLayout {
    static let minimumTouchSize: CGFloat = 44
}

enum TerminalControlKey {
    static func encode(_ text: String) -> String {
        guard let scalar = text.lowercased().unicodeScalars.first,
              scalar.value >= 97, scalar.value <= 122 else { return text }
        return String(UnicodeScalar(scalar.value - 96)!)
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
