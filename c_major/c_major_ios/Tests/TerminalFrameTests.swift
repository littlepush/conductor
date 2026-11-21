import XCTest
@testable import c_major_ios

/// The `/ws/terminal` frame protocol (api.md §16.1) and the terminal size
/// math.
final class TerminalFrameTests: XCTestCase {
    func testDecodeServerFrames() {
        XCTAssertEqual(
            TerminalFrame.decode(#"{"frame":"hello","version":"0.1.0","protocol":1,"pid":123}"#),
            .hello(pid: 123)
        )
        XCTAssertEqual(
            TerminalFrame.decode(#"{"frame":"output","data":"total 8\r\n"}"#),
            .output("total 8\r\n")
        )
        XCTAssertEqual(
            TerminalFrame.decode(#"{"frame":"exit","code":0}"#),
            .exit(code: 0)
        )
        // Signal deaths arrive as 128 + signal number (the shell convention).
        XCTAssertEqual(
            TerminalFrame.decode(#"{"frame":"exit","code":130}"#),
            .exit(code: 130)
        )
        XCTAssertEqual(TerminalFrame.decode(#"{"frame":"pong"}"#), .pong)
        XCTAssertEqual(
            TerminalFrame.decode(#"{"frame":"error","code":"protocol_error","message":"bad frame"}"#),
            .error(code: "protocol_error", message: "bad frame")
        )
    }

    func testDecodeRejectsGarbageAndUnknownFrames() {
        XCTAssertNil(TerminalFrame.decode("not json"))
        XCTAssertNil(TerminalFrame.decode(#"{"frame":"mystery"}"#))
        XCTAssertNil(TerminalFrame.decode(#"{"frame":"output"}"#)) // no data field
        XCTAssertNil(TerminalFrame.decode(#"{"frame":"exit"}"#)) // no code field
    }

    func testEncodeInput() {
        XCTAssertEqual(
            TerminalFrame.encodeInput("ls -la\n"),
            #"{"data":"ls -la\n","frame":"input"}"#
        )
        // An empty input is a documented no-op — nothing is sent.
        XCTAssertNil(TerminalFrame.encodeInput(""))
    }

    func testEncodeResizeClampsToProtocolRange() {
        XCTAssertEqual(
            TerminalFrame.encodeResize(cols: 120, rows: 40),
            #"{"cols":120,"frame":"resize","rows":40}"#
        )
        // Values outside 1–999 would draw a protocol error; clamped instead.
        XCTAssertTrue(TerminalFrame.encodeResize(cols: 0, rows: 10_000).contains(#""cols":1"#))
        XCTAssertTrue(TerminalFrame.encodeResize(cols: 5, rows: 10_000).contains(#""rows":999"#))
    }

    func testEncodePing() {
        XCTAssertEqual(TerminalFrame.encodePing(), #"{"frame":"ping"}"#)
    }

    // MARK: - Grid math

    func testGridClampsToBounds() {
        let font = UIFont.monospacedSystemFont(ofSize: 12, weight: .regular)
        let tiny = TerminalGrid.grid(for: CGSize(width: 1, height: 1), font: font)
        XCTAssertEqual(tiny.cols, 1)
        XCTAssertEqual(tiny.rows, 1)
        let huge = TerminalGrid.grid(for: CGSize(width: 100_000, height: 100_000), font: font)
        XCTAssertEqual(huge.cols, 999)
        XCTAssertEqual(huge.rows, 999)
        let normal = TerminalGrid.grid(for: CGSize(width: 390, height: 500), font: font)
        XCTAssertTrue(normal.cols > 10 && normal.cols < 200)
        XCTAssertTrue(normal.rows > 10 && normal.rows < 200)
    }
}
