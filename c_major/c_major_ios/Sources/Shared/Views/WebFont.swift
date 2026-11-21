import SwiftUI

/// The web design's two font families (designs/web/design-tokens.md):
/// `font-body` (Inter) for prose and `font-mono` (JetBrains Mono) for
/// identifiers and monospace data. The TTFs ship in the app bundle and
/// register through Info.plist's UIAppFonts — the same sources the web
/// build ships, so iPad renders against the same reference.
enum WebFont {
    /// Inter, the body face. All four shipped cuts map one to one.
    static func body(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        custom(
            name: "Inter", weight: weight, size: size,
            cuts: [.regular: "Regular", .medium: "Medium", .semibold: "SemiBold", .bold: "Bold"]
        )
    }

    /// JetBrains Mono, the identifier and data face. The web loads the
    /// same three cuts (400/500/700); a requested semibold resolves to
    /// Bold — the browser's closest-weight match for 600 in that family.
    static func mono(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        custom(
            name: "JetBrainsMono", weight: weight, size: size,
            cuts: [.regular: "Regular", .medium: "Medium", .semibold: "Bold", .bold: "Bold"]
        )
    }

    private static func custom(
        name: String, weight: Font.Weight, size: CGFloat, cuts: [Font.Weight: String]
    ) -> Font {
        let suffix = cuts[weight] ?? cuts[.regular]!
        return .custom("\(name)-\(suffix)", size: size)
    }
}
