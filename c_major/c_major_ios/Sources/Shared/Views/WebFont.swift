import SwiftUI

/// The web design's two font families (designs/web/design-tokens.md):
/// `font-body` (Inter) for prose and `font-mono` (JetBrains Mono) for
/// identifiers and monospace data. The TTFs ship in the app bundle and
/// register through Info.plist's UIAppFonts — the same sources the web
/// build ships, so iPad renders against the same reference.
enum WebFont {
    /// Inter, the body face. Maps SwiftUI weights onto the shipped cuts.
    static func body(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        custom(name: "Inter", weight: weight, size: size)
    }

    /// JetBrains Mono, the identifier and data face.
    static func mono(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        custom(name: "JetBrainsMono", weight: weight, size: size)
    }

    private static func custom(name: String, weight: Font.Weight, size: CGFloat) -> Font {
        let suffix: String
        switch weight {
        case .medium: suffix = "Medium"
        case .semibold: suffix = "SemiBold"
        case .bold: suffix = "Bold"
        default: suffix = "Regular"
        }
        return .custom("\(name)-\(suffix)", size: size)
    }
}
