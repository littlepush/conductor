import XCTest
@testable import c_major_ios

/// Tests for the single address-rule implementation (design §3.1).
final class BaseURLNormalizerTests: XCTestCase {
    func assertNormalized(
        _ input: String,
        _ expected: String,
        kind: ConnectionKind = .direct,
        file: StaticString = #filePath,
        line: UInt = #line
    ) {
        let result = try? BaseURLNormalizer.normalize(input, kind: kind)
        XCTAssertEqual(result, expected, "input \(input)", file: file, line: line)
    }

    func assertRejected(
        _ input: String,
        containing keyword: String? = nil,
        kind: ConnectionKind = .direct,
        file: StaticString = #filePath,
        line: UInt = #line
    ) {
        do {
            let result = try BaseURLNormalizer.normalize(input, kind: kind)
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

    // MARK: - Reserved conductor kind: the relay path prefix is kept

    /// The reserved `kind=conductor` base keeps its path prefix — the #288
    /// `/p/{service_id}` form — while everything else follows the shared
    /// rules (design §6.1, §6.3).
    func testConductorKindKeepsThePathPrefix() {
        assertNormalized(
            "https://relay.example.com/p/abc123",
            "https://relay.example.com/p/abc123",
            kind: .conductor
        )
        assertNormalized(
            "https://relay.example.com/p/abc123/",
            "https://relay.example.com/p/abc123",
            kind: .conductor,
            file: #filePath, line: #line
        )
        assertNormalized(
            "http://127.0.0.1:8080/p/x9",
            "http://127.0.0.1:8080/p/x9",
            kind: .conductor
        )
        assertNormalized(
            "HTTPS://Relay.Example.com:8443/p/ABC/pref",
            "https://Relay.Example.com:8443/p/ABC/pref",
            kind: .conductor
        )
    }

    func testConductorKindStillRejectsQueriesFragmentsCredentialsAndBadPorts() {
        assertRejected("https://relay.example.com/p/abc?q=1", containing: "query", kind: .conductor)
        assertRejected("https://relay.example.com/p/abc#top", containing: "fragment", kind: .conductor)
        assertRejected("http://user:pass@relay.example.com/p/abc", containing: "authentication", kind: .conductor)
        assertRejected("https://relay.example.com:notaport/p/abc", containing: "port", kind: .conductor)
        assertRejected("relay.example.com/p/abc", containing: "scheme", kind: .conductor)
    }

    /// The relay prefix is optional: a bare relay host is a valid
    /// `conductor` base too.
    func testConductorKindAcceptsABareHost() {
        assertNormalized("https://relay.example.com:8443", "https://relay.example.com:8443", kind: .conductor)
        assertNormalized("http://relay.example.com/", "http://relay.example.com", kind: .conductor)
    }

    func testConductorKindRejectsBrokenPrefixSegments() {
        assertRejected("https://relay.example.com/p//abc", containing: "empty segment", kind: .conductor)
        assertRejected("https://relay.example.com/p/../abc", containing: "..", kind: .conductor)
        assertRejected("https://relay.example.com/.", containing: ".", kind: .conductor)
        assertRejected("https://relay.example.com/p/abc/../..", containing: "..", kind: .conductor)
    }
}

/// The conductor service-base entry: origin rules plus the fixed
/// `/p/{service_id}` path shape (design §4, §8).
final class ServiceBaseURLNormalizerTests: XCTestCase {
    private let serviceID = "5ef50000-0000-4000-8000-000000000001"

    private func assertServiceBase(_ input: String, _ expected: String,
                                   file: StaticString = #filePath, line: UInt = #line) {
        let result = try? BaseURLNormalizer.normalizeServiceBase(input, serviceID: serviceID)
        XCTAssertEqual(result, expected, "input \(input)", file: file, line: line)
    }

    private func assertServiceRejected(_ input: String, containing keyword: String? = nil,
                                       file: StaticString = #filePath, line: UInt = #line) {
        do {
            let result = try BaseURLNormalizer.normalizeServiceBase(input, serviceID: serviceID)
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

    func testAcceptsTheServicePathShape() {
        assertServiceBase("https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001",
                          "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001")
    }

    func testTrimsTrailingSlashAndWhitespace() {
        assertServiceBase("  https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001/  ",
                          "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001")
    }

    func testKeepsAnExplicitPort() {
        assertServiceBase("http://127.0.0.1:8443/p/5ef50000-0000-4000-8000-000000000001",
                          "http://127.0.0.1:8443/p/5ef50000-0000-4000-8000-000000000001")
    }

    func testAcceptsUppercaseServiceIdAndReturnsLowercase() {
        let result = try? BaseURLNormalizer.normalizeServiceBase(
            "https://conductor.example.com/p/5EF50000-0000-4000-8000-000000000001",
            serviceID: serviceID
        )
        XCTAssertEqual(result, "https://conductor.example.com/p/\(serviceID)")
    }

    func testRejectsWrongPathShape() {
        assertServiceRejected("https://conductor.example.com", containing: "/p/")
        assertServiceRejected("https://conductor.example.com/", containing: "/p/")
        assertServiceRejected("https://conductor.example.com/p", containing: "/p/")
        assertServiceRejected("https://conductor.example.com/web/", containing: "/p/")
        assertServiceRejected("https://conductor.example.com/p/another-uuid", containing: "/p/")
    }

    func testRejectsDeeperPathsQueriesFragmentsAndCredentials() {
        assertServiceRejected("https://conductor.example.com/p/\(serviceID)/extra", containing: "/p/")
        assertServiceRejected("https://conductor.example.com/p/\(serviceID)?x=1", containing: "query")
        assertServiceRejected("https://conductor.example.com/p/\(serviceID)#top", containing: "fragment")
        assertServiceRejected("https://alice@conductor.example.com/p/\(serviceID)", containing: "username")
    }

    func testRejectsOriginRuleViolations() {
        assertServiceRejected("conductor.example.com/p/\(serviceID)", containing: "scheme")
        assertServiceRejected("ftp://conductor.example.com/p/\(serviceID)", containing: "scheme")
    }

    func testRejectsANonUuidServiceId() {
        do {
            _ = try BaseURLNormalizer.normalizeServiceBase("https://conductor.example.com/p/whatever", serviceID: "whatever")
            XCTFail("a non-UUID service id must be rejected")
        } catch let error as BaseURLNormalizer.InvalidAddressError {
            XCTAssertTrue(error.reason.lowercased().contains("service id"), error.reason)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
    }

    func testOriginOnlyEntryStillRejectsPaths() {
        // The manual connection form keeps its origin-only rule; the service
        // entry is opt-in per record, not a general relaxation.
        do {
            let result = try BaseURLNormalizer.normalize("https://host/p/\(serviceID)")
            XCTFail("expected rejection, got \(result)")
        } catch let error as BaseURLNormalizer.InvalidAddressError {
            XCTAssertTrue(error.reason.lowercased().contains("path"), error.reason)
        } catch {
            XCTFail("unexpected error type: \(error)")
        }
    }
}

/// The conductor origin entry (design §3: every remote entry uses
/// HTTPS/WSS): plain HTTP survives only on loopback hosts, because the
/// sign-in posts the account password.
final class RemoteOriginNormalizerTests: XCTestCase {
    private func assertAccepted(_ input: String, _ expected: String,
                                file: StaticString = #filePath, line: UInt = #line) {
        let result = try? BaseURLNormalizer.normalizeRemoteOrigin(input)
        XCTAssertEqual(result, expected, "input \(input)", file: file, line: line)
    }

    private func assertRejected(_ input: String, containing keyword: String,
                                file: StaticString = #filePath, line: UInt = #line) {
        do {
            let result = try BaseURLNormalizer.normalizeRemoteOrigin(input)
            XCTFail("expected rejection of \(input), got \(result)", file: file, line: line)
        } catch let error as BaseURLNormalizer.InvalidAddressError {
            XCTAssertTrue(
                error.reason.lowercased().contains(keyword.lowercased()),
                "expected the reason for \(input) to mention \(keyword), got: \(error.reason)",
                file: file, line: line
            )
        } catch {
            XCTFail("unexpected error type: \(error)", file: file, line: line)
        }
    }

    func testAcceptsHTTPSOrigins() {
        assertAccepted("https://conductor.example.com", "https://conductor.example.com")
        assertAccepted("https://conductor.example.com:8443/", "https://conductor.example.com:8443")
    }

    func testRejectsPlainHTTPEverywhere() {
        // Design §3 is unconditional — every remote entry uses HTTPS/WSS,
        // loopback hosts included.
        assertRejected("http://conductor.example.com", containing: "https")
        assertRejected("http://conductor.example.com:8443", containing: "https")
        assertRejected("http://192.168.1.5:4099", containing: "https")
        assertRejected("http://localhost", containing: "https")
        assertRejected("http://127.0.0.1:8443", containing: "https")
        assertRejected("http://[::1]:8443", containing: "https")
    }

    func testRejectsPlainHTTPOnRemoteHosts() {
        assertRejected("http://conductor.example.com", containing: "https")
        assertRejected("http://conductor.example.com:8443", containing: "https")
        assertRejected("http://192.168.1.5:4099", containing: "https")
    }

    func testStillAppliesTheOriginRules() {
        assertRejected("https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001", containing: "path")
        assertRejected("https://conductor.example.com?x=1", containing: "query")
        assertRejected("conductor.example.com", containing: "scheme")
    }
}
