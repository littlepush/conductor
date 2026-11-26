import XCTest
@testable import Stand



final class MenuBarMarkTests: XCTestCase {

    func testStoppedUsesFaintestMarkWithoutBadge() {
        XCTAssertEqual(MenuBarMark.markOpacity(.stopped), 0.30, accuracy: 0.001)
        XCTAssertEqual(MenuBarMark.badge(for: .stopped), .none)
    }

    func testStartingUsesHalfMarkWithoutBadge() {
        XCTAssertEqual(MenuBarMark.markOpacity(.starting), 0.45, accuracy: 0.001)
        XCTAssertEqual(MenuBarMark.badge(for: .starting), .none)
    }

    func testRunningUsesSolidMarkWithoutBadge() {
        XCTAssertEqual(MenuBarMark.markOpacity(.running), 1.0, accuracy: 0.001)
        XCTAssertEqual(MenuBarMark.badge(for: .running), .none)
    }

    func testWaitingHumanUsesSolidMarkWithDotBadge() {
        XCTAssertEqual(MenuBarMark.markOpacity(.waitingHuman), 1.0, accuracy: 0.001)
        XCTAssertEqual(MenuBarMark.badge(for: .waitingHuman), .dot)
    }

    func testObservingUsesSolidMarkWithoutBadge() {
        XCTAssertEqual(MenuBarMark.markOpacity(.observing), 1.0, accuracy: 0.001)
        XCTAssertEqual(MenuBarMark.badge(for: .observing), .none)
    }

    func testErrorUsesHalfMarkWithExclamationBadge() {
        XCTAssertEqual(MenuBarMark.markOpacity(.error), 0.45, accuracy: 0.001)
        XCTAssertEqual(MenuBarMark.badge(for: .error), .exclamation)
    }
}
