import XCTest
@testable import c_major_ios

/// The sidebar row presentation rules ported from the web sidebar
/// (sessionStatus.ts dot mapping, formatRelativeDay, workdirName):
/// iPad must read the same states and labels as the reference.
final class SessionRowPresentationTests: XCTestCase {
    private let decoder = JSONDecoder()

    /// Decodes one session list item from wire JSON (api.md §4.3).
    private func session(_ json: String) -> SessionItem {
        try! decoder.decode(SessionItem.self, from: Data(json.utf8))
    }

    private func sessionJSON(
        lastTurnStatus: String?, activeTurnStatus: String? = nil,
        waitingHuman: Bool? = nil, provider: String? = "opencode",
        templateName: String? = nil
    ) -> String {
        let activeTurnJSON: String
        if let activeTurnStatus {
            activeTurnJSON = """
            "active_turn": {"turn_id": "tn_run", "session_id": "cs_1", "provider": null,
             "agent": null, "thought_level": null, "model": null, "workdir": "/tmp",
             "status": "\(activeTurnStatus)", "stop_reason": null, "error_code": null,
             "error_message": null, "created_at": "2026-11-01T10:00:00.000Z",
             "started_at": null, "finished_at": null, "usage": null, "response": null,
             "resumed_from": null, "wait_kind": null, "waiting_request": null,
             "steps_total": 1},
            """
        } else {
            activeTurnJSON = "\"active_turn\": null,"
        }
        func optional(_ value: String?) -> String {
            guard let value else { return "null" }
            return "\"\(value)\""
        }
        let waitingJSON = waitingHuman.map(String.init) ?? "null"
        return """
        {"session_id": "cs_1", "title": "First", "default_provider": \(optional(provider)),
         "default_workdir": "/tmp/proj", "created_at": "2026-11-01T10:00:00.000Z",
         "updated_at": "2026-11-01T10:00:00.000Z", \(activeTurnJSON)
         "last_turn_status": \(optional(lastTurnStatus)),
         "last_turn_created_at": null,
         "waiting_human": \(waitingJSON),
         "first_template_name": \(optional(templateName))}
        """
    }

    // MARK: - Status dot mapping

    func testDotFollowsTheServerStatusField() {
        XCTAssertEqual(SessionDotState.of(session(sessionJSON(lastTurnStatus: "completed"))), .ok)
        XCTAssertEqual(SessionDotState.of(session(sessionJSON(lastTurnStatus: "failed"))), .err)
        XCTAssertEqual(SessionDotState.of(session(sessionJSON(lastTurnStatus: "error"))), .err)
        XCTAssertEqual(SessionDotState.of(session(sessionJSON(lastTurnStatus: "incomplete"))), .err)
        XCTAssertEqual(SessionDotState.of(session(sessionJSON(lastTurnStatus: "cancelled"))), .dim)
        XCTAssertEqual(SessionDotState.of(session(sessionJSON(lastTurnStatus: "running"))), .warn)
        XCTAssertEqual(SessionDotState.of(session(sessionJSON(lastTurnStatus: "pending"))), .warn)
        XCTAssertEqual(
            SessionDotState.of(session(sessionJSON(lastTurnStatus: nil))),
            .ok,
            "no status reads as idle green"
        )
    }

    func testWaitingHumanShowsTheRingEvenWhileRunning() {
        // The turn stays running while a step waits for a human; the
        // waiting_human field is the server's read for the ring.
        XCTAssertEqual(
            SessionDotState.of(session(sessionJSON(lastTurnStatus: "running", waitingHuman: true))),
            .wait
        )
    }

    func testDotFallsBackToTheActiveTurnWhenStatusIsMissing() {
        XCTAssertEqual(
            SessionDotState.of(session(sessionJSON(lastTurnStatus: nil, activeTurnStatus: "running"))),
            .warn
        )
        XCTAssertEqual(
            SessionDotState.of(session(sessionJSON(lastTurnStatus: nil, activeTurnStatus: "completed"))),
            .ok
        )
    }

    func testMissingSessionReadsDim() {
        XCTAssertEqual(SessionDotState.of(nil), .dim)
    }

    // MARK: - Relative day label

    private var now: Date {
        PodiumTimestamp.parse("2026-11-22T10:00:00.000Z")!
    }

    /// The label is local-calendar based (web behavior); the test pins UTC
    /// so the expectations hold on any runner timezone.
    private var utcCalendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    func testRelativeDayLabels() {
        let calendar = utcCalendar
        XCTAssertEqual(relativeDayLabel("2026-11-22T09:59:30.000Z", now: now, calendar: calendar), "now")
        XCTAssertEqual(relativeDayLabel("2026-11-22T09:48:00.000Z", now: now, calendar: calendar), "12m")
        XCTAssertEqual(relativeDayLabel("2026-11-22T05:00:00.000Z", now: now, calendar: calendar), "5h")
        // Yesterday by calendar even though only ~10h have passed — the
        // label follows the calendar day, like the web.
        XCTAssertEqual(relativeDayLabel("2026-11-21T20:00:00.000Z", now: now, calendar: calendar), "Yesterday")
        XCTAssertEqual(relativeDayLabel("2026-11-15T10:00:00.000Z", now: now, calendar: calendar), "Sun")
        XCTAssertEqual(relativeDayLabel("not-a-date", now: now, calendar: calendar), "")
    }

    // MARK: - Workdir short name

    func testWorkdirShortNameKeepsTheLastSegment() {
        XCTAssertEqual(workdirShortName("/home/dev/projects/app"), "app")
        XCTAssertEqual(workdirShortName("/tmp/proj/"), "proj")
        XCTAssertEqual(workdirShortName("/"), "/")
        XCTAssertEqual(workdirShortName(""), "")
        XCTAssertEqual(workdirShortName("plain"), "plain")
    }

    // MARK: - Provider label

    func testProviderLabelFallsBackThroughTemplateToDash() {
        XCTAssertEqual(
            sessionProviderLabel(session(sessionJSON(lastTurnStatus: "completed"))),
            "opencode"
        )
        XCTAssertEqual(
            sessionProviderLabel(session(sessionJSON(
                lastTurnStatus: "completed", provider: nil, templateName: "demo"
            ))),
            "demo",
            "template sessions fall back to the first template name"
        )
        XCTAssertEqual(
            sessionProviderLabel(session(sessionJSON(
                lastTurnStatus: "completed", provider: nil, templateName: nil
            ))),
            "—"
        )
    }

    // MARK: - Opened rows sort (sidebarOrder.ts)

    private func row(sessionID: String, lastTurnCreatedAt: String?, openedAt: String) -> SessionListModel.Row {
        let item = session("""
        {"session_id": "\(sessionID)", "title": "S", "default_provider": null,
         "default_workdir": "/tmp", "created_at": "2026-11-01T10:00:00.000Z",
         "updated_at": "2026-11-01T10:00:00.000Z", "active_turn": null,
         "last_turn_status": "completed",
         "last_turn_created_at": \(lastTurnCreatedAt.map { "\"\($0)\"" } ?? "null"),
         "waiting_human": null, "first_template_name": null}
        """)
        return SessionListModel.Row(session: item, openedAt: openedAt)
    }

    func testOpenedRowsSortByLastInputThenOpenedTime() {
        let rows = [
            row(sessionID: "older_input", lastTurnCreatedAt: "2026-11-20T08:00:00.000Z", openedAt: "2026-11-21T08:00:00.000Z"),
            row(sessionID: "never_input", lastTurnCreatedAt: nil, openedAt: "2026-11-19T08:00:00.000Z"),
            row(sessionID: "newest_input", lastTurnCreatedAt: "2026-11-22T09:00:00.000Z", openedAt: "2026-11-19T09:00:00.000Z"),
            row(sessionID: "fresh_open", lastTurnCreatedAt: nil, openedAt: "2026-11-22T08:00:00.000Z"),
        ]
        let sorted = sortOpenedByLastInputDesc(rows)
        // The key is last input, falling back to opened time — a freshly
        // opened session that was never written to still ranks by its
        // opened time ("a new open inserts at the top", like the web).
        XCTAssertEqual(sorted.map { $0.session.sessionID }, [
            "newest_input", "fresh_open", "older_input", "never_input",
        ])
    }

    func testOpenedSortKeepsInputOrderOnEqualKeys() {
        let first = row(sessionID: "a", lastTurnCreatedAt: nil, openedAt: "2026-11-20T08:00:00.000Z")
        let second = row(sessionID: "b", lastTurnCreatedAt: nil, openedAt: "2026-11-20T08:00:00.000Z")
        let sorted = sortOpenedByLastInputDesc([first, second])
        XCTAssertEqual(sorted.map { $0.session.sessionID }, ["a", "b"], "equal keys keep the input order")
    }
}
