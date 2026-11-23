import Foundation
import UIKit

/// One terminal connection (api.md §16): a PTY on the server over
/// `WS /ws/terminal`, opened only while the user is on the terminal page.
/// Every connection is a brand-new shell — there is no resume; after the
/// connection ends (exit frame, drop or leaving the page) the user explicitly
/// opens a new terminal. The server name is shown prominently by the page so
/// a terminal aimed at the wrong server cannot go unnoticed (design §3.2).
///
/// Output renders through the ANSI pipeline (design plate 27): SGR
/// sequences become text attributes, other escape sequences are stripped,
/// and carriage returns rewrite the current line the way a terminal does.
@MainActor
final class TerminalModel: ObservableObject {
    enum Phase: Equatable {
        case connecting
        /// Connected; `pid` is the PTY process id when the hello frame
        /// carried one.
        case live(pid: Int?)
        /// The shell exited (code follows the shell convention: normal exit
        /// or 128 + signal number).
        case ended(code: Int)
        /// The connection failed before or during the session; a new
        /// terminal is the way back.
        case failed(String)
    }

    @Published private(set) var phase: Phase = .connecting
    /// The accumulated output tail, styled (SGR attributes applied). Bytes
    /// are capped so a runaway command cannot grow memory without end;
    /// older output is dropped from the front.
    @Published private(set) var attributedOutput = NSAttributedString()
    /// Total characters ever dropped from the front of `attributedOutput`,
    /// counted in UTF-16 units to match `UITextView` offsets. The output
    /// view uses it to keep the reading position stable across a
    /// truncation: the content the reader was on shifts left by exactly
    /// this delta.
    @Published private(set) var truncationOffset: Int = 0
    /// Bumped on every output change; the view re-renders on it (an
    /// attributed-string equality check would be expensive per frame).
    @Published private(set) var outputRevision = 0
    /// Why the last typed command was not delivered; the input stays in the
    /// field so the user can retry (design: failures keep the action).
    @Published private(set) var sendError: String?

    /// Cap on retained output characters.
    static let maxOutputCharacters = 400_000
    /// The exit notice line's look (design plate 28): yellow, inline.
    static let exitLineColor = UIColor.systemYellow

    private let server: ServerConnection
    private let credential: PodiumCredential
    /// Injectable transport for tests; production builds a
    /// `URLSessionWebSocketTransport` pointed at `/ws/terminal`.
    private var transport: (any WebSocketTransport)?
    private let transportFactory: @Sendable () -> any WebSocketTransport
    private var receiveTask: Task<Void, Never>?
    /// Test seam: lower in tests so truncation needs only a few characters.
    var outputLimit = maxOutputCharacters
    /// The font the attributed runs carry (the text view renders it).
    let outputFont = UIFont.monospacedSystemFont(ofSize: 12, weight: .regular)
    private var parser = ANSIParser()

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        transportFactory: @escaping @Sendable () -> any WebSocketTransport
    ) {
        self.server = server
        self.credential = credential
        self.transportFactory = transportFactory
    }

    /// Production wiring: a fresh transport per connection (each one is a
    /// new PTY, api.md §16.2).
    convenience init(server: ServerConnection, credential: PodiumCredential) {
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let auth = credential
        self.init(server: server, credential: credential, transportFactory: {
            URLSessionWebSocketTransport(baseURL: base, auth: auth, timeout: 30, path: "/ws/terminal")
        })
    }

    deinit {
        receiveTask?.cancel()
        transport?.close()
    }

    /// Opens a new terminal, closing any previous connection first (the
    /// server ends that shell; nothing carries over).
    func open() {
        close()
        attributedOutput = NSAttributedString()
        parser = ANSIParser()
        pendingLine = ""
        rewriteMark = nil
        // A fresh buffer is a reset, not a front-drop: the counter restarts
        // so the view treats the next output as a new terminal (pin to tail).
        truncationOffset = 0
        sendError = nil
        phase = .connecting
        let transport = transportFactory()
        self.transport = transport
        transport.connect()
        receiveTask = Task { [weak self] in
            await self?.receiveLoop()
        }
    }

    /// Leaves the terminal: the connection closes and the server ends the
    /// shell (design: no implied background session). Called before opening
    /// a replacement connection and when the page goes away.
    func close() {
        receiveTask?.cancel()
        receiveTask = nil
        transport?.close()
        transport = nil
    }

    /// Sends typed input to the shell. Returns false when the input was
    /// not delivered — the caller keeps it in the field for a retry and
    /// shows `sendError` (a dropped connection at the moment of submit must
    /// not silently lose the command).
    @discardableResult
    func send(_ text: String) async -> Bool {
        guard case .live = phase, let transport else {
            sendError = "The terminal is not connected."
            return false
        }
        guard let encoded = TerminalFrame.encodeInput(text) else {
            return true // empty input is a documented no-op; nothing to lose
        }
        do {
            try await transport.send(encoded)
            sendError = nil
            return true
        } catch {
            sendError = (error as? LocalizedError)?.errorDescription
                ?? "The command was not delivered."
            return false
        }
    }

    /// Reports the view size so the server-side PTY matches (§16.1 resize).
    func resize(cols: Int, rows: Int) {
        guard case .live = phase, let transport else { return }
        let encoded = TerminalFrame.encodeResize(cols: cols, rows: rows)
        Task {
            try? await transport.send(encoded)
        }
    }

    /// The receive loop: decode frames until the connection drops, the task
    /// is cancelled or the shell exits. Failures land in `phase` with the
    /// accumulated output kept visible.
    private func receiveLoop() async {
        guard let transport else { return }
        while !Task.isCancelled {
            let text: String
            do {
                text = try await transport.receive()
            } catch {
                if Task.isCancelled { return }
                if case .ended = phase { return }
                phase = .failed(
                    (error as? LocalizedError)?.errorDescription ?? "The terminal connection was lost."
                )
                return
            }
            switch TerminalFrame.decode(text) {
            case .hello(let pid):
                phase = .live(pid: pid)
            case .output(let chunk):
                appendOutput(chunk)
            case .exit(let code):
                appendExitNotice(code: code)
                transport.close()
                phase = .ended(code: code)
                return
            case .error(let code, let message):
                phase = .failed("\(message) (\(code))")
                return
            case .pong, nil:
                continue
            }
        }
    }

    // MARK: - Output pipeline

    /// Text received since the last committed point.
    private var pendingLine = ""
    /// The start of the line an open carriage return is rewriting: text
    /// committed after it replaces the line from here. Nil = no carriage
    /// return is open.
    private var rewriteMark: Int?

    /// Appends one output chunk: carriage returns rewrite the current line
    /// (progress bars), `\r\n` collapses to one line break, SGR sequences
    /// style the text, and every other escape sequence is stripped.
    ///
    /// The carriage-return state lives here, not per chunk: a frame can end
    /// right after `\r`, and the following frame decides what happens — a
    /// `\n` turns the pair into one line break, any other text rewrites the
    /// line. Every chunk commits its text when it ends, so a stream that
    /// pauses (or ends) right after a `\r` still shows what arrived —
    /// nothing is held hostage by a missing control character (review
    /// finding: held text could stay invisible until the next `\r`/`\n`).
    private func appendOutput(_ rawChunk: String) {
        for scalar in rawChunk.unicodeScalars {
            switch scalar {
            case "\r":
                commitPendingLine(newline: false)
                // The earliest open mark wins: consecutive returns keep the
                // rewrite anchored at the same line start.
                rewriteMark = min(rewriteMark ?? Int.max, startOfCurrentLine)
            case "\n":
                commitPendingLine(newline: true)
            default:
                pendingLine.unicodeScalars.append(scalar)
            }
        }
        commitPendingLine(newline: false)
    }

    /// The start index of the line the write cursor is on (after the last
    /// line break; the buffer start when there is none).
    private var startOfCurrentLine: Int {
        let text = attributedOutput.string as NSString
        let lineStart = text.range(of: "\n", options: .backwards).location
        return lineStart == NSNotFound ? 0 : lineStart + 1
    }

    /// Commits the held text. An open rewrite resolves in one of three
    /// ways: replacement text arrived (truncate the replaced line, then
    /// append), a `\n` closed a bare `\r\n` pair (the line survives), or
    /// the chunk ended right after `\r` (the mark stays open — the next
    /// frame decides, and the line start is still where it was).
    private func commitPendingLine(newline: Bool) {
        if let mark = rewriteMark {
            if !pendingLine.isEmpty {
                truncateFrom(mark)
                rewriteMark = nil
            } else if newline {
                rewriteMark = nil
            }
        }
        if !pendingLine.isEmpty || newline {
            var chunk = pendingLine
            if newline {
                chunk.unicodeScalars.append("\n")
            }
            appendRuns(parser.feed(chunk))
        }
        pendingLine = ""
    }

    /// The exit notice, inline and yellow (design plate 28). Commits any
    /// held text first, so the notice always lands after it.
    private func appendExitNotice(code: Int) {
        commitPendingLine(newline: false)
        let notice = NSAttributedString(
            string: "\n[process exited with code \(code)]\n",
            attributes: [.font: outputFont, .foregroundColor: Self.exitLineColor]
        )
        let mutable = NSMutableAttributedString(attributedString: attributedOutput)
        mutable.append(notice)
        attributedOutput = capOutput(mutable)
        outputRevision += 1
    }

    /// Drops everything after `mark` (the replaced line's content). Front
    /// truncation is unaffected — the counter only tracks what leaves the
    /// start of the buffer.
    private func truncateFrom(_ mark: Int) {
        let length = attributedOutput.length - mark
        guard length > 0 else { return }
        let mutable = NSMutableAttributedString(attributedString: attributedOutput)
        mutable.deleteCharacters(in: NSRange(location: mark, length: length))
        attributedOutput = mutable
        outputRevision += 1
    }

    private func appendRuns(_ runs: [ANSITextRun]) {
        guard !runs.isEmpty else { return }
        let mutable = NSMutableAttributedString(attributedString: attributedOutput)
        for run in runs {
            mutable.append(ANSIAttributed.attributed(
                run: run, font: outputFont, defaultColor: Self.defaultOutputColor
            ))
        }
        attributedOutput = capOutput(mutable)
        outputRevision += 1
    }

    /// Drops the oldest half when the buffer exceeds the cap; the dropped
    /// UTF-16 count moves the reading-position offset, and an open rewrite
    /// mark slides with the buffer.
    private func capOutput(_ input: NSMutableAttributedString) -> NSAttributedString {
        guard input.length > outputLimit else { return input }
        let drop = input.length - outputLimit / 2
        input.deleteCharacters(in: NSRange(location: 0, length: drop))
        truncationOffset += drop
        if let mark = rewriteMark {
            rewriteMark = max(0, mark - drop)
        }
        return input
    }

    static let defaultOutputColor = UIColor(white: 0.82, alpha: 1)
}
