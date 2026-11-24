import Combine
import Foundation
import WebKit

/// How the pooled web view reports its progress back to the page state.
/// The events mirror the `WKNavigationDelegate` callbacks the app cares
/// about; certificate problems arrive here as ordinary failures because
/// the app never overrides the default server-trust decision.
enum WebPageEvent {
    /// A main-frame navigation is being considered. The URL comes from
    /// `navigationAction.request` — the exact address being attempted,
    /// recorded before the load starts, so a failure before the first
    /// commit (offline, bad certificate) still retries the right address.
    /// (`webView.url` is the currently shown page and cannot identify the
    /// attempt.) New-window requests report a nil target frame and never
    /// produce this event; the createWebViewWith callback owns them.
    case attempted(url: URL?)
    /// The provisional navigation began; loading state starts here.
    case started
    case committed(url: URL?, title: String?)
    case finished(title: String?)
    case failed(message: String)
    case navigationState(canGoBack: Bool, canGoForward: Bool)
}

/// One pooled `WKWebView` entry: the instance plus the delegate object
/// that bridges its callbacks to the store. The entry — not the SwiftUI
/// representable — owns the bridge, so the same web view keeps reporting
/// while the overlay is collapsed and its representable is gone.
private final class PooledWebViewEntry: NSObject {
    let webView: WKWebView
    let bridge: WebPageEventBridge
    /// The last reload token the web view actually applied; the
    /// representable compares it with the page state on each update.
    var appliedReloadToken: Int = 0

    init(webView: WKWebView, bridge: WebPageEventBridge) {
        self.webView = webView
        self.bridge = bridge
    }
}

/// The `WKNavigationDelegate` that turns web view callbacks into store
/// events. Held strongly by the pool entry, weakly referencing the store.
final class WebPageEventBridge: NSObject, WKNavigationDelegate, WKUIDelegate {
    weak var store: WebPageStore?
    let pageID: UUID

    init(pageID: UUID, store: WebPageStore) {
        self.pageID = pageID
        self.store = store
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        // Only a navigation into this web view's own main frame defines
        // what this page is about to show — record its request address
        // before the load starts, then let every navigation proceed.
        // New-window requests (`target="_blank"`) report a nil target
        // frame (WKNavigationAction.targetFrame); treating them as
        // main-frame attempts here would rewrite the current page's
        // address, and the createWebViewWith callback would then find the
        // new URL already recorded and skip adding the page. They are
        // handled exclusively by the createWebViewWith callback below.
        if navigationAction.targetFrame?.isMainFrame == true {
            store?.handleEvent(.attempted(url: navigationAction.request.url), pageID: pageID)
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        store?.handleEvent(.started, pageID: pageID)
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        store?.handleEvent(.committed(url: webView.url, title: webView.title), pageID: pageID)
        reportNavigationState(webView)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        store?.handleEvent(.finished(title: webView.title), pageID: pageID)
        reportNavigationState(webView)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        reportFailure(error)
    }

    func webView(
        _ webView: WKWebView,
        didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        reportFailure(error)
    }

    private func reportFailure(_ error: Error) {
        // Cancelled loads (the user closed the page or navigated away)
        // are not failures — the view is going away either way.
        let isCancelled = (error as NSError).code == NSURLErrorCancelled
            && (error as NSError).domain == NSURLErrorDomain
        if isCancelled { return }
        store?.handleEvent(.failed(message: error.localizedDescription), pageID: pageID)
    }

    private func reportNavigationState(_ webView: WKWebView) {
        store?.handleEvent(
            .navigationState(canGoBack: webView.canGoBack, canGoForward: webView.canGoForward),
            pageID: pageID
        )
    }

    /// A new-window request (`target="_blank"`) is a new link: it gets
    /// its own page record and comes to the front, while the page the
    /// user was reading keeps its instance (design §4.4 — new links
    /// never silently overwrite an open page). The store's own initial
    /// load brings the new page's content in; no popup web view needed.
    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url {
            store?.open(url: url)
        }
        return nil
    }

    /// The app never implements a server-trust override: invalid
    /// certificates fail through `didFailProvisionalNavigation` and the
    /// page shows retry and close (design §4.4).
}

/// The in-app web pages (design §4.4, §6.1 `webPages`). One store lives in
/// `AppServices` for the app's lifetime; it keeps the page records and the
/// pooled `WKWebView` instances in memory only — cookies and site data
/// persist through WebKit's default data store, and instances are not
/// restored after a restart.
///
/// Collapse keeps the active page's instance alive and shows the floating
/// button; expanding re-attaches the same instance without reloading, so
/// scroll position and login state survive the round trip. A new link
/// always opens a new page — it never silently replaces an existing one.
@MainActor
final class WebPageStore: ObservableObject {
    /// The open pages, oldest first.
    @Published private(set) var pages: [WebPageState] = []
    /// The page the expanded container (or the floating button) shows.
    @Published private(set) var activePageID: UUID? = nil
    /// True when the container is hidden and only the floating button
    /// shows. The active page stays set so restore reopens it.
    @Published var isCollapsed = false
    /// Regular-width readers open beside the app by default. This flag is
    /// set only when the user asks the reader to fill the window.
    @Published var isFullScreen = false
    /// The floating button's center in window coordinates; nil until the
    /// overlay places it the first time.
    @Published var floatingButtonPoint: CGPoint? = nil

    /// The pooled web view instances, keyed by page id. Not published:
    /// SwiftUI reads instances through `webView(for:)` when the expanded
    /// container attaches them.
    private var pool: [UUID: PooledWebViewEntry] = [:]

    // MARK: - Opening and switching

    /// Opens a link: a page already showing the same URL comes back to
    /// the front; otherwise a new page opens (design §4.4 — new links
    /// must not silently overwrite existing pages). Either way the
    /// container expands.
    func open(url: URL) {
        if let existing = pages.last(where: { $0.url == url }) {
            activate(id: existing.id)
            return
        }
        let page = WebPageState(id: UUID(), url: url)
        pages.append(page)
        activePageID = page.id
        isCollapsed = false
    }

    /// Switches the container to one page and expands it (the switcher
    /// list's row tap).
    func activate(id: UUID) {
        guard pages.contains(where: { $0.id == id }) else { return }
        activePageID = id
        isCollapsed = false
    }

    /// Closes one page and drops its web view instance. Closing the
    /// active page brings the most recent remaining one to the front;
    /// closing the last page leaves no button behind.
    func close(id: UUID) {
        guard let index = pages.firstIndex(where: { $0.id == id }) else { return }
        pages.remove(at: index)
        pool.removeValue(forKey: id)?.webView.stopLoading()
        if activePageID == id {
            activePageID = pages.last?.id
            if activePageID == nil {
                isCollapsed = false
                isFullScreen = false
            }
        }
    }

    // MARK: - Collapse and restore

    /// Hides the container, keeping the active page's instance for the
    /// floating button to restore (design §4.4: collapse).
    func collapse() {
        guard activePageID != nil else { return }
        isCollapsed = true
    }

    /// Restores the collapsed container with the same page instance —
    /// no reload (design §4.4: restore the same web page instance).
    func expand() {
        guard activePageID != nil else { return }
        isCollapsed = false
    }

    func toggleFullScreen() {
        guard activePageID != nil else { return }
        isFullScreen.toggle()
    }

    func goBack() {
        guard let id = activePageID, let webView = pool[id]?.webView, webView.canGoBack else { return }
        webView.goBack()
    }

    func goForward() {
        guard let id = activePageID, let webView = pool[id]?.webView, webView.canGoForward else { return }
        webView.goForward()
    }

    func reloadActive() {
        guard let id = activePageID else { return }
        if let webView = pool[id]?.webView {
            webView.reload()
        } else {
            retryActive()
        }
    }

    /// Retries the active page's failed navigation: clears the error and
    /// bumps the reload token the representable watches.
    func retryActive() {
        guard let id = activePageID,
              let index = pages.firstIndex(where: { $0.id == id }) else { return }
        pages[index].errorMessage = nil
        pages[index].reloadToken += 1
    }

    // MARK: - Floating button placement

    /// The console's measured pinned bottom stack (queue bar,
    /// human-request banner, composer), reported by the console while it
    /// is on screen. The floating button's bottom band grows to cover it:
    /// a fixed band cannot guarantee clearance when those controls stack
    /// taller than the default (design §4.4).
    @Published var pinnedBottomControlsHeight: CGFloat = 0

    /// Stores the console's pinned-stack measurement; equal values drop
    /// out so layout passes do not churn publications.
    func reportPinnedBottomControlsHeight(_ height: CGFloat) {
        guard pinnedBottomControlsHeight != height else { return }
        pinnedBottomControlsHeight = height
    }

    /// The bottom band the resting button must stay above: the console's
    /// measured pinned stack when known, never below the layout default.
    var effectiveBottomKeepClear: CGFloat {
        max(FloatingButtonLayout.bottomKeepClear, pinnedBottomControlsHeight)
    }

    /// Places the button on its default spot the first time; afterwards
    /// keeps the user's position, only re-clamped into the safe area and
    /// the keep-clear bands.
    func placeFloatingButtonIfNeeded(in bounds: CGRect) {
        guard floatingButtonPoint == nil else {
            reclampFloatingButton(in: bounds)
            return
        }
        floatingButtonPoint = FloatingButtonLayout.defaultPoint(
            in: bounds,
            bottomKeepClear: effectiveBottomKeepClear
        )
    }

    /// Re-clamps after rotation, Split View resizes or a keep-clear band
    /// change (design §4.4).
    func reclampFloatingButton(in bounds: CGRect) {
        guard let point = floatingButtonPoint else { return }
        floatingButtonPoint = FloatingButtonLayout.reclamped(
            point: point,
            in: bounds,
            bottomKeepClear: effectiveBottomKeepClear
        )
    }

    /// The drag-release resting spot: nearest vertical edge, clamped into
    /// the safe area and the current keep-clear bands.
    func snapFloatingButton(point: CGPoint, in bounds: CGRect) {
        floatingButtonPoint = FloatingButtonLayout.snapped(
            point: point,
            in: bounds,
            bottomKeepClear: effectiveBottomKeepClear
        )
    }

    // MARK: - Web view pool

    /// The page's web view, creating it on first use. The configuration
    /// uses the persistent default data store — site logins survive app
    /// restarts — and injects nothing: podium credentials never reach a
    /// web page (design §4.4).
    func webView(for id: UUID) -> WKWebView {
        if let entry = pool[id] { return entry.webView }
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = WKWebsiteDataStore.default()
        let webView = WKWebView(frame: .zero, configuration: configuration)
        let bridge = WebPageEventBridge(pageID: id, store: self)
        webView.navigationDelegate = bridge
        webView.uiDelegate = bridge
        let entry = PooledWebViewEntry(webView: webView, bridge: bridge)
        pool[id] = entry
        if let page = pages.first(where: { $0.id == id }) {
            webView.load(URLRequest(url: page.url))
            entry.appliedReloadToken = page.reloadToken
        }
        return webView
    }

    /// The reload request the representable must apply in `updateUIView`,
    /// when the page's reload token is ahead of what the pooled web view
    /// has applied. Nil = nothing due (the common case — re-attaching a
    /// collapsed page must not reload). The pool entry is only consulted
    /// when it exists, so the retry path is testable without WebKit.
    func reloadRequestIfDue(pageID: UUID) -> URLRequest? {
        guard let index = pages.firstIndex(where: { $0.id == pageID }) else { return nil }
        let page = pages[index]
        if let entry = pool[pageID] {
            guard page.reloadToken != entry.appliedReloadToken else { return nil }
            entry.appliedReloadToken = page.reloadToken
        }
        return URLRequest(url: page.url)
    }

    // MARK: - Events from the web views

    /// Applies one web view callback to the page state. Unknown pages
    /// (closed while a load was in flight) drop the event.
    func handleEvent(_ event: WebPageEvent, pageID: UUID) {
        guard let index = pages.firstIndex(where: { $0.id == pageID }) else { return }
        switch event {
        case .attempted(let url):
            // Record the exact request address while the navigation is
            // being considered: a navigation that fails before the first
            // commit never reaches `committed`, and the retry button must
            // reload what the user just asked for. Loading state starts
            // only at `started`, so anchor jumps that never go provisional
            // do not flash a spinner.
            if let url { pages[index].url = url }
        case .started:
            pages[index].isLoading = true
            pages[index].errorMessage = nil
        case .committed(let url, let title):
            pages[index].isLoading = false
            pages[index].errorMessage = nil
            if let url { pages[index].url = url }
            if let title, !title.isEmpty { pages[index].title = title }
        case .finished(let title):
            pages[index].isLoading = false
            if let title, !title.isEmpty { pages[index].title = title }
        case .failed(let message):
            pages[index].isLoading = false
            pages[index].errorMessage = message
        case .navigationState(let canGoBack, let canGoForward):
            pages[index].canGoBack = canGoBack
            pages[index].canGoForward = canGoForward
        }
    }

    /// The active page's state, when one exists.
    var activePage: WebPageState? {
        pages.first(where: { $0.id == activePageID })
    }
}
