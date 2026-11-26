import XCTest
@testable import StandKit



final class SettingsWindowMetricsTests: XCTestCase {



    func testRegularScreenUsesRegularHeight() {
        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: 1200), 1120)
        XCTAssertEqual(SettingsWindowMetrics.minContentHeight(screenHeight: 1200), 505)
    }


    func testSmallScreenCapsHeight() {

        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: 700), 620)
        XCTAssertEqual(SettingsWindowMetrics.minContentHeight(screenHeight: 700), 505)
    }


    func testTinyScreenShrinksBothBounds() {
        let maxHeight = SettingsWindowMetrics.maxContentHeight(screenHeight: 300)
        let minHeight = SettingsWindowMetrics.minContentHeight(screenHeight: 300)
        XCTAssertLessThanOrEqual(maxHeight, 220)
        XCTAssertEqual(minHeight, maxHeight)
        XCTAssertGreaterThanOrEqual(maxHeight, 200)
    }


    func testMissingScreenFallsBackToRegular() {
        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: 0), 505)
        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: -100), 505)
        XCTAssertEqual(SettingsWindowMetrics.minContentHeight(screenHeight: 0), 505)
    }
}
