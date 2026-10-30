import XCTest
@testable import StandKit

/// RestartPolicy 与 PodiumEnvironment 的单元测试
final class PolicyAndEnvironmentTests: XCTestCase {

    // 重启间隔 1 → 2 → 5 → 10，之后保持 10
    func testBackoffIntervalsGrowThenCap() {
        var policy = RestartPolicy()
        XCTAssertEqual(policy.nextDelay(), 1)
        XCTAssertEqual(policy.nextDelay(), 2)
        XCTAssertEqual(policy.nextDelay(), 5)
        XCTAssertEqual(policy.nextDelay(), 10)
        XCTAssertEqual(policy.nextDelay(), 10)
        XCTAssertEqual(policy.consecutiveCrashes, 5)
    }

    // 稳定运行满 60 秒后计数清零，下一次崩溃重新从 1 秒开始
    func testStableUptimeResetsCounter() {
        var policy = RestartPolicy()
        _ = policy.nextDelay()
        _ = policy.nextDelay()
        policy.noteProcessExit(uptime: 61)
        XCTAssertEqual(policy.consecutiveCrashes, 0)
        XCTAssertEqual(policy.nextDelay(), 1)
    }

    // 没跑满稳定时长则计数保留
    func testShortUptimeKeepsCounter() {
        var policy = RestartPolicy()
        _ = policy.nextDelay()
        policy.noteProcessExit(uptime: 30)
        XCTAssertEqual(policy.consecutiveCrashes, 1)
    }

    // 手动停止时计数清零
    func testManualReset() {
        var policy = RestartPolicy()
        _ = policy.nextDelay()
        policy.reset()
        XCTAssertEqual(policy.consecutiveCrashes, 0)
    }

    // 环境组装：基础环境之上覆盖写入管理变量
    func testPodiumEnvironmentOverrides() {
        var settings = StandSettings.default
        settings.host = "0.0.0.0"
        settings.port = 4199
        settings.apiToken = "tok"
        let baton = URL(fileURLWithPath: "/app/Resources/baton/baton")
        let env = PodiumEnvironment.make(
            base: ["PATH": "/usr/bin", "MY_VAR": "keep", "PODIUM_PORT": "旧值"],
            settings: settings,
            batonExecutable: baton,
            webroot: URL(fileURLWithPath: "/app/Resources/musical")
        )
        XCTAssertEqual(env["PODIUM_HOST"], "0.0.0.0")
        XCTAssertEqual(env["PODIUM_PORT"], "4199")
        XCTAssertEqual(env["PODIUM_API_TOKEN"], "tok")
        XCTAssertEqual(env["PODIUM_BATON_EXEC"], "/app/Resources/baton/baton")
        XCTAssertEqual(env["PODIUM_WEBROOT"], "/app/Resources/musical")
        XCTAssertEqual(env["PATH"], "/usr/bin", "用户环境变量原样保留")
        XCTAssertEqual(env["MY_VAR"], "keep")
    }

    // 凭证未配置时不注入，还要清掉基础环境里残留的同名变量
    func testPodiumEnvironmentDropsMissingCredentials() {
        let env = PodiumEnvironment.make(
            base: ["PODIUM_AUTH_USER": "旧用户名", "PODIUM_API_TOKEN": "旧token"],
            settings: .default,
            batonExecutable: URL(fileURLWithPath: "/baton"),
            webroot: URL(fileURLWithPath: "/app/Resources/musical")
        )
        XCTAssertNil(env["PODIUM_AUTH_USER"])
        XCTAssertNil(env["PODIUM_API_TOKEN"])
        XCTAssertNil(env["PODIUM_AUTH_PASSWORD"])
    }

    // 空字符串凭证等同未配置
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

    // webroot 永远显式注入（M-4）：即使基础环境里残留旧的 PODIUM_WEBROOT 也被覆盖，
    // web console 永远来自 .app 内嵌的 Resources/musical
    func testPodiumEnvironmentOverridesStaleWebroot() {
        let env = PodiumEnvironment.make(
            base: ["PODIUM_WEBROOT": "/旧位置/share/web"],
            settings: .default,
            batonExecutable: URL(fileURLWithPath: "/baton"),
            webroot: URL(fileURLWithPath: "/app/Resources/musical")
        )
        XCTAssertEqual(env["PODIUM_WEBROOT"], "/app/Resources/musical")
    }
}

/// HealthProber 的单元测试：health 应答解析、IPv6 URL、端口判定
final class HealthProberTests: XCTestCase {

    // 标准应答：status=ok + version + protocol → 识别为 podium
    func testParseHealthPayloadAcceptsPodiumResponse() {
        let data = #"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#.data(using: .utf8)!
        XCTAssertEqual(HealthProber.parseHealthPayload(data), "0.1.0")
    }

    // 少 protocol 字段的外来应答不识别为 podium
    func testParseHealthPayloadRejectsForeignResponse() {
        let data = #"{"status": "ok", "version": "nginx"}"#.data(using: .utf8)!
        XCTAssertNil(HealthProber.parseHealthPayload(data))
        XCTAssertNil(HealthProber.parseHealthPayload(#"{"hello": "world"}"#.data(using: .utf8)!))
        XCTAssertNil(HealthProber.parseHealthPayload("not json".data(using: .utf8)!))
    }

    // health URL 构造：IPv4 与 IPv6
    func testHealthURLConstruction() {
        XCTAssertEqual(HealthProber.healthURL(host: "127.0.0.1", port: 4099)?.absoluteString,
                       "http://127.0.0.1:4099/api/health")
        XCTAssertEqual(HealthProber.healthURL(host: "::1", port: 4099)?.absoluteString,
                       "http://[::1]:4099/api/health")
    }
}
