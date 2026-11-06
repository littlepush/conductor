import XCTest
@testable import StandKit

/// SettingsWindowMetrics 的单元测试：窗口高度按屏幕可用高度收敛，
/// 超出部分由表单区域内部滚动承担（按钮行始终可见可点）。
final class SettingsWindowMetricsTests: XCTestCase {

    // 常规屏幕（可用高度远大于常规内容高度）：上限 = 屏幕可用高度减预留量，
    // 下限 = 常规内容高度（窗口按内容撑开时不超过上限）
    func testRegularScreenUsesRegularHeight() {
        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: 1200), 1120)
        XCTAssertEqual(SettingsWindowMetrics.minContentHeight(screenHeight: 1200), 505)
    }

    // 小屏幕：上限跟着屏幕收缩（预留标题栏与安全边距）
    func testSmallScreenCapsHeight() {
        // 可见高度 700（如 13 寸外接或缩放分辨率）：上限 700 - 80 = 620
        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: 700), 620)
        XCTAssertEqual(SettingsWindowMetrics.minContentHeight(screenHeight: 700), 505)
    }

    // 极小屏幕：下限跟随上限收缩，两个值都不超屏；且始终保底 200
    func testTinyScreenShrinksBothBounds() {
        let maxHeight = SettingsWindowMetrics.maxContentHeight(screenHeight: 300)
        let minHeight = SettingsWindowMetrics.minContentHeight(screenHeight: 300)
        XCTAssertLessThanOrEqual(maxHeight, 220)
        XCTAssertEqual(minHeight, maxHeight)
        XCTAssertGreaterThanOrEqual(maxHeight, 200)
    }

    // 非法输入（屏幕高度为 0 / 负值，拿不到屏幕信息时传入）：退回常规高度
    func testMissingScreenFallsBackToRegular() {
        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: 0), 505)
        XCTAssertEqual(SettingsWindowMetrics.maxContentHeight(screenHeight: -100), 505)
        XCTAssertEqual(SettingsWindowMetrics.minContentHeight(screenHeight: 0), 505)
    }
}
