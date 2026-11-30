import SwiftUI
import UIKit

/// The image viewer with native pinch zoom (design §3.5): the image fits the
/// screen first; two fingers zoom, one finger pans, double-tapping switches
/// between fit and zoomed. `UIScrollView` provides the zooming and panning
/// with the system feel — momentum, rubber-banding and the zoom indicator —
/// which no SwiftUI gesture stack matches.
struct ZoomableImageView: UIViewRepresentable {
    let image: UIImage

    func makeUIView(context: Context) -> UIScrollView {
        let scrollView = LayoutAwareScrollView()
        scrollView.delegate = context.coordinator
        scrollView.onLayout = { [weak scrollView, weak coordinator = context.coordinator] in
            guard let scrollView, let coordinator else { return }
            coordinator.layout(scrollView: scrollView)
        }
        scrollView.minimumZoomScale = 1
        scrollView.maximumZoomScale = 8
        scrollView.showsVerticalScrollIndicator = false
        scrollView.showsHorizontalScrollIndicator = false
        scrollView.backgroundColor = .clear

        let imageView = context.coordinator.imageView
        imageView.image = image
        imageView.contentMode = .scaleAspectFit
        scrollView.addSubview(imageView)

        let doubleTap = UITapGestureRecognizer(
            target: context.coordinator, action: #selector(Coordinator.handleDoubleTap(_:))
        )
        doubleTap.numberOfTapsRequired = 2
        scrollView.addGestureRecognizer(doubleTap)

        return scrollView
    }

    func updateUIView(_ scrollView: UIScrollView, context: Context) {
        let imageChanged = context.coordinator.image !== image
        let boundsChanged = scrollView.bounds.size != context.coordinator.laidOutSize
        guard imageChanged || boundsChanged else { return }
        if imageChanged {
            context.coordinator.image = image
            context.coordinator.imageView.image = image
            context.coordinator.laidOutSize = .zero
        }
        context.coordinator.layout(scrollView: scrollView)
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(image: image)
    }

    final class LayoutAwareScrollView: UIScrollView {
        var onLayout: (() -> Void)?

        override func layoutSubviews() {
            super.layoutSubviews()
            onLayout?()
        }
    }

    final class Coordinator: NSObject, UIScrollViewDelegate {
        let imageView = UIImageView()
        var image: UIImage
        /// The scroll bounds as of the last fit computation; SwiftUI updates
        /// that change neither image nor bounds must not reset the zoom.
        var laidOutSize: CGSize = .zero

        init(image: UIImage) {
            self.image = image
        }

        /// Sizes the zoom area to the image's aspect ratio so zooming scales
        /// the picture, not empty margins; the initial scale fits the screen.
        func layout(scrollView: UIScrollView) {
            let bounds = scrollView.bounds.size
            guard bounds.width > 0, bounds.height > 0,
                  image.size.width > 0, image.size.height > 0,
                  bounds != laidOutSize else { return }
            laidOutSize = bounds
            imageView.frame = CGRect(origin: .zero, size: image.size)
            let widthScale = bounds.width / image.size.width
            let heightScale = bounds.height / image.size.height
            let fitScale = min(widthScale, heightScale)
            scrollView.minimumZoomScale = fitScale
            scrollView.maximumZoomScale = max(fitScale * 8, fitScale)
            scrollView.zoomScale = fitScale
            recenter(scrollView)
        }

        func viewForZooming(in scrollView: UIScrollView) -> UIView? {
            imageView
        }

        func scrollViewDidZoom(_ scrollView: UIScrollView) {
            recenter(scrollView)
        }

        /// Keeps the image centered when it is smaller than the viewport.
        private func recenter(_ scrollView: UIScrollView) {
            let boundsSize = scrollView.bounds.size
            let frameSize = imageView.frame.size
            let horizontal = max(0, (boundsSize.width - frameSize.width) / 2)
            let vertical = max(0, (boundsSize.height - frameSize.height) / 2)
            scrollView.contentInset = UIEdgeInsets(top: vertical, left: horizontal, bottom: vertical, right: horizontal)
        }

        /// Double-tap toggles between fit and a 2.5× zoom centered on the
        /// tapped point (design §3.5).
        @objc func handleDoubleTap(_ gesture: UITapGestureRecognizer) {
            guard let scrollView = gesture.view as? UIScrollView else { return }
            let fit = scrollView.minimumZoomScale
            if abs(scrollView.zoomScale - fit) < 0.01 {
                let zoomed = max(fit * 2.5, 1)
                if scrollView.maximumZoomScale >= zoomed {
                    let point = gesture.location(in: imageView)
                    let rect = CGRect(x: point.x - 40, y: point.y - 40, width: 80, height: 80)
                    scrollView.zoom(to: rect, animated: true)
                }
            } else {
                scrollView.setZoomScale(fit, animated: true)
            }
        }
    }
}

/// The system share sheet. The downloaded file is deleted when the sheet
/// closes (either after an action or on cancel), matching the design's
/// "share, then clean up" rule.
struct ShareSheet: UIViewControllerRepresentable {
    let items: [Any]
    let onFinish: () -> Void

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let controller = UIActivityViewController(activityItems: items, applicationActivities: nil)
        controller.completionWithItemsHandler = { _, _, _, _ in
            onFinish()
        }
        return controller
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
