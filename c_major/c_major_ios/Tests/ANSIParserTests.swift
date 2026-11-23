import XCTest
@testable import c_major_ios

/// The ANSI pipeline (design §3.2, plate 27): SGR sequences style the text
/// that follows, every other escape sequence and C0 control is stripped,
/// chunked feeds carry the style across boundaries, and the extended color
/// forms resolve. Pure parser tests — the model applies the results.
final class ANSIParserTests: XCTestCase {
    private func runs(_ text: String) -> [ANSITextRun] {
        var parser = ANSIParser()
        return parser.feed(text) + parser.flush()
    }

    // MARK: - SGR styling

    func testPlainTextStaysOnePlainRun() {
        XCTAssertEqual(runs("hello"), [ANSITextRun(text: "hello", style: .plain)])
    }

    func testSGRColorsTheFollowingText() throws {
        let styled = runs("\u{1B}[32mgreen\u{1B}[0m plain")
        XCTAssertEqual(styled.count, 2)
        XCTAssertEqual(styled[0].text, "green")
        XCTAssertEqual(styled[0].style.foreground, .standard(2))
        XCTAssertEqual(styled[1].text, " plain")
        XCTAssertEqual(styled[1].style, .plain)
    }

    func testBoldAndUnderlineCarryIntoTheRun() {
        let styled = runs("\u{1B}[1;4mhead")
        XCTAssertEqual(styled.count, 1)
        XCTAssertTrue(styled[0].style.bold)
        XCTAssertTrue(styled[0].style.underline)
    }

    func testBrightColorsAnd256PaletteAndTruecolorResolve() {
        XCTAssertEqual(runs("\u{1B}[91m!")[0].style.foreground, .standard(9))
        XCTAssertEqual(runs("\u{1B}[38;5;196m!")[0].style.foreground, .palette(196))
        XCTAssertEqual(runs("\u{1B}[48;2;12;34;56m!")[0].style.background, .rgb(12, 34, 56))
        // The colon spelling of truecolor behaves the same.
        XCTAssertEqual(runs("\u{1B}[38:2:1:2:3m!")[0].style.foreground, .rgb(1, 2, 3))
    }

    func testEmptySGRResets() {
        let styled = runs("\u{1B}[31mred\u{1B}[m plain")
        XCTAssertEqual(styled[1].style, .plain)
    }

    // MARK: - Stripping

    func testCursorAndOSCSequencesVanish() {
        XCTAssertEqual(runs("a\u{1B}[2Kb\u{1B}]0;title\u{1B}\\c").map(\.text).joined(), "abc")
    }

    func testOSCBelFormVanishes() {
        XCTAssertEqual(runs("a\u{1B}]0;title\u{07}b").map(\.text).joined(), "ab")
    }

    func testCharsetAndOtherEscapesVanish() {
        XCTAssertEqual(runs("a\u{1B}(Bb\u{1B}=c").map(\.text).joined(), "abc")
    }

    func testOtherC0ControlsAreDroppedButNewlineStays() {
        XCTAssertEqual(runs("a\u{07}b\u{08}c\nd").map(\.text).joined(), "abc\nd")
    }

    // MARK: - Chunked feeding

    func testStyleCarriesAcrossFeedBoundaries() {
        var parser = ANSIParser()
        let first = parser.feed("ok \u{1B}[31m")
        XCTAssertEqual(first.map(\.text).joined(), "ok ")
        let second = parser.feed("red")
        XCTAssertEqual(second, [ANSITextRun(text: "red", style: ANSISTyle(foreground: .standard(1)))])
    }

    func testSplitEscapeSequenceStillApplies() {
        // The chunk boundary cuts inside the SGR sequence (\e[33m = yellow).
        var parser = ANSIParser()
        _ = parser.feed("a\u{1B}[3")
        let rest = parser.feed("3mb")
        XCTAssertEqual(rest.map(\.text).joined(), "b")
        XCTAssertEqual(rest[0].style.foreground, .standard(3))
    }

    func testCurrentStyleSurvivesAnUnfinishedSequence() {
        var parser = ANSIParser()
        _ = parser.feed("\u{1B}[32m")
        XCTAssertEqual(parser.currentStyle.foreground, .standard(2))
    }

    // MARK: - Attribute mapping

    func testReverseVideoSwapsColors() throws {
        let style = ANSISTyle(foreground: .standard(1), reverse: true)
        let attributed = ANSIAttributed.attributed(
            run: ANSITextRun(text: "x", style: style),
            font: UIFont.monospacedSystemFont(ofSize: 12, weight: .regular),
            defaultColor: .white
        )
        let foreground = attributed.attribute(.foregroundColor, at: 0, effectiveRange: nil) as? UIColor
        let background = attributed.attribute(.backgroundColor, at: 0, effectiveRange: nil) as? UIColor
        // No explicit background: the surface color becomes the foreground.
        XCTAssertEqual(foreground, ANSIAttributed.defaultSurface)
        XCTAssertEqual(background, ANSIAttributed.color(.standard(1)))
    }

    func testPaletteColorsResolveInsideTheCubeAndGrayscale() {
        XCTAssertEqual(ANSIAttributed.color(.palette(0)), ANSIAttributed.color(.standard(0)))
        // The cube corner and the middle of the grayscale ramp produce
        // distinct grays; both stay within the printable range.
        let cube = ANSIAttributed.color(.palette(231))
        let gray = ANSIAttributed.color(.palette(244))
        var white: CGFloat = 0
        var grayLevel: CGFloat = 0
        cube.getWhite(&white, alpha: nil)
        gray.getWhite(&grayLevel, alpha: nil)
        XCTAssertGreaterThan(white, 0.9)
        XCTAssertGreaterThan(grayLevel, 0.2)
        XCTAssertLessThan(grayLevel, white)
    }
}
