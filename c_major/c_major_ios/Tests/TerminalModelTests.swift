import XCTest
@testable import c_major_ios

/// The terminal session contract (api.md §16): a delivered command clears
/// the error, and a failed send keeps the phase and explains itself so the
/// input stays retryable (review finding: the command must not be lost).
@MainActor
final class TerminalModelTests: XCTestCase {
    func testTerminalControlsUseTheMinimumTouchSize() {
        XCTAssertEqual(TerminalControlLayout.minimumTouchSize, 44)
        XCTAssertEqual(TerminalModel.defaultOutputColor, UIColor.label)
    }

    func testControlKeyEncodesLettersAndLeavesOtherKeysUnchanged() {
        XCTAssertEqual(TerminalControlKey.encode("c"), "\u{03}")
        XCTAssertEqual(TerminalControlKey.encode("Z"), "\u{1A}")
        XCTAssertEqual(TerminalControlKey.encode("\u{1B}[A"), "\u{1B}[A")
    }

    /// A transport whose send always fails — a connection dropping exactly
    /// at submit time. `receive` delivers one hello frame, then hangs until
    /// cancelled.
    private final class DroppingTransport: WebSocketTransport, @unchecked Sendable {
        private let lock = NSLock()
        private var helloDelivered = false

        func connect() {}
        func send(_ text: String) async throws {
            throw PodiumAPIError.transport("connection dropped")
        }
        func receive() async throws -> String {
            lock.lock()
            let first = !helloDelivered
            helloDelivered = true
            lock.unlock()
            if first {
                return #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":7}"#
            }
            try await Task.sleep(nanoseconds: 60_000_000_000)
            throw PodiumAPIError.timeout
        }
        func close() {}
    }

    private func waitForLive(_ model: TerminalModel) async {
        for _ in 0..<50 {
            if case .live = model.phase { return }
            try? await Task.sleep(nanoseconds: 20_000_000)
        }
    }

    func testDeliveredSendClearsErrorAndRecordsFrame() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":5}"#,
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        guard case .live(let pid) = model.phase else {
            return XCTFail("The model never reached live; phase is \(model.phase)")
        }
        XCTAssertEqual(pid, 5)

        let delivered = await model.send("ls\n")
        XCTAssertTrue(delivered)
        XCTAssertNil(model.sendError)
        XCTAssertEqual(transport.sent, [#"{"data":"ls\n","frame":"input"}"#])
        model.close()
    }

    func testFailedSendReturnsFalseKeepsLiveAndExplains() async throws {
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) {
            DroppingTransport()
        }
        model.open()
        await waitForLive(model)

        let delivered = await model.send("echo hi\n")
        XCTAssertFalse(delivered)
        XCTAssertNotNil(model.sendError)
        // The session stays usable for reading output; only the delivery
        // failed.
        guard case .live = model.phase else {
            return XCTFail("A failed send must not end the session")
        }
        // A fresh terminal clears the stale failure message.
        model.close()
        model.open()
        XCTAssertNil(model.sendError)
        model.close()
    }

    func testSendWithoutConnectionFailsWithoutThrowing() async {
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) {
            DroppingTransport()
        }
        let delivered = await model.send("ls\n")
        XCTAssertFalse(delivered)
        XCTAssertNotNil(model.sendError)
    }

    private func makeServer() -> ServerConnection {
        ServerConnection(
            id: UUID(), name: "lab", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
    }

    // MARK: - Output truncation counter

    private func outputFrame(_ text: String) -> String {
        // JSON strings cannot carry raw control bytes: escape them the way
        // a real encoder would (backslash first, then the control forms).
        let escaped = text
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\u{1B}", with: "\\u001b")
            .replacingOccurrences(of: "\r", with: "\\r")
            .replacingOccurrences(of: "\n", with: "\\n")
        return #"{"frame":"output","data":"\#(escaped)"}"#
    }

    func testTruncationCountsDroppedCharacters() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("abcdefghijklmnopqrst"), // 20 chars — at the limit
            outputFrame("uvwxyz"),               // pushes past the limit
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.outputLimit = 20
        model.open()
        await waitForLive(model)

        // Wait for both chunks to land (the receive loop hops between tasks).
        for _ in 0..<50 {
            if model.attributedOutput.length >= 10 { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        // Only the tail half stays ("qrstuvwxyz" of the 26-char alphabet);
        // the front drop (16 UTF-16 units) is counted so the output view can
        // keep the reading position stable.
        XCTAssertEqual(model.attributedOutput.string, "qrstuvwxyz")
        XCTAssertEqual(model.truncationOffset, 16)
        model.close()
    }

    func testOpenResetsTruncationCounter() async {
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) {
            DroppingTransport()
        }
        model.open()
        model.close()
        // Reopening: a fresh buffer is a reset, not a front-drop, so the
        // counter restarts (the view pins to the tail like a first render).
        model.open()
        XCTAssertEqual(model.truncationOffset, 0)
        XCTAssertEqual(model.attributedOutput.string, "")
        model.close()
    }

    // MARK: - ANSI styled output (design plate 27)

    func testANSIOutputDropsEscapeSequencesAndKeepsText() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("\u{1B}[31mred\u{1B}[0m plain"),
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        for _ in 0..<50 {
            if model.attributedOutput.length > 0 { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        // The visible text has no escape bytes left; the SGR range carries
        // the red attribute instead.
        XCTAssertEqual(model.attributedOutput.string, "red plain")
        let red = NSRange(location: 0, length: 3)
        let attribute = model.attributedOutput.attribute(
            .foregroundColor, at: red.location, effectiveRange: nil
        ) as? UIColor
        XCTAssertEqual(attribute, ANSIAttributed.color(.standard(1)))
        model.close()
    }

    func testCarriageReturnRewritesTheCurrentLine() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("downloading 10%"),
            outputFrame("\rdownloading 55%"),
            outputFrame("\ndone\n"),
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        for _ in 0..<50 {
            if model.attributedOutput.string.contains("done") { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        // Each \r rewrote the progress line; only the newest value stays.
        XCTAssertEqual(model.attributedOutput.string, "downloading 55%\ndone\n")
        model.close()
    }

    func testCarriageReturnStateSurvivesFrameBoundaries() async throws {
        // The review's split frames: the \r lands at the end of one frame,
        // the replacement text and the \n arrive in the next ones. The
        // rewrite must still replace the line (review finding: per-frame
        // state left stale progress output behind).
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("progress 10%\r"),
            outputFrame("progress 42%\r"),
            outputFrame("progress 90%\n"),
            outputFrame("done\n"),
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        for _ in 0..<50 {
            if model.attributedOutput.string.contains("done") { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertEqual(model.attributedOutput.string, "progress 90%\ndone\n")
        model.close()
    }

    func testSplitCarriageReturnLineFeedIsOneBreak() async throws {
        // "abc\r" in one frame, "\n" in the next: the pair is a line break,
        // not a rewrite — the line content survives.
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("abc\r"),
            outputFrame("\nnext\n"),
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        for _ in 0..<50 {
            if model.attributedOutput.string.contains("next") { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertEqual(model.attributedOutput.string, "abc\nnext\n")
        model.close()
    }

    func testTextAfterCarriageReturnShowsWithoutWaitingForTheNextBreak() async throws {
        // The stream pauses (or ends) right after "\rX": the chunk's text
        // must already be visible — nothing is held hostage by a missing
        // control character (review finding: a paused progress line stayed
        // stale until the next \r or \n arrived).
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("progress 10%\r"),
            outputFrame("progress 42%"),
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        for _ in 0..<50 {
            if model.attributedOutput.string.contains("42%") { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        XCTAssertEqual(model.attributedOutput.string, "progress 42%")
        model.close()
    }

    func testExitFrameAppendsTheInlineNotice() async throws {
        let transport = ScriptedWebSocketTransport(incoming: [
            #"{"frame":"hello","version":"0.1.0","protocol":1,"pid":3}"#,
            outputFrame("work\n"),
            #"{"frame":"exit","code":0}"#,
        ])
        let model = TerminalModel(server: makeServer(), credential: PodiumCredential(authKind: .none)) { transport }
        model.open()
        await waitForLive(model)
        for _ in 0..<50 {
            if case .ended = model.phase { break }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
        // The exit line is part of the kept output (design plate 28).
        XCTAssertTrue(model.attributedOutput.string.contains("[process exited with code 0]"))
        model.close()
    }
}

/// The input rule after a delivered command: only the sent part goes.
final class TerminalInputTests: XCTestCase {
    func testClearsExactlyTheSentText() {
        XCTAssertEqual(TerminalInput.remainingAfterSend(current: "ls -la", sent: "ls -la"), "")
    }

    func testKeepsTextTypedWhileSending() {
        // The user appended the next command while the send was in flight.
        XCTAssertEqual(
            TerminalInput.remainingAfterSend(current: "ls -la\ntail -f log", sent: "ls -la"),
            "\ntail -f log"
        )
    }

    func testLeavesARewrittenFieldUntouched() {
        // The user rewrote the field mid-send; the delivered command is no
        // longer its prefix, so nothing is removed.
        XCTAssertEqual(
            TerminalInput.remainingAfterSend(current: "git status", sent: "ls -la"),
            "git status"
        )
    }
}
