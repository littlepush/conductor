import Foundation

/// 设置窗口的内容尺寸计算（纯函数，便于单元测试）。
/// 背景（2026-11-06 设置窗口超高回归）：窗口高度此前完全跟随 SwiftUI 内容
/// 真实高度撑开、没有任何上限，表单区块增多后（新增 Session Title LLM 区块）
/// 窗口比屏幕高，底部的「应用 / 还原」按钮被顶出屏幕外点不到。
/// 收敛规则：内容高度上限 = 屏幕可用高度（去掉菜单栏与 Dock 后的可见区域）
/// 减去标题栏与安全边距；窗口按内容真实高度撑开，但不超过这个上限，
/// 超出部分由表单区域内部滚动承担（按钮行在滚动区外，始终可见可点）。
public enum SettingsWindowMetrics {

    /// 窗口内容宽度（历史约定值，不动）
    public static let contentWidth: CGFloat = 460

    /// 无滚动时的常规内容高度（此前的初始值 / 最小值）
    public static let regularContentHeight: CGFloat = 505

    /// 屏幕可用高度里预留给标题栏与上下安全边距的部分
    static let reservedVertical: CGFloat = 80

    /// 内容高度上限：屏幕可用高度减去预留量；拿不到屏幕信息时退回常规高度。
    /// screenHeight 参数传 NSScreen.visibleFrame.height。
    public static func maxContentHeight(screenHeight: CGFloat) -> CGFloat {
        let cap = screenHeight - reservedVertical
        guard cap > 0 else { return regularContentHeight }
        return max(cap, 200) // 极小屏幕下也给一个最低可用的窗口高度
    }

    /// 内容高度下限：不超过上限（极小屏幕时跟随上限收缩，避免最小值本身超屏）
    public static func minContentHeight(screenHeight: CGFloat) -> CGFloat {
        min(regularContentHeight, maxContentHeight(screenHeight: screenHeight))
    }
}
