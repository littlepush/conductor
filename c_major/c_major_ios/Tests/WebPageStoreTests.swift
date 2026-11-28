import CoreGraphics
import XCTest
@testable import c_major_ios

/// The in-app web pages (design §4.4, §6.1 `webPages`): opening and
/// switching multiple pages, collapse/restore transitions, the load-state
/// events, retry, and the floating button placement. The tests exercise
/// the store's state transitions only — no `WKWebView` instances are
/// created.
@MainActor
final class WebPageStoreTests: XCTestCase {
    private let aURL = URL(string: "https://example.org/a")!
    private let bURL = URL(string: "https://example.org/b")!

    func testRegularWidthUsesPairedReaderUntilExpanded() {
        XCTAssertTrue(
            WebReaderLayout.supportsPairedLayout(width: 1194, allowsPairedLayout: true)
        )
        XCTAssertTrue(
            WebReaderLayout.usesPairedLayout(
                width: 1194, fullScreen: false, allowsPairedLayout: true
            )
        )
        XCTAssertEqual(
            WebReaderLayout.readerWidth(
                totalWidth: 1194, fullScreen: false, allowsPairedLayout: true
            ),
            589
        )
        XCTAssertFalse(
            WebReaderLayout.usesPairedLayout(
                width: 1194, fullScreen: true, allowsPairedLayout: true
            )
        )
        XCTAssertEqual(
            WebReaderLayout.readerWidth(
                totalWidth: 1194, fullScreen: true, allowsPairedLayout: true
            ),
            1194
        )
        XCTAssertEqual(
            WebReaderLayout.readerWidth(
                totalWidth: 600, fullScreen: false, allowsPairedLayout: true
            ),
            600
        )
    }

    func testPhoneAlwaysUsesTheFullReaderWidth() {
        XCTAssertFalse(
            WebReaderLayout.supportsPairedLayout(width: 1194, allowsPairedLayout: false)
        )
        XCTAssertFalse(
            WebReaderLayout.usesPairedLayout(
                width: 1194, fullScreen: false, allowsPairedLayout: false
            )
        )
        XCTAssertEqual(
            WebReaderLayout.readerWidth(
                totalWidth: 1194, fullScreen: false, allowsPairedLayout: false
            ),
            1194
        )
    }

    func testBrowserComponentMeasurementsMatchCampusBoards() {
        XCTAssertEqual(BrowserControlMetrics.toolbarHeight, 52)
        XCTAssertEqual(BrowserControlMetrics.closeSurfaceSide, 32)
        XCTAssertEqual(BrowserControlMetrics.minimizeSurfaceWidth, 91)
        XCTAssertEqual(BrowserControlMetrics.minimizeSurfaceHeight, 32)
        XCTAssertEqual(BrowserControlMetrics.floatingCanvasSide, 54)
        XCTAssertEqual(BrowserControlMetrics.floatingSurfaceSide, 44)
        XCTAssertEqual(FloatingButtonLayout.side, 54)
    }

    func testNarrowPadDoesNotOfferPairedLayout() {
        XCTAssertFalse(
            WebReaderLayout.supportsPairedLayout(width: 600, allowsPairedLayout: true)
        )
        XCTAssertFalse(
            WebReaderLayout.usesPairedLayout(
                width: 600, fullScreen: false, allowsPairedLayout: true
            )
        )
    }

    // MARK: - Opening

    func testOpenCreatesPageActivatesAndExpands() {
        let store = WebPageStore()
        store.open(url: aURL)

        XCTAssertEqual(store.pages.count, 1)
        XCTAssertEqual(store.pages[0].url, aURL)
        XCTAssertEqual(store.activePageID, store.pages[0].id)
        XCTAssertFalse(store.isCollapsed)
    }

    func testFullScreenChoiceTogglesOnlyWhileAPageIsOpen() {
        let store = WebPageStore()
        store.toggleFullScreen()
        XCTAssertFalse(store.isFullScreen)

        store.open(url: aURL)
        store.toggleFullScreen()
        XCTAssertTrue(store.isFullScreen)
        store.toggleFullScreen()
        XCTAssertFalse(store.isFullScreen)
    }

    func testNavigationStateBelongsToEachPage() {
        let store = WebPageStore()
        store.open(url: aURL)
        let id = store.pages[0].id

        store.handleEvent(.navigationState(canGoBack: true, canGoForward: false), pageID: id)

        XCTAssertTrue(store.pages[0].canGoBack)
        XCTAssertFalse(store.pages[0].canGoForward)
    }

    func testSecondLinkAppendsAndActivatesWithoutReplacingTheFirst() {
        let store = WebPageStore()
        store.open(url: aURL)
        let firstID = store.pages[0].id
        store.open(url: bURL)

        XCTAssertEqual(store.pages.count, 2, "a new link must not silently overwrite an open page")
        XCTAssertEqual(store.pages[0].id, firstID)
        XCTAssertEqual(store.activePageID, store.pages[1].id)
    }

    func testOpeningTheSameURLReactivatesTheExistingPage() {
        let store = WebPageStore()
        store.open(url: aURL)
        store.open(url: bURL)
        store.activate(id: store.pages[0].id)
        store.open(url: aURL)

        XCTAssertEqual(store.pages.count, 2, "the same URL must not open a duplicate page")
        XCTAssertEqual(store.activePageID, store.pages[0].id)
        XCTAssertFalse(store.isCollapsed)
    }

    // MARK: - Closing and switching

    func testClosingTheActivePageActivatesTheMostRecentRemainingOne() {
        let store = WebPageStore()
        store.open(url: aURL)
        store.open(url: bURL)
        let aID = store.pages[0].id
        let bID = store.pages[1].id

        store.close(id: bID)
        XCTAssertEqual(store.activePageID, aID)
        XCTAssertEqual(store.pages.count, 1)
    }

    func testClosingTheLastPageLeavesNoActivePageOrButton() {
        let store = WebPageStore()
        store.open(url: aURL)
        store.toggleFullScreen()
        let aID = store.pages[0].id

        store.close(id: aID)
        XCTAssertTrue(store.pages.isEmpty)
        XCTAssertNil(store.activePageID)
        XCTAssertFalse(store.isCollapsed, "no pages means no floating button either")
        XCTAssertFalse(store.isFullScreen, "a later page must return to the default reader width")
    }

    func testClosingAnInactivePageKeepsTheActiveOne() {
        let store = WebPageStore()
        store.open(url: aURL)
        store.open(url: bURL)
        let bID = store.pages[1].id

        store.close(id: store.pages[0].id)
        XCTAssertEqual(store.activePageID, bID)
    }

    // MARK: - Collapse and restore

    func testCollapseKeepsTheActivePageAndExpandRestoresIt() {
        let store = WebPageStore()
        store.open(url: aURL)
        let aID = store.pages[0].id

        store.collapse()
        XCTAssertTrue(store.isCollapsed)
        XCTAssertEqual(store.activePageID, aID, "the button must restore the same page")

        store.expand()
        XCTAssertFalse(store.isCollapsed)
        XCTAssertEqual(store.activePageID, aID)
    }

    func testCollapseWithoutPagesIsANoop() {
        let store = WebPageStore()
        store.collapse()
        XCTAssertFalse(store.isCollapsed)
    }

    func testActivatingAWhileCollapsedExpandsIt() {
        let store = WebPageStore()
        store.open(url: aURL)
        store.open(url: bURL)
        let aID = store.pages[0].id
        store.collapse()

        store.activate(id: aID)
        XCTAssertFalse(store.isCollapsed)
        XCTAssertEqual(store.activePageID, aID)
    }

    // MARK: - Load-state events

    func testEventsTrackLoadingTitleAndError() {
        let store = WebPageStore()
        store.open(url: aURL)
        let id = store.pages[0].id

        store.handleEvent(.attempted(url: aURL), pageID: id)
        store.handleEvent(.started, pageID: id)
        XCTAssertTrue(store.pages[0].isLoading)

        store.handleEvent(.committed(url: bURL, title: "Example"), pageID: id)
        XCTAssertFalse(store.pages[0].isLoading)
        XCTAssertEqual(store.pages[0].url, bURL, "following a link inside the page updates its URL")
        XCTAssertEqual(store.pages[0].title, "Example")

        store.handleEvent(.finished(title: "Example — full title"), pageID: id)
        XCTAssertEqual(store.pages[0].title, "Example — full title")

        store.handleEvent(.failed(message: "offline"), pageID: id)
        XCTAssertFalse(store.pages[0].isLoading)
        XCTAssertEqual(store.pages[0].errorMessage, "offline")
    }

    func testRetryUsesTheAttemptedURLWhenTheCommitNeverHappens() {
        let store = WebPageStore()
        store.open(url: aURL)
        let id = store.pages[0].id

        // The user follows a link; the navigation fails before the first
        // commit (offline, bad certificate) — the committed event never
        // arrives.
        // Real callback order: the main-frame navigation action carries
        // the attempted address, then the provisional navigation starts,
        // then the load fails before the first commit.
        store.handleEvent(.attempted(url: bURL), pageID: id)
        store.handleEvent(.started, pageID: id)
        store.handleEvent(.failed(message: "A certificate error occurred"), pageID: id)
        XCTAssertEqual(store.pages[0].url, bURL, "the attempted address is recorded at policy time")

        store.retryActive()
        let request = store.reloadRequestIfDue(pageID: id)
        XCTAssertEqual(request?.url, bURL, "retry must reload the address that just failed, not the old page")
    }

    func testAttemptedWithoutAURLKeepsTheCurrentAddress() {
        let store = WebPageStore()
        store.open(url: aURL)
        let id = store.pages[0].id

        store.handleEvent(.attempted(url: nil), pageID: id)
        XCTAssertEqual(store.pages[0].url, aURL)
    }

    func testAttemptedAloneDoesNotStartTheLoadingState() {
        // Anchor jumps and back-forward entries pass the policy callback
        // without a provisional navigation; the spinner must stay off.
        let store = WebPageStore()
        store.open(url: aURL)
        let id = store.pages[0].id

        store.handleEvent(.attempted(url: bURL), pageID: id)
        XCTAssertFalse(store.pages[0].isLoading)
    }

    func testRetryClearsTheErrorAndBumpsTheToken() {
        let store = WebPageStore()
        store.open(url: aURL)
        let id = store.pages[0].id
        store.handleEvent(.failed(message: "certificate error"), pageID: id)
        let tokenBefore = store.pages[0].reloadToken

        store.retryActive()
        XCTAssertNil(store.pages[0].errorMessage)
        XCTAssertEqual(store.pages[0].reloadToken, tokenBefore + 1)
    }

    func testEventsForClosedPagesAreDropped() {
        let store = WebPageStore()
        store.open(url: aURL)
        let id = store.pages[0].id
        store.close(id: id)

        // Must not crash or resurrect state for the closed page.
        store.handleEvent(.attempted(url: bURL), pageID: id)
        store.handleEvent(.started, pageID: id)
        store.handleEvent(.failed(message: "late failure"), pageID: id)
        XCTAssertTrue(store.pages.isEmpty)
    }

    // MARK: - Floating button placement

    func testFirstPlacementUsesTheDefaultSpot() {
        let store = WebPageStore()
        let bounds = CGRect(x: 0, y: 0, width: 400, height: 800)

        store.placeFloatingButtonIfNeeded(in: bounds)
        let placed = store.floatingButtonPoint
        XCTAssertNotNil(placed)
        XCTAssertEqual(
            placed!, FloatingButtonLayout.defaultPoint(in: bounds),
            "the first collapse places the button on its default edge spot"
        )
    }

    func testExistingPositionSurvivesPlacementCalls() {
        let store = WebPageStore()
        let bounds = CGRect(x: 0, y: 0, width: 400, height: 800)
        let restingPoint = FloatingButtonLayout.snapped(
            point: CGPoint(x: bounds.maxX, y: 500),
            in: bounds
        )
        store.floatingButtonPoint = restingPoint

        store.placeFloatingButtonIfNeeded(in: bounds)
        XCTAssertEqual(store.floatingButtonPoint, restingPoint)
    }

    func testRotationReclampsIntoTheNewSafeArea() {
        let store = WebPageStore()
        let portrait = CGRect(x: 0, y: 0, width: 400, height: 800)
        store.placeFloatingButtonIfNeeded(in: portrait)
        store.floatingButtonPoint = CGPoint(x: 392, y: 750)

        let landscape = CGRect(x: 0, y: 0, width: 800, height: 400)
        store.reclampFloatingButton(in: landscape)
        let reclamped = store.floatingButtonPoint!
        XCTAssertTrue(landscape.contains(reclamped), "the button must stay inside the rotated bounds")
        // Still hugging one of the vertical edges, within a button's
        // width of it.
        let toLeft = abs(reclamped.x - (landscape.minX + FloatingButtonLayout.side / 2))
        let toRight = abs(reclamped.x - (landscape.maxX - FloatingButtonLayout.side / 2))
        XCTAssertLessThanOrEqual(min(toLeft, toRight), FloatingButtonLayout.side)
    }

    func testMeasuredPinnedStackRaisesTheBottomBand() {
        let store = WebPageStore()
        let bounds = CGRect(x: 0, y: 0, width: 400, height: 800)
        XCTAssertEqual(store.effectiveBottomKeepClear, FloatingButtonLayout.bottomKeepClear)

        // The console reports bottom controls taller than the default band
        // (queue bar plus composer).
        store.reportPinnedBottomControlsHeight(240)
        XCTAssertEqual(store.effectiveBottomKeepClear, 240)

        // An existing resting spot inside the taller band re-clamps
        // above it.
        store.floatingButtonPoint = CGPoint(x: 370, y: 600)
        store.reclampFloatingButton(in: bounds)
        let bandCeiling = bounds.maxY - FloatingButtonLayout.side / 2 - 240
        XCTAssertLessThanOrEqual(store.floatingButtonPoint!.y, bandCeiling)

        // A smaller measurement never shrinks the band below the default.
        store.reportPinnedBottomControlsHeight(100)
        XCTAssertEqual(store.effectiveBottomKeepClear, FloatingButtonLayout.bottomKeepClear)
    }

    func testSnapUsesTheMeasuredBand() {
        let store = WebPageStore()
        let bounds = CGRect(x: 0, y: 0, width: 400, height: 800)
        store.reportPinnedBottomControlsHeight(300)

        store.snapFloatingButton(point: CGPoint(x: 370, y: bounds.maxY - 60), in: bounds)
        let bandCeiling = bounds.maxY - FloatingButtonLayout.side / 2 - 300
        XCTAssertLessThanOrEqual(store.floatingButtonPoint!.y, bandCeiling)
    }

    // MARK: - Active page helper

    func testActivePageReturnsTheCurrentState() {
        let store = WebPageStore()
        XCTAssertNil(store.activePage)
        store.open(url: aURL)
        XCTAssertEqual(store.activePage?.url, aURL)
    }
}

/// Which tapped message links open in-app (design §4.4): only
/// `http`/`https` — file paths and other schemes keep their own handling.
final class WebLinkRouterTests: XCTestCase {
    func testHTTPOpensInApp() {
        XCTAssertTrue(WebLinkRouter.opensInApp(URL(string: "http://example.org/x")!))
    }

    func testHTTPSOpensInApp() {
        XCTAssertTrue(WebLinkRouter.opensInApp(URL(string: "https://example.org/x")!))
    }

    func testOtherSchemesKeepTheSystemBehavior() {
        XCTAssertFalse(WebLinkRouter.opensInApp(URL(string: "file:///tmp/x.md")!))
        XCTAssertFalse(WebLinkRouter.opensInApp(URL(string: "mailto:a@example.org")!))
        XCTAssertFalse(WebLinkRouter.opensInApp(URL(string: "ftp://example.org/x")!))
    }
}

/// The floating button geometry (design §4.4): drags stay inside the safe
/// area, the button settles on the nearest vertical edge, and the default
/// spot clears the top bar.
final class FloatingButtonLayoutTests: XCTestCase {
    private let bounds = CGRect(x: 0, y: 0, width: 400, height: 800)

    func testClampPullsOvershootingDragsBackInside() {
        let outside = CGPoint(x: -50, y: 850)
        let clamped = FloatingButtonLayout.clamp(point: outside, in: bounds)
        XCTAssertTrue(bounds.insetBy(dx: -FloatingButtonLayout.side / 2, dy: -FloatingButtonLayout.side / 2)
            .contains(clamped))
        XCTAssertLessThanOrEqual(clamped.y, bounds.maxY - FloatingButtonLayout.side / 2)
        XCTAssertGreaterThanOrEqual(clamped.x, FloatingButtonLayout.side / 2)
    }

    func testRestPositionKeepsClearOfTheBottomControlBand() {
        // A drag parked over the composer area must settle above the
        // bottom controls so it cannot cover sending (design §4.4).
        let parked = FloatingButtonLayout.snapped(
            point: CGPoint(x: 370, y: bounds.maxY - 60), in: bounds
        )
        let bandCeiling = bounds.maxY - FloatingButtonLayout.side / 2 - FloatingButtonLayout.bottomKeepClear
        XCTAssertLessThanOrEqual(parked.y, bandCeiling)
    }

    func testRestPositionKeepsClearOfTheTopBarBand() {
        // A drag parked over the underlying app's bar row (back, files,
        // terminal — 44 pt under the safe top) must settle below that
        // band — the resting button must not cover the app navigation
        // (design §4.4).
        let parked = FloatingButtonLayout.snapped(
            point: CGPoint(x: 370, y: bounds.minY + 30), in: bounds
        )
        let bandFloor = bounds.minY + FloatingButtonLayout.side / 2 + FloatingButtonLayout.topKeepClear
        XCTAssertGreaterThanOrEqual(parked.y, bandFloor)
    }

    func testRaisedBottomBandKeepsThePointAboveIt() {
        // When the pinned stack grows past the default, the raised band
        // — not the constant — bounds the resting spot.
        let parked = FloatingButtonLayout.snapped(
            point: CGPoint(x: 370, y: bounds.maxY - 60),
            in: bounds,
            bottomKeepClear: 300
        )
        let bandCeiling = bounds.maxY - FloatingButtonLayout.side / 2 - 300
        XCTAssertLessThanOrEqual(parked.y, bandCeiling)
    }

    func testSnapGoesToTheNearestVerticalEdge() {
        let nearLeft = FloatingButtonLayout.snapped(point: CGPoint(x: 60, y: 300), in: bounds)
        XCTAssertEqual(nearLeft.x, FloatingButtonLayout.side / 2 + FloatingButtonLayout.edgePadding)
        XCTAssertEqual(nearLeft.y, 300, "the vertical position the user dragged is kept")

        let nearRight = FloatingButtonLayout.snapped(point: CGPoint(x: 340, y: 300), in: bounds)
        XCTAssertEqual(nearRight.x, bounds.maxX - FloatingButtonLayout.side / 2 - FloatingButtonLayout.edgePadding)
    }

    func testDefaultPointSitsOnTheRightEdgeBelowTheTop() {
        let point = FloatingButtonLayout.defaultPoint(in: bounds)
        XCTAssertEqual(point.x, bounds.maxX - FloatingButtonLayout.side / 2 - FloatingButtonLayout.edgePadding)
        XCTAssertGreaterThan(point.y, bounds.minY + FloatingButtonLayout.side)
        XCTAssertLessThan(point.y, bounds.maxY - FloatingButtonLayout.side)
    }

    func testReclampAfterRotationStaysInsideAndNearTheEdge() {
        let before = FloatingButtonLayout.defaultPoint(in: bounds)
        let rotated = CGRect(x: 0, y: 0, width: 800, height: 400)
        let after = FloatingButtonLayout.reclamped(point: before, in: rotated)

        XCTAssertTrue(rotated.contains(after))
        // Still hugging the nearest vertical edge of the new bounds,
        // within one button's width of it — the old right-edge spot is
        // nearest to the left edge in a much wider window.
        let distanceToLeft = abs(after.x - (rotated.minX + FloatingButtonLayout.side / 2))
        let distanceToRight = abs(after.x - (rotated.maxX - FloatingButtonLayout.side / 2))
        XCTAssertLessThanOrEqual(min(distanceToLeft, distanceToRight), FloatingButtonLayout.side)
    }

    func testSnapInADegenerateContainerKeepsThePointCentered() {
        // A container narrower than the button itself must not produce
        // NaN or a crash.
        let tiny = CGRect(x: 0, y: 0, width: 20, height: 600)
        let point = FloatingButtonLayout.snapped(point: CGPoint(x: 10, y: 300), in: tiny)
        XCTAssertEqual(point.x, tiny.midX)
        XCTAssertTrue(tiny.contains(point))
    }
}
