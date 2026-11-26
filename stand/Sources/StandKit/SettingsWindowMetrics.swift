import Foundation








public enum SettingsWindowMetrics {


    public static let contentWidth: CGFloat = 460


    public static let regularContentHeight: CGFloat = 505


    static let reservedVertical: CGFloat = 80



    public static func maxContentHeight(screenHeight: CGFloat) -> CGFloat {
        let cap = screenHeight - reservedVertical
        guard cap > 0 else { return regularContentHeight }
        return max(cap, 200)
    }


    public static func minContentHeight(screenHeight: CGFloat) -> CGFloat {
        min(regularContentHeight, maxContentHeight(screenHeight: screenHeight))
    }
}
