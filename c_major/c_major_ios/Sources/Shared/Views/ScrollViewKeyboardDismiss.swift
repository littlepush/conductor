import SwiftUI
import UIKit

/// Sets `keyboardDismissMode` on the UIScrollView that backs a SwiftUI
/// ScrollView (issue #314 P1). The SwiftUI `scrollDismissesKeyboard`
/// modifier crashes the current runtime inside ScrollViewReader with a
/// LazyVStack, so the keyboard dismissal is configured at the UIKit layer:
/// the keyboard follows the drag and slides away with it.
struct ScrollViewKeyboardDismiss: UIViewRepresentable {
    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        view.backgroundColor = .clear
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ view: UIView, context: Context) {
        applyNow(to: view)
        // The SwiftUI scroll view may not exist yet when this view mounts;
        // retry once on the next run-loop tick.
        DispatchQueue.main.async { [weak view] in
            guard let view else { return }
            applyNow(to: view)
        }
    }

    private func applyNow(to view: UIView) {
        guard let scrollView = enclosingScrollView(from: view) else { return }
        scrollView.keyboardDismissMode = .interactive
    }

    private func enclosingScrollView(from view: UIView) -> UIScrollView? {
        var current: UIView? = view.superview
        while let candidate = current {
            if let scrollView = candidate as? UIScrollView {
                return scrollView
            }
            current = candidate.superview
        }
        return nil
    }
}
