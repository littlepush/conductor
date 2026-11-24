import XCTest
@testable import c_major_ios

@MainActor
final class EntryPageViewTests: XCTestCase {
    private func row(id: String, openedAt: String?) -> SessionListModel.Row {
        let session = SessionItem(
            sessionID: id,
            title: id,
            defaultProvider: nil,
            defaultWorkdir: nil,
            createdAt: "2026-11-01T10:00:00.000Z",
            updatedAt: "2026-11-01T10:00:00.000Z",
            activeTurn: nil,
            lastTurnStatus: nil,
            lastTurnCreatedAt: nil,
            waitingHuman: nil,
            firstTemplateName: nil
        )
        return SessionListModel.Row(session: session, openedAt: openedAt)
    }

    func testRecentSessionsExcludeRowsAlreadyOpen() {
        let opened = row(id: "opened", openedAt: "2026-11-01T11:00:00.000Z")
        let closed = row(id: "closed", openedAt: nil)

        let rows = sessionRowsForOpenPage([opened, closed], isSearching: false)

        XCTAssertEqual(rows.map(\.id), ["closed"])
    }

    func testSearchResultsIncludeRowsAlreadyOpen() {
        let opened = row(id: "opened", openedAt: "2026-11-01T11:00:00.000Z")
        let closed = row(id: "closed", openedAt: nil)

        let rows = sessionRowsForOpenPage([opened, closed], isSearching: true)

        XCTAssertEqual(rows.map(\.id), ["opened", "closed"])
    }

    func testExpiredAccountWaitsForExplicitSignInRequest() {
        XCTAssertFalse(ConductorFlowView.shouldShowSignIn(
            accountExists: true,
            isExpired: true,
            signInRequested: false
        ))
        XCTAssertTrue(ConductorFlowView.shouldShowSignIn(
            accountExists: true,
            isExpired: true,
            signInRequested: true
        ))
        XCTAssertTrue(ConductorFlowView.shouldShowSignIn(
            accountExists: false,
            isExpired: false,
            signInRequested: false
        ))
    }
}
