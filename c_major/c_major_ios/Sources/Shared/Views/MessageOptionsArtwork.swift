import SwiftUI
import UIKit

/// Fixed message-option copy rendered on the Campus 1x pixel grid.
/// Other appearances, unknown labels, and larger text sizes use native text.
enum MessageOptionsArtwork {
    static let titleSize = CGSize(width: 160, height: 22)
    static let fieldLabelSize = CGSize(width: 100, height: 17)
    static let fieldLabelLayoutHeight: CGFloat = 12
    static let providerFieldContentSize = CGSize(width: 449, height: 32)
    static let helpSize = CGSize(width: 330, height: 17)

    private static let fieldLabels = [
        "Template": "MessageOptionsTemplateLabel",
        "Provider": "MessageOptionsProviderLabel",
        "Agent": "MessageOptionsAgentLabel",
        "Thought": "MessageOptionsThoughtLabel",
        "Model": "MessageOptionsModelLabel",
    ]

    static func canRender(
        palette: SkinPalette,
        dynamicTypeSize: DynamicTypeSize
    ) -> Bool {
        palette == SkinPalette(.silver) && dynamicTypeSize == .medium
    }

    static var titleImage: UIImage? {
        UIImage(named: "MessageOptionsTitle")
    }

    static var helpImage: UIImage? {
        UIImage(named: "MessageOptionsHelp")
    }

    static func selectorFieldContentImage(
        field: ComposerModel.SelectorField,
        value: String
    ) -> UIImage? {
        guard field == .provider, value == "opencode" else { return nil }
        return UIImage(named: "MessageOptionsProviderFieldContent")
    }

    static func fieldLabelImage(title: String) -> UIImage? {
        guard let name = fieldLabels[title] else { return nil }
        return UIImage(named: name)
    }
}
