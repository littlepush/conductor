import XCTest
@testable import c_major_ios

/// Tests for the single address-rule implementation (design §3.1).
final class BaseURLNormalizerTests: XCTestCase {
    func assertNormalized(_ input: String, _ expected: String,
                          file: StaticString = #filePath, line: UInt = #line) {
        let result = try? BaseURLNormalizer.normalize(input)
        XCTAssertEqual(result, expected, "input \(input)", file: file, line: line)
    }

    func assertRejected(_ input: String, containing keyword: String? = nil,
                        file: StaticString = #filePath, line: UInt = #line) {
        do {
            let result = try BaseURLNormalizer.normalize(input)
            XCTFail("expected rejection of \(input), got \(result)", file: file, line: line)
        } catch let error as BaseURLNormalizer.InvalidAddressError {
            guard let keyword else { return }
            XCTAssertTrue(
                error.reason.lowercased().contains(keyword.lowercased()),
                "expected the reason for \(input) to mention \(keyword), got: \(error.reason)",
                file: file, line: line
            )
        } catch {
            XCTFail("unexpected error type: \(error)", file: file, line: line)
        }
    }

    func testAcceptsPlainHosts() {
        assertNormalized("http://192.168.1.5:4099", "http://192.168.1.5:4099")
        assertNormalized("https://podium.example.com", "https://podium.example.com")
        assertNormalized("http://localhost", "http://localhost")
        assertNormalized("http://127.0.0.1:4099", "http://127.0.0.1:4099")
    }

    func testAcceptsIPv6InBrackets() {
        assertNormalized("http://[::1]:4099", "http://[::1]:4099")
        assertNormalized("http://[2001:db8::1]:4099/", "http://[2001:db8::1]:4099")
    }

    func testTrimsWhitespaceAndTrailingSlashes() {
        assertNormalized("  http://host:4099  ", "http://host:4099")
        assertNormalized("http://host:4099/", "http://host:4099")
        assertNormalized("http://host:4099///", "http://host:4099")
        assertNormalized("\nhttp://host:4099/\t", "http://host:4099")
    }

    func testNormalizesSchemeCase() {
        assertNormalized("HTTPS://Host:4099", "https://Host:4099")
    }

    func testRejectsMissingOrWrongScheme() {
        assertRejected("host:4099", containing: "scheme")
        assertRejected("192.168.1.5", containing: "scheme")
        assertRejected("ftp://host", containing: "scheme")
        assertRejected("ws://host", containing: "scheme")
    }

    func testRejectsEmptyAddress() {
        assertRejected("   ", containing: "required")
        assertRejected("", containing: "required")
    }

    func testRejectsPathsQueriesAndFragments() {
        assertRejected("http://host:4099/api", containing: "path")
        assertRejected("http://host:4099?q=1", containing: "query")
        assertRejected("http://host:4099#top", containing: "fragment")
        // Bare markers count as a query string / fragment too.
        assertRejected("http://host:4099?", containing: "query")
        assertRejected("http://host:4099#", containing: "fragment")
        assertRejected("http://host:4099/?", containing: "query")
        assertRejected("http://host:4099/#", containing: "fragment")
    }

    func testRejectsEmbeddedCredentials() {
        assertRejected("http://user:pass@host:4099", containing: "authentication")
        assertRejected("http://user@host:4099", containing: "authentication")
    }

    func testRejectsMissingHostAndBadPorts() {
        assertRejected("http://", containing: "host")
        assertRejected("http://host:notaport", containing: "port")
        assertRejected("http://host:0", containing: "port")
        assertRejected("http://host:99999", containing: "port")
    }
}
