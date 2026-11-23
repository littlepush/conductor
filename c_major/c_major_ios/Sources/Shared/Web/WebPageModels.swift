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

    /// The label the page switcher and the title bar show.
    var displayTitle: String {
        if let title, !title.isEmpty { return title }
        return url.host ?? url.absoluteString
    }
}

/// Pure geometry for the collapsed page's floating button (design §4.4):
/// the button drags anywhere inside the safe area and always settles on
/// the nearest vertical edge — it never parks over the top navigation or
/// the bottom input area.
enum FloatingButtonLayout {
    /// The button's side; round, so width and height match. Meets the 44 pt
    /// minimum touch target.
    static let side: CGFloat = 44
    /// Extra breathing room between the button and the safe-area edge.
    static let edgePadding: CGFloat = 8

    /// Brings a center point back inside the safe area after rotation,
    /// Split View resizes or a drag that overshoots the edges.
    static func clamp(point: CGPoint, in bounds: CGRect) -> CGPoint {
        let radius = side / 2
        let minX = bounds.minX + radius
        let maxX = bounds.maxX - radius
        let minY = bounds.minY + radius
        let maxY = bounds.maxY - radius
        // Degenerate containers (the button is bigger than the view) keep
        // the point centered instead of fighting the math.
        if minX > maxX { return CGPoint(x: bounds.midX, y: min(max(point.y, minY), maxY)) }
        if minY > maxY { return CGPoint(x: min(max(point.x, minX), maxX), y: bounds.midY) }
        return CGPoint(
            x: min(max(point.x, minX), maxX),
            y: min(max(point.y, minY), maxY)
        )
    }

    /// The resting spot on the nearest vertical edge, keeping the dragged
    /// vertical position (design §4.4: 贴边 — the button hugs an edge).
    /// A container too narrow to hug an edge keeps the button centered
    /// horizontally instead.
    static func snapped(point: CGPoint, in bounds: CGRect) -> CGPoint {
        let radius = side / 2
        let clamped = clamp(point: point, in: bounds)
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
    static func defaultPoint(in bounds: CGRect) -> CGPoint {
        snapped(
            point: CGPoint(x: bounds.maxX, y: bounds.midY / 1.5),
            in: bounds
        )
    }

    /// Re-clamps an existing position against new container bounds —
    /// rotation and Split View changes keep the point near where it was
    /// (design §4.4: 横竖屏和分屏变化时重新限制其位置).
    static func reclamped(point: CGPoint, in bounds: CGRect) -> CGPoint {
        snapped(point: point, in: bounds)
    }
}
