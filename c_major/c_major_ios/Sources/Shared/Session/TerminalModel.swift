import Foundation

/// One terminal connection (api.md §16): a PTY on the server over
/// `WS /ws/terminal`, opened only while the user is on the terminal page.
/// Every connection is a brand-new shell — there is no resume; after the
/// connection ends (exit frame, drop or leaving the page) the user explicitly
/// opens a new terminal. The server name is shown prominently by the page so
/// a terminal aimed at the wrong server cannot go unnoticed (design §3.2).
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
    /// The accumulated output tail. Bytes are capped so a runaway command
    /// cannot grow memory without end; older output is dropped from the
    /// front (the server drops the oldest side of its buffer the same way).
    @Published private(set) var output: String = ""
    /// Total characters ever dropped from the front of `output`, counted in
    /// UTF-16 units to match `UITextView` offsets. The output view uses it to
    /// keep the reading position stable across a truncation: the content the
    /// reader was on shifts left by exactly this delta.
    @Published private(set) var truncationOffset: Int = 0
    /// Why the last typed command was not delivered; the input stays in the
    /// field so the user can retry (design: failures keep the action).
    @Published private(set) var sendError: String?

    /// Cap on retained output characters.
    static let maxOutputCharacters = 400_000

    private let server: ServerConnection
    private let credential: PodiumCredential
    /// Injectable transport for tests; production builds a
    /// `URLSessionWebSocketTransport` pointed at `/ws/terminal`.
    private var transport: (any WebSocketTransport)?
    private let transportFactory: @Sendable () -> any WebSocketTransport
    private var receiveTask: Task<Void, Never>?
    /// Test seam: lower in tests so truncation needs only a few characters.
    var outputLimit = maxOutputCharacters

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
        output = ""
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

    private func appendOutput(_ chunk: String) {
        output += chunk
        if output.count > outputLimit {
            let kept = String(output.suffix(outputLimit / 2))
            // Count what left the front in UTF-16 units — the same unit the
            // output view's character offsets use, so it can map the reading
            // position across the truncation.
            truncationOffset += (output as NSString).length - (kept as NSString).length
            output = kept
        }
    }
}
