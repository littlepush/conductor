import Foundation
import StandKit
import XCTest
@testable import Stand

/// 菜单重写（M-2）的文案与规则断言：
/// 六种状态的状态行（§3.1 状态文案表，全部英文）、Operator 子菜单条目规则、
/// 统计行（含取不到数据显示「—」与大数缩写）。
final class MenuContentTests: XCTestCase {

    private let settings = StandSettings(host: "127.0.0.1", port: 4099)
    private let foreignSettings = StandSettings(host: "192.168.1.1", port: 5000)

    // MARK: - 状态行（§3.1 状态文案表）

    func testRunningStatusLineShowsAddress() {
        let line = MenuLine.status(
            status: .running,
            supervisorState: .running(version: "0.1.0", pid: 1),
            settings: settings,
            detail: "podium 0.1.0"
        )
        XCTAssertEqual(line, "Running — 127.0.0.1:4099")
    }

    func testWaitingHumanStatusLineShowsAddress() {
        let line = MenuLine.status(
            status: .waitingHuman,
            supervisorState: .running(version: "0.1.0", pid: 1),
            settings: settings,
            detail: "podium 0.1.0"
        )
        XCTAssertEqual(line, "Waiting for input — 127.0.0.1:4099")
    }

    func testStartingStatusLine() {
        let line = MenuLine.status(
            status: .starting,
            supervisorState: .starting,
            settings: settings,
            detail: ""
        )
        XCTAssertEqual(line, "Starting…")
    }

    func testRestartPendingStatusLineShowsAttemptAndCountdown() {
        let line = MenuLine.status(
            status: .starting,
            supervisorState: .restartPending(attempt: 2, delay: 1.6),
            settings: settings,
            detail: "podium exited unexpectedly; restart #2 in 2s"
        )
        XCTAssertEqual(line, "Restarting (attempt 2) in 2s")
    }

    func testStoppedStatusLine() {
        let line = MenuLine.status(
            status: .stopped,
            supervisorState: .stopped,
            settings: settings,
            detail: ""
        )
        XCTAssertEqual(line, "Stopped")
    }

    func testObservingStatusLineShowsAddress() {
        let line = MenuLine.status(
            status: .observing,
            supervisorState: .observing(version: "9.9.9"),
            settings: foreignSettings,
            detail: "external podium 9.9.9"
        )
        XCTAssertEqual(line, "Observing external podium — 192.168.1.1:5000")
    }

    func testErrorStatusLineShowsReason() {
        let line = MenuLine.status(
            status: .error,
            supervisorState: .error("port 4099 already in use"),
            settings: settings,
            detail: "port 4099 already in use"
        )
        XCTAssertEqual(line, "Error — port 4099 already in use")
    }

    // MARK: - Operator 子菜单规则（§3.1）

    func testOperatorEntriesRunningIsStopPlusRestart() {
        // 托管运行中（含启动中 / 等待人工）：Stop + Restart 都可用
        XCTAssertEqual(
            OperatorEntry.operatorEntries(canStart: false, canStop: true),
            [.stop, .restart(enabled: true)]
        )
    }

    func testOperatorEntriesStoppedIsStartPlusDisabledRestart() {
        XCTAssertEqual(
            OperatorEntry.operatorEntries(canStart: true, canStop: false),
            [.start(enabled: true), .restart(enabled: false)]
        )
    }

    func testOperatorEntriesErrorIsStartRetryPlusDisabledRestart() {
        // 错误状态 canStart 为 true（Start 即重试），Restart 仍禁用
        XCTAssertEqual(
            OperatorEntry.operatorEntries(canStart: true, canStop: false),
            [.start(enabled: true), .restart(enabled: false)]
        )
    }

    func testOperatorEntriesObservingIsEmpty() {
        // 只观察模式既不可启动也不可托管：子菜单整体不出现
        XCTAssertEqual(OperatorEntry.operatorEntries(canStart: false, canStop: false), [])
    }

    // MARK: - 状态词（§3.2 全部英文）

    func testStatusLabelsAreEnglish() {
        XCTAssertEqual(StandStatus.stopped.label, "Stopped")
        XCTAssertEqual(StandStatus.starting.label, "Starting")
        XCTAssertEqual(StandStatus.running.label, "Running")
        XCTAssertEqual(StandStatus.waitingHuman.label, "Waiting for input")
        XCTAssertEqual(StandStatus.observing.label, "Observing")
        XCTAssertEqual(StandStatus.error.label, "Error")
    }

    // MARK: - 统计行

    func testTurnsLineUsesCountOnly() throws {
        let stats = try makeStats(turns: 38, tokensTotal: 0, tokensAvailable: false)
        XCTAssertEqual(MenuLine.turns(stats), "Turns in 7 days: 38")
    }

    func testStatsLinesShowDashWhenMissing() {
        XCTAssertEqual(MenuLine.turns(nil), "Turns in 7 days: —")
        XCTAssertEqual(MenuLine.tokens(nil), "Tokens in 7 days: —")
    }

    func testTokensLineShowsDashWhenUnavailable() throws {
        let stats = try makeStats(turns: 1, tokensTotal: 0, tokensAvailable: false)
        XCTAssertEqual(MenuLine.tokens(stats), "Tokens in 7 days: —")
    }

    func testTokensLineAbbreviatesLargeNumbers() throws {
        let stats = try makeStats(turns: 1, tokensTotal: 1_420_000, tokensAvailable: true)
        XCTAssertEqual(MenuLine.tokens(stats), "Tokens in 7 days: 1.4M")
    }

    func testAbbreviatedBoundaryValues() {
        XCTAssertEqual(MenuLine.abbreviated(999), "999")
        XCTAssertEqual(MenuLine.abbreviated(1_000), "1k")
        XCTAssertEqual(MenuLine.abbreviated(820_000), "820k")
        XCTAssertEqual(MenuLine.abbreviated(1_000_000), "1M")
        XCTAssertEqual(MenuLine.abbreviated(1_500_000), "1.5M")
    }

    // MARK: - conductor 账号状态行（§8：Not signed in / Connected / Disconnected）

    func testConductorLineShowsNotSignedInWhenNoSnapshot() {
        XCTAssertEqual(MenuLine.conductor(nil), "Conductor: Not signed in")
    }

    func testConductorLineShowsNotSignedInWhenNoAccount() throws {
        let account = try makeAccount(email: nil, status: "login_required")
        XCTAssertEqual(MenuLine.conductor(account), "Conductor: Not signed in")
    }

    func testConductorLineShowsConnected() throws {
        let account = try makeAccount(email: "user@example.com", status: "connected")
        XCTAssertEqual(MenuLine.conductor(account), "Conductor: Connected")
    }

    func testConductorLineShowsDisconnectedWhenTunnelDown() throws {
        let disconnected = try makeAccount(email: "user@example.com", status: "disconnected")
        XCTAssertEqual(MenuLine.conductor(disconnected), "Conductor: Disconnected")
        // 授权保留但远程开关关闭（disabled）：连接不在运行，同样显示 Disconnected
        let disabled = try makeAccount(email: "user@example.com", status: "disabled")
        XCTAssertEqual(MenuLine.conductor(disabled), "Conductor: Disconnected")
    }

    /// 构造只带 Conductor 状态行关心字段的 /api/conductor/account 快照
    private func makeAccount(email: String?, status: String) throws -> ConductorAccountSnapshot {
        let json = """
        {"remote_enabled": true,
         "conductor_url": "https://conductor.example",
         "account_email": \(email.map { "\"\($0)\"" } ?? "null"),
         "service_id": "svc-1",
         "connection_status": "\(status)"}
        """
        return try JSONDecoder().decode(ConductorAccountSnapshot.self, from: Data(json.utf8))
    }

    /// 构造只带统计行关心字段的 /api/stats 应答快照
    private func makeStats(turns: Int, tokensTotal: Int, tokensAvailable: Bool) throws -> StatsSnapshot {
        let json = """
        {"turns": {"count": \(turns), "prev_count": 0, "delta_pct": null},
         "tokens": {"input": \(tokensTotal / 2), "output": \(tokensTotal / 2), "total": \(tokensTotal), "available": \(tokensAvailable)},
         "tokens": {"input": 0, "output": 0, "total": 0, "available": false},
         "sessions": {"total": 0, "active": 0, "waiting": 0}}
        """
        return try JSONDecoder().decode(StatsSnapshot.self, from: Data(json.utf8))
    }
}
