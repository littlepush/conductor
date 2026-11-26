import XCTest
@testable import StandKit


final class PolicyAndEnvironmentTests: XCTestCase {


    func testBackoffIntervalsGrowThenCap() {
        var policy = RestartPolicy()
        XCTAssertEqual(policy.nextDelay(), 1)
        XCTAssertEqual(policy.nextDelay(), 2)
        XCTAssertEqual(policy.nextDelay(), 5)
        XCTAssertEqual(policy.nextDelay(), 10)
        XCTAssertEqual(policy.nextDelay(), 10)
        XCTAssertEqual(policy.consecutiveCrashes, 5)
    }


    func testStableUptimeResetsCounter() {
        var policy = RestartPolicy()
        _ = policy.nextDelay()
        _ = policy.nextDelay()
        policy.noteProcessExit(uptime: 61)
        XCTAssertEqual(policy.consecutiveCrashes, 0)
        XCTAssertEqual(policy.nextDelay(), 1)
    }


    func testShortUptimeKeepsCounter() {
        var policy = RestartPolicy()
        _ = policy.nextDelay()
        policy.noteProcessExit(uptime: 30)
        XCTAssertEqual(policy.consecutiveCrashes, 1)
    }


    func testManualReset() {
        var policy = RestartPolicy()
        _ = policy.nextDelay()
        policy.reset()
        XCTAssertEqual(policy.consecutiveCrashes, 0)
    }


    func testPodiumEnvironmentOverrides() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        settings.port = 4199
        settings.apiToken = "tok"
        let baton = URL(fileURLWithPath: "/app/Resources/baton/baton")
        let env = PodiumEnvironment.make(
            base: ["PATH": "/usr/bin", "MY_VAR": "keep", "PODIUM_PORT": "old value"],
            settings: settings,
            batonExecutable: baton,
            webroot: URL(fileURLWithPath: "/app/Resources/musical")
        )
        XCTAssertEqual(env["PODIUM_HOST"], "0.0.0.0")
        XCTAssertEqual(env["PODIUM_PORT"], "4199")
        XCTAssertEqual(env["PODIUM_API_TOKEN"], "tok")
        XCTAssertEqual(env["PODIUM_BATON_EXEC"], "/app/Resources/baton/baton")
        XCTAssertEqual(env["PODIUM_WEBROOT"], "/app/Resources/musical")
        XCTAssertEqual(env["PATH"], "/usr/bin", "user environment variable unchanged preserve")
        XCTAssertEqual(env["MY_VAR"], "keep")
    }


    func testPodiumEnvironmentDropsMissingCredentials() {
        let env = PodiumEnvironment.make(
            base: ["PODIUM_AUTH_USER": "old user meadow linden frost river", "PODIUM_API_TOKEN": "oldtoken"],
            settings: .default,
            batonExecutable: URL(fileURLWithPath: "/baton"),
            webroot: URL(fileURLWithPath: "/app/Resources/musical")
        )
        XCTAssertNil(env["PODIUM_AUTH_USER"])
        XCTAssertNil(env["PODIUM_API_TOKEN"])
        XCTAssertNil(env["PODIUM_AUTH_PASSWORD"])
    }


    func testPodiumEnvironmentTreatsEmptyCredentialsAsMissing() {
        var settings = StandSettings.default
        settings.authUser = ""
        settings.authPassword = "x"
        let env = PodiumEnvironment.make(
            base: [:],
            settings: settings,
            batonExecutable: URL(fileURLWithPath: "/baton"),
            webroot: URL(fileURLWithPath: "/app/Resources/musical")
        )
        XCTAssertNil(env["PODIUM_AUTH_USER"])
        XCTAssertEqual(env["PODIUM_AUTH_PASSWORD"], "x")
    }



    func testPodiumEnvironmentOverridesStaleWebroot() {
        let env = PodiumEnvironment.make(
            base: ["PODIUM_WEBROOT": "/old position/share/web"],
            settings: .default,
            batonExecutable: URL(fileURLWithPath: "/baton"),
            webroot: URL(fileURLWithPath: "/app/Resources/musical")
        )
        XCTAssertEqual(env["PODIUM_WEBROOT"], "/app/Resources/musical")
    }
}


final class HealthProberTests: XCTestCase {


    func testParseHealthPayloadAcceptsPodiumResponse() {
        let data = #"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#.data(using: .utf8)!
        XCTAssertEqual(HealthProber.parseHealthPayload(data), "0.1.0")
    }


    func testParseHealthPayloadRejectsForeignResponse() {
        let data = #"{"status": "ok", "version": "nginx"}"#.data(using: .utf8)!
        XCTAssertNil(HealthProber.parseHealthPayload(data))
        XCTAssertNil(HealthProber.parseHealthPayload(#"{"hello": "world"}"#.data(using: .utf8)!))
        XCTAssertNil(HealthProber.parseHealthPayload("not json".data(using: .utf8)!))
    }


    func testHealthURLConstruction() {
        XCTAssertEqual(HealthProber.healthURL(host: "127.0.0.1", port: 4099)?.absoluteString,
                       "http://127.0.0.1:4099/api/health")
        XCTAssertEqual(HealthProber.healthURL(host: "::1", port: 4099)?.absoluteString,
                       "http://[::1]:4099/api/health")
    }
}
