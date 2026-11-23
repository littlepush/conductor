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

    var body: some View {
        ZStack {
            if store.isCollapsed, store.activePage != nil {
                collapsedOverlay
            } else if let page = store.activePage {
                WebPageContainer(store: store, page: page)
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.18), value: store.isCollapsed)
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

    @State private var showingSwitcher = false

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
        }
        // The background must reach into the safe-area insets, or the
        // underlying app's bars peek out above and below the container.
        .background(Color(uiColor: .systemBackground).ignoresSafeArea())
        .sheet(isPresented: $showingSwitcher) {
            WebPageSwitcherSheet(store: store, currentPageID: page.id)
        }
    }

    private var titleBar: some View {
        HStack(spacing: 4) {
            Button {
                showingSwitcher = true
            } label: {
                Image(systemName: "square.on.square")
                    .frame(width: 44, height: 44)
            }
            .accessibilityLabel("Switch between web pages")

            Text(page.displayTitle)
                .font(.subheadline.weight(.medium))
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityLabel("Web page \(page.displayTitle)")

            Button {
                store.collapse()
            } label: {
                Image(systemName: "chevron.down")
                    .frame(width: 44, height: 44)
            }
            .accessibilityLabel("Collapse the page to a floating button")

            Button {
                store.close(id: page.id)
            } label: {
                Image(systemName: "xmark")
                    .frame(width: 44, height: 44)
            }
            .accessibilityLabel("Close the page")
        }
        .padding(.horizontal, 8)
    }

    private func errorView(_ message: String) -> some View {
        VStack(spacing: 12) {
            Image(systemName: "wifi.exclamationmark")
                .font(.largeTitle)
                .foregroundStyle(.secondary)
            Text(message)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
            HStack(spacing: 12) {
                Button("Retry") {
                    store.retryActive()
                }
                .buttonStyle(.borderedProminent)
                Button("Close") {
                    store.close(id: page.id)
                }
                .buttonStyle(.bordered)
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

    var body: some View {
        NavigationStack {
            Group {
                if store.pages.isEmpty {
                    Text("No web pages are open")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                } else {
                    List(store.pages) { page in
                        Button {
                            store.activate(id: page.id)
                            dismiss()
                        } label: {
                            switcherRow(page)
                        }
                        // The plain style keeps the switch row from
                        // tinting the nested close button.
                        .buttonStyle(.plain)
                    }
                }
            }
            .navigationTitle("Web pages")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        dismiss()
                    } label: {
                        Image(systemName: "xmark")
                    }
                    .accessibilityLabel("Close the page list")
                }
            }
        }
        .presentationDetents([.medium, .large])
    }

    /// One switcher row: the page's title and host, a check for the
    /// current page, and the row's own close button.
    private func switcherRow(_ page: WebPageState) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(page.displayTitle)
                    .font(.subheadline)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                Text(page.url.host ?? page.url.absoluteString)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer()
            if page.id == currentPageID {
                Image(systemName: "checkmark")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Button {
                store.close(id: page.id)
            } label: {
                Image(systemName: "xmark")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .frame(width: 44, height: 44)
            }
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

    private var currentPoint: CGPoint {
        CGPoint(x: point.x + dragOffset.width, y: point.y + dragOffset.height)
    }

    var body: some View {
        button
            .position(FloatingButtonLayout.clamp(point: currentPoint, in: bounds))
            .gesture(drag)
    }

    private var button: some View {
        Button {
            store.expand()
        } label: {
            ZStack {
                Circle()
                    .fill(.thinMaterial)
                    .overlay(Circle().strokeBorder(Color.primary.opacity(0.12), lineWidth: 0.5))
                    .shadow(color: .black.opacity(0.18), radius: 4, y: 2)
                Image(systemName: "safari")
                    .font(.system(size: 18, weight: .medium))
            }
            .frame(width: FloatingButtonLayout.side, height: FloatingButtonLayout.side)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Show the web page again")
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
