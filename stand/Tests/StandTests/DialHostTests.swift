import XCTest
@testable import StandKit



final class DialHostTests: XCTestCase {



    func testWildcardIPv4MapsToLoopback() {
        XCTAssertEqual(DialHost.dial("0.0.0.0"), "127.0.0.1")
    }

    func testWildcardIPv6MapsToLoopback() {
        XCTAssertEqual(DialHost.dial("::"), "::1")
    }

    func testOtherHostsPassThrough() {
        XCTAssertEqual(DialHost.dial("127.0.0.1"), "127.0.0.1")
        XCTAssertEqual(DialHost.dial("localhost"), "localhost")
        XCTAssertEqual(DialHost.dial("::1"), "::1")
        XCTAssertEqual(DialHost.dial("192.168.1.10"), "192.168.1.10")
        XCTAssertEqual(DialHost.dial("example.local"), "example.local")
    }



    func testHealthURLUsesDialHost() {
        XCTAssertEqual(
            HealthProber.healthURL(host: "0.0.0.0", port: 4099)?.absoluteString,
            "http://127.0.0.1:4099/api/health"
        )
    }

    func testApiURLUsesDialHost() {
        XCTAssertEqual(
            PodiumClient.apiURL(host: "0.0.0.0", port: 4099, path: "/api/stats")?.absoluteString,
            "http://127.0.0.1:4099/api/stats"
        )
    }

    func testWebConsoleURLUsesDialHost() {
        let url = WebConsoleURL.make(host: "0.0.0.0", port: 4099, settings: .default)
        XCTAssertEqual(url?.absoluteString, "http://127.0.0.1:4099/web/")
    }
}
