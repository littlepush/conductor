import CoreGraphics
import Foundation

/// Which tapped message links open inside the app (design §4.4): only
/// `http`/`https` links become in-app web pages; file-shaped links go to
/// the content page and everything else keeps the system behavior.
enum WebLinkRouter {
    /// True when the URL should open in the in-app web container.
    static func opensInApp(_ url: URL) -> Bool {
        let scheme = url.scheme?.lowercased()
        return scheme == "http" || scheme == "https"
    }
}

/// One in-app web page's state (design §6.1 `webPages`). The records live
/// only in memory — WebKit keeps the site's cookies and storage in the
/// persistent data store, and the app promises nothing about restoring
/// instances after a restart.
struct WebPageState: Identifiable, Equatable {
    /// Stable identity for the pooled `WKWebView` instance behind the page.
    let id: UUID
    /// The page's current address: the opened URL, updated when the user
    /// follows links inside the page.
    var url: URL
    /// The site-reported title; the URL host fills in before the site
    /// reports one.
    var title: String?
    /// True between `didStartProvisionalNavigation` and its terminal
    /// delegate callback.
    var isLoading: Bool = false
    /// The failed navigation's message; non-nil shows the retry view.
    var errorMessage: String? = nil
    /// Bumped on retry; the representable reloads when it sees a new value.
    var reloadToken: Int = 0
    /// Navigation availability reported by the pooled web view. Keeping it
    /// with the page makes the bottom toolbar update when pages switch.
    var canGoBack = false
    var canGoForward = false

    /// The label the page switcher and the title bar show.
    var displayTitle: String {
        if let title, !title.isEmpty { return title }
        return url.host ?? url.absoluteString
    }
}

/// Responsive layout for the web reader. Regular iPad windows keep the
/// session visible beside the page; compact windows and an explicitly
/// expanded page use the full available width.
enum WebReaderLayout {
    static let pairedMinimumWidth: CGFloat = 900
    static let pairedReaderMinimumWidth: CGFloat = 520
    /// The 1194 pt Campus boards reserve 605 pt for the native app and
    /// 589 pt for the web reader.
    static let pairedReaderMaximumWidth: CGFloat = 589

    static func supportsPairedLayout(width: CGFloat, allowsPairedLayout: Bool) -> Bool {
        allowsPairedLayout && width >= pairedMinimumWidth
    }

    static func usesPairedLayout(
        width: CGFloat,
        fullScreen: Bool,
        allowsPairedLayout: Bool
    ) -> Bool {
        supportsPairedLayout(width: width, allowsPairedLayout: allowsPairedLayout) && !fullScreen
    }

    static func readerWidth(
        totalWidth: CGFloat,
        fullScreen: Bool,
        allowsPairedLayout: Bool
    ) -> CGFloat {
        guard usesPairedLayout(
            width: totalWidth,
            fullScreen: fullScreen,
            allowsPairedLayout: allowsPairedLayout
        ) else {
            return totalWidth
        }
        return min(
            pairedReaderMaximumWidth,
            max(pairedReaderMinimumWidth, totalWidth * 0.5)
        )
    }
}

enum BrowserControlMetrics {
    static let toolbarHeight: CGFloat = 52
    static let closeSurfaceSide: CGFloat = 32
    static let minimizeSurfaceWidth: CGFloat = 91
    static let minimizeSurfaceHeight: CGFloat = 32
    static let floatingCanvasSide: CGFloat = 54
    static let floatingSurfaceSide: CGFloat = 44
    static let floatingBadgeSide: CGFloat = 16
}

/// Pure geometry for the collapsed page's floating button (design §4.4):
/// the button drags anywhere inside the safe area and always settles on
/// the nearest vertical edge — and it never rests over the app's top bar
/// row or over the console's pinned bottom controls. The safe area alone
/// does not exclude those in-app controls, so the resting spots clamp
/// against keep-clear bands instead (design §4.4: the button must not
/// cover sending, human answering or the system navigation).
enum FloatingButtonLayout {
    /// The component board uses a 54 pt canvas around a 44 pt visible
    /// circle, leaving room for its outline, shadow and page-count badge.
    static let side = BrowserControlMetrics.floatingCanvasSide
    static let edgePadding: CGFloat = 0
    /// The band below the safe-area top that stays button-free: the
    /// underlying app's bar row (back, files, terminal) is 44 pt tall
    /// right under the safe top, plus a margin.
    static let topKeepClear: CGFloat = 56
    /// The default band above the safe-area bottom that stays button-free.
    /// The console reports its real pinned-stack height at runtime and the
    /// store raises the band to cover it — a fixed constant alone cannot
    /// guarantee clearance when the queue bar, the human-request banner
    /// and the composer stack taller than the default.
    static let bottomKeepClear: CGFloat = 160

    /// Brings a center point back inside the safe area — minus the two
    /// keep-clear bands — after rotation, Split View resizes or a drag
    /// that overshoots the edges. `bottomKeepClear` lets the caller raise
    /// the bottom band to the console's measured pinned-stack height.
    static func clamp(
        point: CGPoint,
        in bounds: CGRect,
        bottomKeepClear: CGFloat = FloatingButtonLayout.bottomKeepClear
    ) -> CGPoint {
        let radius = side / 2
        let minX = bounds.minX + radius
        let maxX = bounds.maxX - radius
        let minY = bounds.minY + radius + topKeepClear
        let maxY = bounds.maxY - radius - bottomKeepClear
        var x = min(max(point.x, minX), maxX)
        var y = min(max(point.y, minY), maxY)
        // Degenerate containers (the button or the keep-clear bands are
        // bigger than the view) keep the point centered instead of
        // fighting the math.
        if minX > maxX { x = bounds.midX }
        if minY > maxY { y = bounds.midY }
        return CGPoint(x: x, y: y)
    }

    /// The resting spot on the nearest vertical edge — the button hugs an
    /// edge (design §4.4) — keeping the dragged vertical position. A
    /// container too narrow to hug an edge keeps the button centered
    /// horizontally instead.
    static func snapped(
        point: CGPoint,
        in bounds: CGRect,
        bottomKeepClear: CGFloat = FloatingButtonLayout.bottomKeepClear
    ) -> CGPoint {
        let radius = side / 2
        let clamped = clamp(point: point, in: bounds, bottomKeepClear: bottomKeepClear)
        let leftX = bounds.minX + radius + edgePadding
        let rightX = bounds.maxX - radius - edgePadding
        let x: CGFloat
        if leftX > rightX {
            x = bounds.midX
        } else {
            x = abs(clamped.x - leftX) <= abs(clamped.x - rightX) ? leftX : rightX
        }
        return CGPoint(x: x, y: clamped.y)
    }

    /// The default spot when the first page collapses and the user has not
    /// dragged the button yet: right edge, about a third down — clear of
    /// the top bar and of the composer area that sits at the bottom.
    static func defaultPoint(
        in bounds: CGRect,
        bottomKeepClear: CGFloat = FloatingButtonLayout.bottomKeepClear
    ) -> CGPoint {
        snapped(
            point: CGPoint(x: bounds.maxX, y: bounds.midY / 1.5),
            in: bounds,
            bottomKeepClear: bottomKeepClear
        )
    }

    /// Re-clamps an existing position against new container bounds —
    /// rotation and Split View changes keep the point near where it was
    /// (design §4.4: re-clamp on rotation and Split View changes).
    static func reclamped(
        point: CGPoint,
        in bounds: CGRect,
        bottomKeepClear: CGFloat = FloatingButtonLayout.bottomKeepClear
    ) -> CGPoint {
        snapped(point: point, in: bounds, bottomKeepClear: bottomKeepClear)
    }
}
