import AppKit
import SwiftUI

/// 设置窗口在用的品牌色令牌（UI 迭代计划 §4.3；菜单是系统原生渲染，不用 Palette）。
///
/// 取值只来自 `designs/web/design-tokens.md` 的两套皮肤，禁止取新值：
/// - 浅色（系统亮色外观）对齐 paper 皮肤；
/// - 深色（系统深色外观）对齐 terminal 皮肤。
///
/// 用 NSColor 的 dynamicProvider 做明暗映射，系统切换外观时自动换色；
/// 其余文字 / 背景一律用系统语义色（primary / secondary / 材质），不在这里定义。
enum Palette {
    /// 主强调：主按钮、provider 胶囊文字、logo 点缀
    static let accent = color(light: 0x0E7A3D, dark: 0x4AFF8A)
    /// 强调色的浅色底：provider 胶囊底色
    static let accentSoft = color(light: 0xDDEEDD, dark: 0x16301F)
    /// 运行状态圆点（ok：在线、成功）
    static let ok = color(light: 0x1D8A4C, dark: 0x4AFF8A)
    /// 等待人工状态（warn：人工请求）
    static let warn = color(light: 0xB06900, dark: 0xFFB84A)
    /// 错误状态（err：失败、danger）
    static let err = color(light: 0xC23A3A, dark: 0xFF5F5F)

    /// 按系统外观切换的颜色：浅色取 paper 取值，深色取 terminal 取值
    private static func color(light: UInt32, dark: UInt32) -> Color {
        let dynamic = NSColor(name: nil) { appearance in
            // darkAqua 之外的取值（如 vibrancy 外观）按浅色处理，与系统控件行为一致
            let isDark = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            return isDark ? Self.nsColor(dark) : Self.nsColor(light)
        }
        return Color(nsColor: dynamic)
    }

    /// 0xRRGGBB → NSColor（sRGB）
    private static func nsColor(_ rgb: UInt32) -> NSColor {
        NSColor(
            srgbRed: CGFloat((rgb >> 16) & 0xFF) / 255,
            green: CGFloat((rgb >> 8) & 0xFF) / 255,
            blue: CGFloat(rgb & 0xFF) / 255,
            alpha: 1
        )
    }
}
