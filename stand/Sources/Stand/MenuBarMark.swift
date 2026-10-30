import AppKit
import SwiftUI

/// 菜单栏剪影图标的渲染入口。
///
/// 图形来源是 Bundle 里的 MenuBarMark.pdf（conductor-mark.svg 的矢量导出，纯黑）。
/// 每种状态在这里实时合成一张 template 图：透明度表达可用性，右上角角标表达
/// 「需要注意 / 需要处理」。整图保持 template（纯黑 + alpha），深浅菜单栏由系统
/// 自动反色，所以角标不用彩色（计划文档 §4.2）。
enum MenuBarMark {
    /// 合成图缓存：状态数固定且很少，字典足够；访问都在主线程
    private static var cache: [StandStatus: NSImage] = [:]
    /// 无角标剪影的缓存（面板头部与空态共用一张图，UI-1 审阅：没必要每次重绘）
    private static var plainCache: NSImage?

    /// 不带角标的剪影（template），供面板按 foregroundStyle 着色
    static func plainImage() -> NSImage {
        if let plainCache { return plainCache }
        let image = makeTemplateImage { mark in
            mark.draw(in: markRect)
        }
        plainCache = image
        return image
    }

    /// 菜单栏用的状态合成图（template）：透明度按状态，角标按状态
    static func statusImage(for status: StandStatus) -> NSImage {
        if let cached = cache[status] { return cached }
        let image = makeTemplateImage { mark in
            mark.draw(in: markRect, from: .zero, operation: .sourceOver, fraction: markOpacity(status))
            switch badge(for: status) {
            case .none:
                break
            case .dot:
                drawDotBadge()
            case .exclamation:
                drawExclamationBadge()
            }
        }
        cache[status] = image
        return image
    }

    // MARK: - 合成参数（计划文档 §4.2 状态表）

    private static let markRect = NSRect(x: 0, y: 0, width: 18, height: 18)

    /// 剪影透明度：实色 = 服务可用；半透 = 过渡或需要处理；最淡 = 已停止。
    /// 可见性放宽到内部级：六状态映射由 MenuBarMarkTests 逐条断言（UI-1 审阅意见）
    static func markOpacity(_ status: StandStatus) -> CGFloat {
        switch status {
        case .running, .waitingHuman, .observing:
            return 1.0
        case .starting, .error:
            return 0.45
        case .stopped:
            return 0.30
        }
    }

    /// 角标形态。可见性放宽到内部级：与 markOpacity 一起被六状态断言测试覆盖
    enum Badge {
        case none
        /// 等待人工输入：右上角实心小圆点（约 4pt）
        case dot
        /// 错误（例如端口被占用）：右上角圆内叹号
        case exclamation
    }

    static func badge(for status: StandStatus) -> Badge {
        switch status {
        case .waitingHuman:
            return .dot
        case .error:
            return .exclamation
        case .stopped, .starting, .running, .observing:
            return .none
        }
    }

    // MARK: - 绘制

    /// 在 18×18 画布上绘制内容并包成 template 图
    private static func makeTemplateImage(_ draw: (NSImage) -> Void) -> NSImage {
        let image = NSImage(size: markRect.size)
        image.lockFocus()
        draw(loadMark())
        image.unlockFocus()
        image.isTemplate = true
        return image
    }

    /// 图标资产缺失或损坏等于菜单栏没有图标，属于打包事故，必须大声失败（fatalError），
    /// 不能静默画个空白图标让状态不可见
    private static func loadMark() -> NSImage {
        guard let url = Bundle.module.url(forResource: "MenuBarMark", withExtension: "pdf") else {
            fatalError("MenuBarMark.pdf 没有打进包：请检查 Package.swift 的 resources 声明与 build-app.sh 的 Stand_Stand.bundle 拷贝")
        }
        guard let image = NSImage(contentsOf: url) else {
            fatalError("MenuBarMark.pdf 读不出来：图标资产已损坏，请重跑 stand/scripts/make-icons.sh 重新生成")
        }
        return image
    }

    /// 等待人工角标：直径 4pt 实心圆，贴右上角
    private static func drawDotBadge() {
        let path = NSBezierPath(
            ovalIn: NSRect(x: 18 - 2.4 - 2.0, y: 18 - 2.4 - 2.0, width: 4.0, height: 4.0)
        )
        NSColor.black.setFill()
        path.fill()
    }

    /// 错误角标：实心圆 + 内部用 evenOdd 挖掉叹号形状（bar + 圆点），
    /// 保持纯黑 template，叹号镂空处透出菜单栏底色
    private static func drawExclamationBadge() {
        let badge = NSBezierPath()
        badge.appendOval(in: NSRect(x: 18 - 3.4 - 3.4, y: 18 - 3.4 - 3.4, width: 6.8, height: 6.8))
        let bar = NSBezierPath(roundedRect: NSRect(x: 18 - 3.4 - 0.5, y: 18 - 3.4 + 0.6, width: 1.0, height: 2.4), xRadius: 0.5, yRadius: 0.5)
        badge.append(bar)
        badge.appendOval(in: NSRect(x: 18 - 3.4 - 0.65, y: 18 - 3.4 - 1.3, width: 1.3, height: 1.3))
        badge.windingRule = .evenOdd
        NSColor.black.setFill()
        badge.fill()
    }
}

// MARK: - SwiftUI 便捷入口

extension MenuBarMark {
    /// 菜单栏 label 用的状态图标 Image
    static func labelImage(for status: StandStatus) -> Image {
        Image(nsImage: statusImage(for: status))
    }

    /// 面板状态行用的剪影 Image（template，由 foregroundStyle 着色）
    static func plainLabelImage() -> Image {
        Image(nsImage: plainImage())
    }
}
