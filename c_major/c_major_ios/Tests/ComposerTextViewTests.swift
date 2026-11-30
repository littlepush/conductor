import SwiftUI
import UIKit
import XCTest
@testable import c_major_ios

final class ComposerTextViewTests: XCTestCase {
    func testImageItemProviderPasteAddsAttachmentWithoutChangingText() {
        let image = UIGraphicsImageRenderer(size: CGSize(width: 2, height: 2)).image { context in
            UIColor.red.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 2, height: 2))
        }
        let textView = PasteAwareTextView()
        textView.text = "draft"
        let pasted = expectation(description: "Image paste")
        textView.onPasteImage = { data in
            XCTAssertNotNil(UIImage(data: data))
            pasted.fulfill()
        }

        textView.paste(itemProviders: [NSItemProvider(object: image)])

        wait(for: [pasted], timeout: 3)
        XCTAssertEqual(textView.text, "draft")
    }

    func testUnchangedFocusDoesNotDismissKeyboardDuringUpdates() {
        let state = ComposerTextViewState(text: "draft", focused: false)
        let coordinator = makeCoordinator(state: state)
        let textView = FocusTrackingTextView()

        coordinator.applyFocusRequest(to: textView, focused: false)
        coordinator.applyFocusRequest(to: textView, focused: false)

        XCTAssertEqual(textView.resignCount, textView.initialResignCount)

        coordinator.applyFocusRequest(to: textView, focused: true)
        XCTAssertEqual(textView.becomeCount, 1)

        coordinator.textViewDidBeginEditing(textView)
        XCTAssertTrue(state.focused)

        coordinator.applyFocusRequest(to: textView, focused: true)
        coordinator.applyFocusRequest(to: textView, focused: true)
        XCTAssertEqual(textView.becomeCount, 1)

        coordinator.applyFocusRequest(to: textView, focused: false)
        XCTAssertEqual(textView.resignCount, textView.initialResignCount)
    }

    func testEditingCallbacksReportActualFocusState() {
        let state = ComposerTextViewState(text: "", focused: false)
        let coordinator = makeCoordinator(state: state)
        let textView = UITextView()

        coordinator.textViewDidBeginEditing(textView)
        XCTAssertTrue(state.focused)

        coordinator.textViewDidEndEditing(textView)
        XCTAssertFalse(state.focused)
    }

    func testMatchingTextUpdatePreservesSelection() {
        let state = ComposerTextViewState(text: "select this", focused: true)
        let coordinator = makeCoordinator(state: state)
        let textView = UITextView()
        textView.text = state.text
        textView.selectedRange = NSRange(location: 1, length: 6)

        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: 0,
            markedRange: nil
        )

        XCTAssertEqual(textView.selectedRange, NSRange(location: 1, length: 6))
    }

    func testExternalTextChangeWaitsForMarkedTextToFinish() {
        let state = ComposerTextViewState(text: "ni", focused: true)
        var cursorReports: [(Int?, Bool)] = []
        let coordinator = makeCoordinator(state: state) { offset, composing in
            cursorReports.append((offset, composing))
        }
        let textView = UITextView()
        textView.text = "ni"
        textView.selectedRange = NSRange(location: 2, length: 0)
        state.text = "你好，继续"

        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: 2,
            markedRange: NSRange(location: 0, length: 2)
        )

        XCTAssertEqual(textView.text, "ni")
        XCTAssertEqual(textView.selectedRange, NSRange(location: 2, length: 0))

        textView.text = ""
        textView.selectedRange = NSRange(location: 0, length: 0)
        XCTAssertTrue(coordinator.finishPendingTextUpdate(in: textView))
        XCTAssertEqual(textView.text, "你好，继续")
        XCTAssertEqual(state.text, "你好，继续")
        XCTAssertEqual(textView.selectedRange, NSRange(location: 2, length: 0))
        XCTAssertEqual(cursorReports.last?.0, 2)
        XCTAssertEqual(cursorReports.last?.1, false)
    }

    func testMarkedTextChangeKeepsOnlyInputAddedAfterSentText() {
        let state = ComposerTextViewState(text: "sent", focused: true)
        let coordinator = makeCoordinator(state: state)
        let textView = UITextView()
        textView.text = "sent ni"
        textView.selectedRange = NSRange(location: 7, length: 0)
        state.text = ""

        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: nil,
            markedRange: NSRange(location: 5, length: 2)
        )

        textView.text = "sent 你"
        textView.selectedRange = NSRange(location: 6, length: 0)
        coordinator.textViewDidChangeSelection(textView)

        XCTAssertEqual(textView.text, "你")
        XCTAssertEqual(state.text, "你")
        XCTAssertEqual(textView.selectedRange, NSRange(location: 1, length: 0))
        XCTAssertFalse(coordinator.finishPendingTextUpdate(in: textView))

        coordinator.textViewDidChange(textView)

        XCTAssertEqual(state.text, "你")
        XCTAssertEqual(textView.text, "你")
    }

    func testMarkedTextChangeMergesAfterTextChangeCallback() {
        let state = ComposerTextViewState(text: "", focused: true)
        let coordinator = makeCoordinator(state: state)
        let textView = UITextView()
        textView.text = "sent ni"
        textView.selectedRange = NSRange(location: 7, length: 0)

        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: nil,
            markedRange: NSRange(location: 5, length: 2)
        )

        textView.text = "sent 你"
        textView.selectedRange = NSRange(location: 6, length: 0)
        coordinator.textViewDidChange(textView)
        coordinator.textViewDidChangeSelection(textView)

        XCTAssertEqual(state.text, "你")
        XCTAssertEqual(textView.text, "你")
        XCTAssertEqual(textView.selectedRange, NSRange(location: 1, length: 0))
    }

    func testMatchingBindingDiscardsStalePendingUpdate() {
        let state = ComposerTextViewState(text: "draft", focused: true)
        let coordinator = makeCoordinator(state: state)
        let textView = UITextView()
        textView.text = "draft"
        textView.selectedRange = NSRange(location: 3, length: 2)
        state.text = ""

        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: nil,
            markedRange: NSRange(location: 5, length: 0)
        )

        state.text = textView.text
        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: nil,
            markedRange: NSRange(location: 5, length: 0)
        )

        XCTAssertFalse(coordinator.finishPendingTextUpdate(in: textView))
        XCTAssertEqual(textView.text, "draft")
        XCTAssertEqual(textView.selectedRange, NSRange(location: 3, length: 2))
    }

    func testTextMergeMapsUTF16CursorIntoNewInput() {
        let merged = ComposerTextView.Coordinator.mergeText(
            base: "sent ",
            external: "",
            current: "sent 😀",
            currentSelection: NSRange(location: 7, length: 0)
        )

        XCTAssertEqual(merged.text, "😀")
        XCTAssertEqual(merged.selection, NSRange(location: 2, length: 0))
    }

    func testNewerBindingValueCancelsPendingMarkedTextUpdate() {
        let state = ComposerTextViewState(text: "", focused: true)
        let coordinator = makeCoordinator(state: state)
        let textView = UITextView()
        textView.text = "sent ni"
        textView.selectedRange = NSRange(location: 7, length: 0)

        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: nil,
            markedRange: NSRange(location: 5, length: 2)
        )

        textView.text = "sent 你"
        textView.selectedRange = NSRange(location: 6, length: 0)
        coordinator.textViewDidChange(textView)
        state.text = "newer draft"

        XCTAssertFalse(coordinator.finishPendingTextUpdate(in: textView))
        XCTAssertEqual(state.text, "newer draft")
        XCTAssertEqual(textView.text, "sent 你")

        coordinator.reconcileText(
            in: textView,
            text: state.text,
            restoreCursor: nil,
            markedRange: nil
        )

        XCTAssertEqual(textView.text, "newer draft")
    }

    func testTextMergeDoesNotSplitEmojiReplacement() {
        let merged = ComposerTextView.Coordinator.mergeText(
            base: "sent 😀",
            external: "",
            current: "sent 😃",
            currentSelection: NSRange(location: 7, length: 0)
        )

        XCTAssertEqual(merged.text, "😃")
        XCTAssertEqual(merged.selection, NSRange(location: 2, length: 0))
    }

    private func makeCoordinator(
        state: ComposerTextViewState,
        onCursorChanged: @escaping (Int?, Bool) -> Void = { _, _ in }
    ) -> ComposerTextView.Coordinator {
        ComposerTextView(
            text: Binding(get: { state.text }, set: { state.text = $0 }),
            prompt: "Message",
            focused: Binding(get: { state.focused }, set: { state.focused = $0 }),
            restoreCursor: nil,
            onCursorChanged: onCursorChanged
        ).makeCoordinator()
    }
}

private final class ComposerTextViewState {
    var text: String
    var focused: Bool

    init(text: String, focused: Bool) {
        self.text = text
        self.focused = focused
    }
}

private final class FocusTrackingTextView: UITextView {
    private(set) var becomeCount = 0
    private(set) var resignCount = 0
    private(set) var initialResignCount = 0

    override init(frame: CGRect, textContainer: NSTextContainer?) {
        super.init(frame: frame, textContainer: textContainer)
        initialResignCount = resignCount
    }

    required init?(coder: NSCoder) {
        super.init(coder: coder)
        initialResignCount = resignCount
    }

    override func becomeFirstResponder() -> Bool {
        becomeCount += 1
        return true
    }

    override func resignFirstResponder() -> Bool {
        resignCount += 1
        return true
    }
}
