import SwiftUI
import WebKit

/// The pooled web view as a SwiftUI view. `makeUIView` hands back the
/// store's existing instance — restoring a collapsed page re-attaches the
/// same `WKWebView`, so its scroll position and login state survive
/// without a reload (design §4.4). `updateUIView` only applies retry
/// reloads; ordinary in-page navigation never round-trips through here.
struct PooledWebView: UIViewRepresentable {
    let store: WebPageStore
    let pageID: UUID

    func makeUIView(context: Context) -> WKWebView {
        store.webView(for: pageID)
    }

    func updateUIView(_ webView: WKWebView, context: Context) {
        if let request = store.reloadRequestIfDue(pageID: pageID) {
            webView.load(request)
        }
    }
}

/// The app-wide in-app web container (design §4.4). One overlay at the
/// window root serves both devices: expanded it covers the screen with
/// the page and its title bar; collapsed it shows only the draggable
/// floating button. With no pages it renders nothing.
struct WebOverlayView: View {
    @ObservedObject var store: WebPageStore

    private var allowsPairedLayout: Bool {
        UIDevice.current.userInterfaceIdiom == .pad
    }

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                if store.isCollapsed, store.activePage != nil {
                    collapsedOverlay
                } else if let page = store.activePage {
                    expandedOverlay(page: page, size: geometry.size)
                        .transition(.opacity)
                }
            }
        }
        .animation(.easeInOut(duration: 0.18), value: store.isCollapsed)
        .animation(.easeInOut(duration: 0.2), value: store.isFullScreen)
    }

    private func expandedOverlay(page: WebPageState, size: CGSize) -> some View {
        let paired = WebReaderLayout.usesPairedLayout(
            width: size.width,
            fullScreen: store.isFullScreen,
            allowsPairedLayout: allowsPairedLayout
        )
        let width = WebReaderLayout.readerWidth(
            totalWidth: size.width,
            fullScreen: store.isFullScreen,
            allowsPairedLayout: allowsPairedLayout
        )
        return HStack(spacing: 0) {
            if paired {
                Spacer(minLength: 0)
                    .allowsHitTesting(false)
            }
            WebPageContainer(
                store: store,
                page: page,
                showsExpandAction: WebReaderLayout.supportsPairedLayout(
                    width: size.width,
                    allowsPairedLayout: allowsPairedLayout
                )
            )
                .frame(width: width)
                .shadow(color: .black.opacity(paired ? 0.12 : 0), radius: 12, x: -3)
        }
    }

    /// The full-screen geometry reader that hosts the floating button.
    /// The button's positions live in window coordinates, so the host
    /// ignores the safe area and applies the insets itself — the same
    /// math works for rotation and Split View resizes.
    private var collapsedOverlay: some View {
        GeometryReader { geo in
            let bounds = safeAreaBounds(geo)
            ZStack(alignment: .topLeading) {
                if let point = store.floatingButtonPoint {
                    FloatingWebButton(store: store, point: point, bounds: bounds)
                }
            }
            .onAppear {
                store.placeFloatingButtonIfNeeded(in: bounds)
            }
            .onChange(of: geo.size) { _ in
                store.placeFloatingButtonIfNeeded(in: bounds)
            }
            .onChange(of: geo.safeAreaInsets) { _ in
                store.placeFloatingButtonIfNeeded(in: bounds)
            }
            .onChange(of: store.pinnedBottomControlsHeight) { _ in
                // The console's pinned stack grew or shrank; the resting
                // spot must stay above the new band.
                store.reclampFloatingButton(in: bounds)
            }
        }
        .ignoresSafeArea()
    }

    /// The draggable area in window coordinates: the screen minus the
    /// safe-area insets.
    private func safeAreaBounds(_ geo: GeometryProxy) -> CGRect {
        CGRect(
            x: geo.safeAreaInsets.leading,
            y: geo.safeAreaInsets.top,
            width: geo.size.width - geo.safeAreaInsets.leading - geo.safeAreaInsets.trailing,
            height: geo.size.height - geo.safeAreaInsets.top - geo.safeAreaInsets.bottom
        )
    }
}

/// The expanded page: title bar (switcher, title, collapse, close), the
/// loading line, the web content or the retry view (design §4.4: load
/// failures and certificate errors show retry and close, never a bypass).
struct WebPageContainer: View {
    let store: WebPageStore
    let page: WebPageState
    let showsExpandAction: Bool

    @State private var showingSwitcher = false
    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(spacing: 0) {
            titleBar
            if page.isLoading {
                ProgressView()
                    .progressViewStyle(.linear)
                    .padding(.horizontal, 4)
            }
            if let message = page.errorMessage {
                errorView(message)
            } else {
                PooledWebView(store: store, pageID: page.id)
            }
            bottomBar
        }
        // The background must reach into the safe-area insets, or the
        // underlying app's bars peek out above and below the container.
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .popover(isPresented: $showingSwitcher, arrowEdge: .bottom) {
            WebPageSwitcherSheet(store: store, currentPageID: page.id)
                .frame(idealWidth: 365, minHeight: 230)
                .presentationCompactAdaptation(.sheet)
                .presentationDetents([.height(258)])
                .presentationDragIndicator(.visible)
        }
    }

    private var titleBar: some View {
        HStack(spacing: 8) {
            Button {
                store.close(id: page.id)
            } label: {
                DesignIcon("BrowserCloseIcon", size: 15)
                    .foregroundStyle(palette.color(.primaryText))
                    .frame(
                        width: BrowserControlMetrics.closeSurfaceSide,
                        height: BrowserControlMetrics.closeSurfaceSide
                    )
                    .background(palette.color(.selectedBackground), in: Circle())
                    .frame(
                        width: CampusControlMetrics.touchTarget,
                        height: CampusControlMetrics.touchTarget
                    )
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Close the page")

            DesignIcon("BrowserLockIcon", size: 14)
                .foregroundStyle(palette.color(.secondaryText))

            VStack(alignment: .leading, spacing: 1) {
                Text(page.url.host ?? page.displayTitle)
                    .campusTextStyle(.body)
                    .foregroundStyle(palette.color(.primaryText))
                    .lineLimit(1)
                if page.displayTitle != page.url.host {
                    Text(page.displayTitle)
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.secondaryText))
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)

            if showsExpandAction {
                Button {
                    store.toggleFullScreen()
                } label: {
                    DesignIcon(
                        store.isFullScreen ? "BrowserCollapseIcon" : "BrowserExpandIcon",
                        size: 15
                    )
                        .frame(
                            width: CampusControlMetrics.touchTarget,
                            height: CampusControlMetrics.touchTarget
                        )
                }
                .buttonStyle(.plain)
                .accessibilityLabel(store.isFullScreen ? "Show beside the session" : "Fill the window")
            }

            Button {
                store.collapse()
            } label: {
                Label {
                    Text("Minimize")
                } icon: {
                    DesignIcon("BrowserMinimizeIcon", size: 16)
                }
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.primaryText))
                    .frame(
                        width: BrowserControlMetrics.minimizeSurfaceWidth,
                        height: BrowserControlMetrics.minimizeSurfaceHeight
                    )
                    .background(
                        palette.color(.secondaryActionBackground),
                        in: Capsule(style: .continuous)
                    )
                    .frame(minHeight: CampusControlMetrics.touchTarget)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Collapse the page to a floating button")
        }
        .padding(.horizontal, 8)
        .frame(minHeight: BrowserControlMetrics.toolbarHeight)
        .background(palette.color(.navigationBackground))
    }

    private var bottomBar: some View {
        HStack(spacing: 14) {
            Button(action: store.goBack) {
                DesignIcon("BrowserBackIcon", size: 17).frame(width: 44, height: 44)
            }
            .disabled(!page.canGoBack)
            .accessibilityLabel("Go back")
            Button(action: store.goForward) {
                DesignIcon("BrowserForwardIcon", size: 17).frame(width: 44, height: 44)
            }
            .disabled(!page.canGoForward)
            .accessibilityLabel("Go forward")
            Spacer()
            Button {
                showingSwitcher = true
            } label: {
                Label {
                    Text("\(store.pages.count) web page\(store.pages.count == 1 ? "" : "s")")
                } icon: {
                    DesignIcon("BrowserLayersIcon", size: 15)
                }
                    .font(.caption)
                    .frame(minHeight: 44)
            }
            Spacer()
            Button(action: store.reloadActive) {
                DesignIcon("BrowserRefreshIcon", size: 18).frame(width: 44, height: 44)
            }
            .accessibilityLabel("Reload the page")
        }
        .padding(.horizontal, 8)
        .frame(minHeight: BrowserControlMetrics.toolbarHeight)
        .background(palette.color(.navigationBackground))
    }

    private func errorView(_ message: String) -> some View {
        VStack(spacing: 12) {
            DesignIcon("BrowserWebIcon", size: 24)
                .foregroundStyle(.secondary)
            Text(message)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
            HStack(spacing: 12) {
                CampusButton(title: "Retry", systemImage: "arrow.clockwise", style: .primary) {
                    store.retryActive()
                }
                CampusButton(
                    title: "Close",
                    systemImage: "xmark",
                    role: .destructive
                ) {
                    store.close(id: page.id)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// The visible switch/close list for the open pages (design §4.4). Rows
/// switch to the tapped page; each row has its own close button, so one
/// page never has to swallow another.
struct WebPageSwitcherSheet: View {
    let store: WebPageStore
    let currentPageID: UUID
    @Environment(\.dismiss) private var dismiss
    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Web pages")
                    .campusTextStyle(.control)
                    .foregroundStyle(palette.color(.primaryText))
                Spacer()
                Button("Done") {
                    dismiss()
                }
                .buttonStyle(.plain)
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.activeText))
                .frame(minWidth: CampusControlMetrics.touchTarget, minHeight: CampusControlMetrics.touchTarget)
            }

            if store.pages.isEmpty {
                Text("No web pages are open")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .frame(maxWidth: .infinity, minHeight: 80)
            } else {
                ScrollView {
                    LazyVStack(spacing: 4) {
                        ForEach(store.pages) { page in
                            switcherRow(page)
                        }
                    }
                }
                .scrollIndicators(.hidden)
            }
        }
        .padding(.horizontal, 16)
        .padding(.bottom, 14)
        .background(palette.color(.navigationBackground))
    }

    /// One switcher row: the page's title and complete URL, a check for the
    /// current page, and the row's own close button.
    private func switcherRow(_ page: WebPageState) -> some View {
        HStack(spacing: 4) {
            Button {
                store.activate(id: page.id)
                dismiss()
            } label: {
                HStack(spacing: 12) {
                    DesignIcon("BrowserWebIcon", size: 21)
                        .foregroundStyle(palette.color(.primaryText))
                        .frame(width: 28, height: 28)
                        .background(
                            palette.color(.secondaryActionBackground),
                            in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                        )
                    VStack(alignment: .leading, spacing: 2) {
                        Text(page.displayTitle)
                            .campusTextStyle(.body)
                            .foregroundStyle(palette.color(.primaryText))
                            .fixedSize(horizontal: false, vertical: true)
                        Text(page.url.absoluteString)
                            .campusTextStyle(.metadata)
                            .foregroundStyle(palette.color(.secondaryText))
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel(page.url.absoluteString)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Spacer(minLength: 8)
                    if page.id == currentPageID {
                        DesignIcon("DesignSymbolCheckmark", size: 11)
                            .foregroundStyle(palette.color(.activeText))
                    }
                }
                .frame(maxWidth: .infinity, minHeight: 56, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            Button {
                store.close(id: page.id)
            } label: {
                DesignIcon("BrowserCloseIcon", size: 15)
                    .foregroundStyle(palette.color(.primaryText))
                    .frame(
                        width: CampusControlMetrics.touchTarget,
                        height: CampusControlMetrics.touchTarget
                    )
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Close \(page.displayTitle)")
        }
    }
}

/// The collapsed page's edge-hugging button (design §4.4). Drags freely
/// inside the safe area, settles on the nearest vertical edge on release,
/// and re-clamps when the window resizes. Tapping restores the same page
/// instance.
private struct FloatingWebButton: View {
    let store: WebPageStore
    let point: CGPoint
    let bounds: CGRect

    @State private var dragOffset: CGSize = .zero
    @Environment(\.skinPalette) private var palette

    private var currentPoint: CGPoint {
        CGPoint(x: point.x + dragOffset.width, y: point.y + dragOffset.height)
    }

    var body: some View {
        button
            .position(FloatingButtonLayout.clamp(point: currentPoint, in: bounds))
            .gesture(drag)
            .contextMenu {
                Button {
                    moveToOppositeEdge()
                } label: {
                    Label {
                        Text(point.x <= bounds.midX ? "Move to right edge" : "Move to left edge")
                    } icon: {
                        DesignIcon("BrowserMoveIcon", size: 17)
                    }
                }
                Button(role: .destructive) {
                    if let pageID = store.activePageID {
                        store.close(id: pageID)
                    }
                } label: {
                    Label {
                        Text("Close page")
                    } icon: {
                        DesignIcon("BrowserCloseIcon", size: 15)
                    }
                }
            }
    }

    private var button: some View {
        Button {
            store.expand()
        } label: {
            ZStack {
                Circle()
                    .stroke(palette.color(.metadataText).opacity(0.08), lineWidth: 1)
                    .frame(width: 54, height: 54)
                Circle()
                    .stroke(palette.color(.metadataText).opacity(0.11), lineWidth: 1)
                    .frame(width: 49, height: 49)
                Circle()
                    .fill(palette.color(.secondaryActionBackground))
                    .overlay(
                        Circle().strokeBorder(
                            palette.color(.metadataText).opacity(0.16),
                            lineWidth: 0.5
                        )
                    )
                    .frame(
                        width: BrowserControlMetrics.floatingSurfaceSide,
                        height: BrowserControlMetrics.floatingSurfaceSide
                    )
                    .shadow(color: .black.opacity(0.12), radius: 4, y: 2)
                DesignIcon("BrowserWebIcon", size: 21)
                    .foregroundStyle(palette.color(.primaryText))
                if store.pages.count > 1 {
                    Text("\(store.pages.count)")
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.activeText))
                        .frame(
                            width: BrowserControlMetrics.floatingBadgeSide,
                            height: BrowserControlMetrics.floatingBadgeSide
                        )
                        .background(palette.color(.selectedBackground), in: Circle())
                        .offset(x: 19, y: -19)
                }
            }
            .frame(width: FloatingButtonLayout.side, height: FloatingButtonLayout.side)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Show the web page again")
        .accessibilityValue(
            store.pages.count == 1 ? "1 open page" : "\(store.pages.count) open pages"
        )
    }

    private func moveToOppositeEdge() {
        let targetX = point.x <= bounds.midX ? bounds.maxX : bounds.minX
        store.snapFloatingButton(
            point: CGPoint(x: targetX, y: point.y),
            in: bounds
        )
    }

    private var drag: some Gesture {
        DragGesture()
            .onChanged { value in
                dragOffset = value.translation
            }
            .onEnded { value in
                let dragged = CGPoint(
                    x: point.x + value.translation.width,
                    y: point.y + value.translation.height
                )
                // The store snaps against the keep-clear bands, including
                // the console's measured pinned-stack height.
                store.snapFloatingButton(point: dragged, in: bounds)
                dragOffset = .zero
            }
    }
}
