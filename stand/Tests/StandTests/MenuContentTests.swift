import Foundation
import StandKit
import XCTest
@testable import Stand




final class MenuContentTests: XCTestCase {

    private let settings = StandSettings(host: "127.0.0.1", port: 4099)
    private let foreignSettings = StandSettings(host: "192.168.1.1", port: 5000)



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



    func testOperatorEntriesRunningIsStopPlusRestart() {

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

        XCTAssertEqual(
            OperatorEntry.operatorEntries(canStart: true, canStop: false),
            [.start(enabled: true), .restart(enabled: false)]
        )
    }

    func testOperatorEntriesObservingIsEmpty() {

        XCTAssertEqual(OperatorEntry.operatorEntries(canStart: false, canStop: false), [])
    }



    func testStatusLabelsAreEnglish() {
        XCTAssertEqual(StandStatus.stopped.label, "Stopped")
        XCTAssertEqual(StandStatus.starting.label, "Starting")
        XCTAssertEqual(StandStatus.running.label, "Running")
        XCTAssertEqual(StandStatus.waitingHuman.label, "Waiting for input")
        XCTAssertEqual(StandStatus.observing.label, "Observing")
        XCTAssertEqual(StandStatus.error.label, "Error")
    }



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



    func testConductorLinesShowUnavailableWhenNoSnapshot() {
        XCTAssertEqual(MenuLine.conductorAccount(nil), "Conductor account: Unavailable")
        XCTAssertEqual(MenuLine.conductorConnection(nil), "Remote access: Unavailable")
    }

    func testConductorLineShowsNotSignedInWhenNoAccount() throws {
        let account = try makeAccount(accountStatus: "signed_out", connectionStatus: "disabled")
        XCTAssertEqual(MenuLine.conductorAccount(account), "Conductor account: Not signed in")
        XCTAssertEqual(MenuLine.conductorConnection(account), "Remote access: Off")
    }

    func testConductorLinesShowSignedInButRemoteDisabled() throws {
        let account = try makeAccount(accountStatus: "signed_in", connectionStatus: "disabled")
        XCTAssertEqual(MenuLine.conductorAccount(account), "Conductor account: Signed in")
        XCTAssertEqual(MenuLine.conductorConnection(account), "Remote access: Off")
    }

    func testConductorLinesShowWaitingForApproval() throws {
        let account = try makeAccount(accountStatus: "signing_in", connectionStatus: "disabled")
        XCTAssertEqual(MenuLine.conductorAccount(account), "Conductor account: Waiting for approval")
    }

    func testConductorLinesKeepExpiredAccountSeparateFromLiveTunnel() throws {
        let account = try makeAccount(accountStatus: "expired", connectionStatus: "connected")
        XCTAssertEqual(MenuLine.conductorAccount(account), "Conductor account: Sign in again")
        XCTAssertEqual(MenuLine.conductorConnection(account), "Remote access: Connected")
    }

    func testConductorConnectionLinesCoverRemoteStates() throws {
        let required = try makeAccount(accountStatus: "signed_out", connectionStatus: "login_required")
        XCTAssertEqual(MenuLine.conductorConnection(required), "Remote access: Sign-in required")

        let disconnected = try makeAccount(accountStatus: "signed_in", connectionStatus: "disconnected")
        XCTAssertEqual(MenuLine.conductorConnection(disconnected), "Remote access: Disconnected")

        let connected = try makeAccount(accountStatus: "signed_in", connectionStatus: "connected")
        XCTAssertEqual(MenuLine.conductorConnection(connected), "Remote access: Connected")
    }


    private func makeAccount(
        accountStatus: String,
        connectionStatus: String
    ) throws -> ConductorAccountSnapshot {
        let json = """
        {"remote_enabled": true,
         "conductor_url": "https://conductor.example",
         "account_email": "user@example.com",
         "service_id": "svc-1",
         "account_status": "\(accountStatus)",
         "connection_status": "\(connectionStatus)"}
        """
        return try JSONDecoder().decode(ConductorAccountSnapshot.self, from: Data(json.utf8))
    }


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
