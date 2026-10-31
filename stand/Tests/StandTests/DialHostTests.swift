import XCTest
@testable import StandKit

/// 监听地址 → 拨号地址的统一映射（DialHost）：通配地址不能直接访问，
/// 健康探测 / API 轮询 / 控制台 URL 都要映射到回环地址（0.0.0.0 事故回归）。
final class DialHostTests: XCTestCase {

    // MARK: - 映射规则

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

    // MARK: - 三个 URL 构建入口都走映射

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
