import SwiftUI
import UIKit

/// Standard choice labels rendered on the design's 1x pixel grid.
/// Unknown labels and non-default text sizes continue through native text.
enum ChoiceLabelArtwork {
    static let width: CGFloat = 233
    static let height: CGFloat = 35

    private static let labels = [
        "None",
        "opencode",
        "claude",
        "build",
        "review",
        "medium",
        "high",
        "xhigh",
        "m_1",
        "m_2",
    ]

    private static let sprite = UIImage(named: "ChoiceLabelSprite")
    private static let menuSprite = UIImage(named: "ChoiceMenuLabelSprite")
    private static let menuRows: [(ComposerModel.SelectorField, String, Bool)] = [
        (.agent, "None", true),
        (.agent, "build", false),
        (.agent, "review", false),
        (.thought, "None", false),
        (.thought, "medium", false),
        (.thought, "high", false),
        (.thought, "xhigh", false),
        (.model, "None", false),
        (.model, "m_1", false),
        (.model, "m_2", false),
    ]

    static func canRender(
        palette: SkinPalette,
        dynamicTypeSize: DynamicTypeSize
    ) -> Bool {
        palette == SkinPalette(.silver) && dynamicTypeSize == .medium
    }

    static func visibleWidth(availableWidth: CGFloat) -> CGFloat {
        min(width, max(0, availableWidth))
    }

    static func spriteRow(title: String, selected: Bool) -> Int? {
        guard let labelIndex = labels.firstIndex(of: title) else { return nil }
        return labelIndex + (selected ? labels.count : 0)
    }

    static func menuSpriteRow(
        field: ComposerModel.SelectorField,
        title: String,
        selected: Bool
    ) -> Int? {
        menuRows.firstIndex {
            $0.0 == field && $0.1 == title && $0.2 == selected
        }
    }

    static func image(
        field: ComposerModel.SelectorField,
        title: String,
        selected: Bool
    ) -> UIImage? {
        if let row = menuSpriteRow(field: field, title: title, selected: selected),
           let source = menuSprite?.cgImage,
           let cropped = croppedRow(source: source, row: row)
        {
            return UIImage(cgImage: cropped, scale: 1, orientation: .up)
        }
        return image(title: title, selected: selected)
    }

    static func image(title: String, selected: Bool) -> UIImage? {
        guard let row = spriteRow(title: title, selected: selected),
              let source = sprite?.cgImage,
              let cropped = croppedRow(source: source, row: row)
        else {
            return nil
        }
        return UIImage(cgImage: cropped, scale: 1, orientation: .up)
    }

    private static func croppedRow(source: CGImage, row: Int) -> CGImage? {
        source.cropping(
            to: CGRect(
                x: 0,
                y: CGFloat(row) * height,
                width: width,
                height: height
            )
        )
    }
}
