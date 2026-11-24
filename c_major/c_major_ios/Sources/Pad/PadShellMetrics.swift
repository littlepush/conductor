import Foundation
import CoreGraphics

/// The iPad shell's measurements and layout rules, matching the desktop web
/// S2 spec (`designs/web/navigation.md`, `ConsoleShell.module.css`): the
/// left bar is 264 pt and collapses to 52 pt, the right bar is 296 pt and
/// collapses to 48 pt, the message column tops out at 800 pt, and the file
/// drawer covers from the right at 720 pt. Bar switching animates in
/// 180 ms (design §3.3); the web has no width transition, the native shell
/// adds exactly this one.
enum PadShellMetrics {
    static let topBarHeight: CGFloat = 50
    /// The three column headers sit on one line below the top bar.
    static let columnHeaderHeight: CGFloat = 48
    static let leftBarExpanded: CGFloat = 264
    static let leftBarCollapsed: CGFloat = 52
    static let rightBarExpanded: CGFloat = 296
    static let rightBarCollapsed: CGFloat = 48
    static let contentMaxWidth: CGFloat = 800
    /// Bar collapse/expand duration in seconds (design: 180 ms).
    static let barAnimationDuration: TimeInterval = 0.18
    /// The file drawer's width (web S2.6); capped by the shell width.
    static let fileDrawerWidth: CGFloat = 720
    /// The bottom terminal panel's height (web S2.12).
    static let terminalPanelHeight: CGFloat = 280
    /// The settings left navigation's width (web S3).
    static let settingsNavWidth: CGFloat = 224

    /// The center column's content width. It is always computed against
    /// BOTH bars expanded, so collapsing a bar only adds whitespace and the
    /// reading position never moves (design §3.3 / web: collapsing side
    /// panels never resizes the content column).
    static func centerColumnWidth(totalWidth: CGFloat) -> CGFloat {
        let expandedMain = totalWidth - leftBarExpanded - rightBarExpanded
        return min(contentMaxWidth, max(0, expandedMain))
    }

    /// Minimum main-area width that still keeps the three columns readable.
    /// Below it (Split View slide-over, a tiny Stage Manager window) the
    /// shell hands over to the iPhone page navigation (design §3.3).
    static let threeColumnMinimumTotalWidth: CGFloat = 740

    /// The layout policy for narrow windows: under the minimum width the
    /// three-column shell is replaced by the iPhone navigation structure.
    /// (The horizontal size class is checked separately by the view; this
    /// policy only sees the pixel width.)
    static func prefersThreeColumns(totalWidth: CGFloat) -> Bool {
        totalWidth >= threeColumnMinimumTotalWidth
    }

    /// The file drawer's on-screen width: 720 pt, capped by the shell width
    /// minus the collapsed left rail so the rail's expand button stays
    /// reachable behind the scrim.
    static func fileDrawerWidth(shellWidth: CGFloat) -> CGFloat {
        min(fileDrawerWidth, max(0, shellWidth - leftBarCollapsed))
    }
}

/// Width rules for the iPad's first connection form. The 640 pt maximum is
/// specific to this screen; the 24 pt inset follows iPad settings spacing.
enum PadFirstConnectionMetrics {
    static let contentMaxWidth: CGFloat = 640
    static let horizontalInset: CGFloat = 24
    static let splitLayoutMinimumWidth: CGFloat = 900
    static let splitHorizontalInset: CGFloat = 120
    static let splitColumnGap: CGFloat = 70
    static let splitFormWidth: CGFloat = 480

    /// Keeps the form centered and readable without clipping narrow windows.
    static func contentWidth(totalWidth: CGFloat) -> CGFloat {
        min(contentMaxWidth, max(0, totalWidth - (horizontalInset * 2)))
    }
}
