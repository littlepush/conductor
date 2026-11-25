import CoreGraphics
import Foundation

/// The iPad workspace measurements from the Campus iPad boards. At the
/// standard 1,194 pt width, the column boundaries are x=200 and x=956.
/// Collapsing a side column changes only the free space around the reading
/// column; its width continues to use the two expanded column widths.
enum PadShellMetrics {
    /// Each column owns its header. There is no workspace-wide top bar.
    static let columnHeaderHeight: CGFloat = 48
    static let leftBarExpanded: CGFloat = 200
    static let leftBarCollapsed: CGFloat = 52
    static let rightBarExpanded: CGFloat = 238
    static let rightBarCollapsed: CGFloat = 48
    static let contentMaxWidth: CGFloat = 800
    /// Bar collapse/expand duration in seconds (design: 180 ms).
    static let barAnimationDuration: TimeInterval = 0.18
    /// The file drawer's width (web S2.6); capped by the shell width.
    static let fileDrawerWidth: CGFloat = 720
    /// The Campus file drawer reserves 200 pt for the tree.
    static let fileDrawerTreeWidth: CGFloat = 200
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

    struct ReadingFrame: Equatable {
        let minX: CGFloat
        let width: CGFloat

        var maxX: CGFloat { minX + width }
    }

    /// The reading column frame in workspace coordinates. Its fixed width is
    /// centered between the currently visible side-column edges.
    static func readingFrame(
        totalWidth: CGFloat,
        leftCollapsed: Bool,
        rightCollapsed: Bool
    ) -> ReadingFrame {
        let leftWidth = leftCollapsed ? leftBarCollapsed : leftBarExpanded
        let rightWidth = rightCollapsed ? rightBarCollapsed : rightBarExpanded
        let availableWidth = max(0, totalWidth - leftWidth - rightWidth)
        let width = min(centerColumnWidth(totalWidth: totalWidth), availableWidth)
        let inset = max(0, (availableWidth - width) / 2)
        return ReadingFrame(minX: leftWidth + inset, width: width)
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

    /// Compact horizontal size classes always use page navigation, even if
    /// the reported window width is temporarily larger during rotation.
    static func prefersThreeColumns(
        totalWidth: CGFloat,
        horizontalSizeClassIsCompact: Bool
    ) -> Bool {
        !horizontalSizeClassIsCompact && prefersThreeColumns(totalWidth: totalWidth)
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
    /// iPadOS places window controls over the leading edge of a compact
    /// window. First launch hides the navigation bar, so the form supplies
    /// this space before its title instead.
    static let compactWindowTopInset: CGFloat = 44
    static let splitLayoutMinimumWidth: CGFloat = 900
    static let splitHorizontalInset: CGFloat = 120
    static let splitColumnGap: CGFloat = 70
    static let splitFormWidth: CGFloat = 480
    static let splitMarkLeadingInset: CGFloat = 16
    static let splitMarkSize: CGFloat = 108
    static let splitMarkFrameSize: CGFloat = 120
    static let splitMarkVerticalOffset: CGFloat = -5
    static let splitBrandTextLeadingInset: CGFloat = 20
    static let splitBrandTitleVerticalOffset: CGFloat = 12
    static let splitBrandDescriptionVerticalOffset: CGFloat = 18
    static let splitBrandVerticalOffset: CGFloat = -110
    static let splitFormHorizontalOffset: CGFloat = -3
    static let splitFormVerticalOffset: CGFloat = -9

    /// Keeps the form centered and readable without clipping narrow windows.
    static func contentWidth(totalWidth: CGFloat) -> CGFloat {
        min(contentMaxWidth, max(0, totalWidth - (horizontalInset * 2)))
    }
}
