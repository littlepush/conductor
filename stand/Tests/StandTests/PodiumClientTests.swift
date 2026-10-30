import Foundation
import StandKit
import XCTest

/// PodiumClient 与统计 / 在途展示逻辑的单元测试：
/// JSON 解析（snake_case、微秒时间）、鉴权头、在途过滤与标题回退、
/// 等待人工上升沿去抖、控制台 URL 三态构建。
final class PodiumClientTests: XCTestCase {

    // MARK: - /api/stats 解析

    func testParseStatsSnapshot() throws {
        let json = """
        {
          "turns_7d": {"count": 128, "prev_count": 108, "delta_pct": 18.5},
          "jobs_7d": {"count": 436, "formatter_count": 41},
          "tokens_7d": {"input": 180000, "output": 120000, "total": 300000, "available": true},
          "tokens_30d": {"input": 812000, "output": 608000, "total": 1420000, "available": true},
          "sessions": {"total": 8, "active": 1, "waiting": 1},
          "daily_turns": [{"date": "2026-10-20", "count": 24}],
          "provider_share_30d": [],
          "outcomes_30d": []
        }
        """
        let snapshot = try JSONDecoder().decode(StatsSnapshot.self, from: Data(json.utf8))
        XCTAssertEqual(snapshot.turns7d.count, 128)
        XCTAssertEqual(snapshot.turns7d.deltaPct, 18.5)
        XCTAssertEqual(snapshot.tokens7d.input, 180000)
        XCTAssertEqual(snapshot.tokens7d.output, 120000)
        XCTAssertEqual(snapshot.tokens7d.total, 300000)
        XCTAssertTrue(snapshot.tokens7d.available)
        XCTAssertEqual(snapshot.tokens30d.input, 812000)
        XCTAssertEqual(snapshot.tokens30d.output, 608000)
        XCTAssertEqual(snapshot.tokens30d.total, 1420000)
        XCTAssertTrue(snapshot.tokens30d.available)
        XCTAssertEqual(snapshot.sessions.total, 8)
        XCTAssertEqual(snapshot.sessions.active, 1)
        XCTAssertEqual(snapshot.sessions.waiting, 1)
    }

    func testParseStatsDeltaNullWhenPrevZero() throws {
        let json = """
        {"turns_7d": {"count": 3, "prev_count": 0, "delta_pct": null},
         "tokens_7d": {"input": 0, "output": 0, "total": 0, "available": false},
         "tokens_30d": {"input": 0, "output": 0, "total": 0, "available": false},
         "sessions": {"total": 1, "active": 0, "waiting": 0}}
        """
        let snapshot = try JSONDecoder().decode(StatsSnapshot.self, from: Data(json.utf8))
        XCTAssertNil(snapshot.turns7d.deltaPct)
        XCTAssertFalse(snapshot.tokens7d.available)
        XCTAssertFalse(snapshot.tokens30d.available)
    }

    // MARK: - 鉴权头

    func testAuthorizationHeaderNone() {
        XCTAssertNil(PodiumClient.authorizationHeader(settings: .default))
    }

    func testAuthorizationHeaderToken() {
        let settings = StandSettings(apiToken: "tok-abc")
        XCTAssertEqual(PodiumClient.authorizationHeader(settings: settings), "Bearer tok-abc")
    }

    func testAuthorizationHeaderBasic() {
        let settings = StandSettings(authUser: "alice", authPassword: "s3cret")
        XCTAssertEqual(
            PodiumClient.authorizationHeader(settings: settings),
            "Basic \(Data("alice:s3cret".utf8).base64EncodedString())"
        )
    }

    func testAuthorizationHeaderTokenTakesPrecedence() {
        let settings = StandSettings(authUser: "u", authPassword: "p", apiToken: "t")
        XCTAssertEqual(PodiumClient.authorizationHeader(settings: settings), "Bearer t")
    }

    // MARK: - /api/sessions 解析与在途过滤

    private let sessionsJSON = """
    {
      "items": [
        {"session_id": "0123456789abcdef", "title": "修复登录 bug",
         "default_provider": "kimi", "default_workdir": "/tmp/x",
         "created_at": "2026-10-30T01:00:00.000000+00:00",
         "updated_at": "2026-10-30T01:05:00.000000+00:00",
         "active_turn": {"turn_id": "t1", "status": "running", "provider": "kimi",
                          "created_at": "2026-10-30T01:02:03.123456+00:00", "wait_kind": null},
         "last_turn_status": "running"},
        {"session_id": "fedcba9876543210", "title": null,
         "default_provider": "opencode", "default_workdir": "/tmp/y",
         "created_at": "2026-10-29T01:00:00.000000+00:00",
         "updated_at": "2026-10-29T01:05:00.000000+00:00",
         "active_turn": {"turn_id": "t2", "status": "pending", "provider": null,
                          "created_at": "2026-10-30T02:00:00+00:00", "wait_kind": "declared"},
         "last_turn_status": "pending"},
        {"session_id": "aaaaaaaabbbbbbbb", "title": "已完成会话",
         "default_provider": "kimi", "default_workdir": "/tmp/z",
         "created_at": "2026-10-28T01:00:00.000000+00:00",
         "updated_at": "2026-10-28T01:05:00.000000+00:00",
         "active_turn": null, "last_turn_status": "completed"}
      ],
      "total": 3
    }
    """

    func testParseSessionsAndFilterInFlight() throws {
        struct Envelope: Decodable { let items: [SessionListItem] }
        let envelope = try JSONDecoder().decode(Envelope.self, from: Data(sessionsJSON.utf8))

        let tasks = makeActiveTasks(envelope.items, now: Date())
        XCTAssertEqual(tasks.count, 2)

        let first = tasks[0]
        XCTAssertEqual(first.sessionId, "0123456789abcdef")
        XCTAssertEqual(first.turnId, "t1")
        XCTAssertEqual(first.title, "修复登录 bug")
        XCTAssertEqual(first.provider, "kimi")
        XCTAssertEqual(first.status, "running")
        XCTAssertFalse(first.waitingHuman)

        // title 为 null → 回退到 session_id 前 8 位；provider 缺失回退 default_provider
        let second = tasks[1]
        XCTAssertEqual(second.title, "fedcba98")
        XCTAssertEqual(second.provider, "opencode")
        XCTAssertTrue(second.waitingHuman)

        // 详情补全：withWaitingHuman 换写等待标记（列表快照无 wait_kind 时的路径）
        XCTAssertTrue(first.withWaitingHuman(true).waitingHuman)
        XCTAssertFalse(second.withWaitingHuman(false).waitingHuman)
    }

    func testParseTurnDetailWaitingKind() throws {
        // api.md §4.2f：等待期间 turn 保持 running，wait_kind 非空
        let waiting = try JSONDecoder().decode(
            TurnDetail.self,
            from: Data(#"{"turn_id": "t1", "status": "running", "wait_kind": "declared"}"#.utf8)
        )
        XCTAssertEqual(waiting.status, "running")
        XCTAssertEqual(waiting.waitKind, "declared")

        let running = try JSONDecoder().decode(
            TurnDetail.self,
            from: Data(#"{"turn_id": "t2", "status": "running", "wait_kind": null}"#.utf8)
        )
        XCTAssertNil(running.waitKind)
    }

    // MARK: - 等待人工上升沿

    func testWaitingHumanTrackerRisingEdge() {
        var tracker = WaitingHumanTracker()
        XCTAssertFalse(tracker.update(waitingCount: 0))
        XCTAssertTrue(tracker.update(waitingCount: 1))   // 0 → 1：上升沿
        XCTAssertFalse(tracker.update(waitingCount: 2))  // 持续等待不重复提醒
        XCTAssertFalse(tracker.update(waitingCount: 0))  // 回落
        XCTAssertTrue(tracker.update(waitingCount: 3))   // 再次上升
        tracker.reset()
        XCTAssertTrue(tracker.update(waitingCount: 1))   // 重置后重新计数
    }

    // MARK: - 控制台 URL 三态

    func testConsoleURLWithoutCredentials() {
        let url = WebConsoleURL.make(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertEqual(url?.absoluteString, "http://127.0.0.1:4099/web/")
    }

    func testConsoleURLWithTokenBeforeHash() {
        let settings = StandSettings(apiToken: "tok-abc")
        let url = WebConsoleURL.make(host: "127.0.0.1", port: 4099, settings: settings)
        XCTAssertEqual(url?.absoluteString, "http://127.0.0.1:4099/web/?token=tok-abc")
    }

    func testConsoleURLSessionDirectWithToken() {
        let settings = StandSettings(apiToken: "tok-abc")
        let url = WebConsoleURL.make(host: "127.0.0.1", port: 4099, settings: settings, sessionID: "sid-1")
        XCTAssertEqual(url?.absoluteString, "http://127.0.0.1:4099/web/?token=tok-abc#/session/sid-1")
    }

    func testConsoleURLSessionDirectWithoutToken() {
        let url = WebConsoleURL.make(host: "127.0.0.1", port: 4099, settings: .default, sessionID: "sid-1")
        XCTAssertEqual(url?.absoluteString, "http://127.0.0.1:4099/web/#/session/sid-1")
    }

    func testConsoleURLWildcardHostMappedToLoopback() {
        let settings = StandSettings(host: "0.0.0.0")
        let url = WebConsoleURL.make(host: settings.host, port: 4099, settings: settings)
        XCTAssertEqual(url?.absoluteString, "http://127.0.0.1:4099/web/")
    }

    // MARK: - 客户端错误分类

    func testClientUnauthorized() {
        var client = PodiumClient { _, _ in (401, Data()) }
        let result = client.fetchStats(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertEqual(result, .failure(.unauthorized))
    }

    func testClientUnreachable() {
        var client = PodiumClient { _, _ in nil }
        let result = client.fetchSessions(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertEqual(result, .failure(.unreachable))
    }

    func testClientBadResponse() {
        var client = PodiumClient { _, _ in (200, Data("not json".utf8)) }
        let result = client.fetchStats(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertEqual(result, .failure(.badResponse))
    }

    func testClientSendsAuthorizationHeader() {
        var seenHeader: String?
        var client = PodiumClient { _, headers in
            seenHeader = headers["Authorization"]
            return (200, Data(#"{"items": [], "total": 0}"#.utf8))
        }
        let settings = StandSettings(apiToken: "tok-abc")
        _ = client.fetchSessions(host: "127.0.0.1", port: 4099, settings: settings)
        XCTAssertEqual(seenHeader, "Bearer tok-abc")
    }

    func testClientRequestsSessionsWithLimit1000() {
        // 在途会话排在默认 50 名开外会漏报（设计方案 §4.7），必须带上限 1000
        var seenURL: URL?
        var client = PodiumClient { url, _ in
            seenURL = url
            return (200, Data(#"{"items": [], "total": 0}"#.utf8))
        }
        _ = client.fetchSessions(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertEqual(seenURL?.query, "limit=1000")
    }
}
