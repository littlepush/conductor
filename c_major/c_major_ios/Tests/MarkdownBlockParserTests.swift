import XCTest
@testable import c_major_ios

/// Block parser coverage for the message markdown renderer (issue #314 P2).
final class MarkdownBlockParserTests: XCTestCase {
    func testHeadingsListsAndFencesBecomeSeparateBlocks() {
        let text = """
        # Title
        Intro paragraph with **bold**.

        - first
        - second

        1. one
        2. two

        ```
        let x = 1
        let y = 2
        ```

        > quoted line
        """
        let blocks = MarkdownBlockParser.parse(text)
        XCTAssertEqual(
            blocks.map(\.kind),
            [
                "heading", "paragraph", "list", "list", "code", "quote",
            ]
        )
    }

    func testPlainParagraphStaysOneBlock() {
        let blocks = MarkdownBlockParser.parse("just one line")
        XCTAssertEqual(blocks.map(\.kind), ["paragraph"])
    }

    func testFenceWithoutCloseConsumesRest() {
        let blocks = MarkdownBlockParser.parse("```\ncode tail")
        XCTAssertEqual(blocks.map(\.kind), ["code"])
        if case let .codeBlock(lines) = blocks[0] {
            XCTAssertEqual(lines, ["code tail"])
        } else {
            XCTFail("expected code block")
        }
    }
}

extension MarkdownBlock {
    var kind: String {
        switch self {
        case .heading: return "heading"
        case .paragraph: return "paragraph"
        case .codeLine: return "codeLine"
        case .codeBlock: return "code"
        case .listItems: return "list"
        case .quote: return "quote"
        }
    }
}
