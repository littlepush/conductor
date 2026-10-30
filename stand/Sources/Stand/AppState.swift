import Foundation

/// stand 的运行状态。菜单栏图标与面板状态行都从这里取三态图标。
///
/// P1 只有静态展示，状态固定在「已停止」；P2 接入托管后由 Supervisor 驱动切换。
enum StandStatus: String, CaseIterable {
    /// 已停止：灰色空心圆
    case stopped
    /// 运行中：实心圆
    case running
    /// 有任务等待人工输入：带标记的圆
    case waitingHuman

    /// 菜单栏图标用的 SF Symbol 名
    var iconName: String {
        switch self {
        case .stopped:
            return "circle"
        case .running:
            return "circle.fill"
        case .waitingHuman:
            return "exclamationmark.circle.fill"
        }
    }

    /// 面板状态行显示的文字
    var label: String {
        switch self {
        case .stopped:
            return "已停止"
        case .running:
            return "运行中"
        case .waitingHuman:
            return "等待人工输入"
        }
    }
}

/// 应用级状态。用 ObservableObject 是为了让 SwiftUI 在状态变化时自动刷新图标与面板。
final class StandAppState: ObservableObject {
    /// 当前状态。P1 无托管逻辑，恒为已停止。
    @Published var status: StandStatus = .stopped
}
