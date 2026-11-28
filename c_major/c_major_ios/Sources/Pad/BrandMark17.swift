import SwiftUI

enum ConductorMarkArtwork {
    static func imageName(palette: SkinPalette, size: CGFloat) -> String {
        let appearance = palette.conductorMarkUsesGraphiteArtwork ? "Graphite" : "Silver"
        return "DesignLogo\(appearance)\(opticalSize(for: size))"
    }

    static func batonImageName(size: CGFloat) -> String {
        "DesignLogoBaton\(opticalSize(for: size))"
    }

    private static func opticalSize(for size: CGFloat) -> Int {
        if size <= 20 {
            return 20
        } else if size <= 32 {
            return 32
        } else {
            return 60
        }
    }
}

/// Native Conductor mark exported at the 20, 32, and 60 pt optical sizes.
struct ConductorMark: View {
    var size: CGFloat = 20
    var bodyColorRole: CampusColorRole = .fieldText

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Group {
            if palette.conductorMarkPreservesArtworkColors {
                Image(ConductorMarkArtwork.imageName(palette: palette, size: size))
                    .renderingMode(.original)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFit()
            } else {
                ZStack {
                    Image(ConductorMarkArtwork.imageName(palette: palette, size: size))
                        .renderingMode(.template)
                        .resizable()
                        .interpolation(.high)
                        .scaledToFit()
                        .foregroundStyle(palette.color(bodyColorRole))
                    Image(ConductorMarkArtwork.batonImageName(size: size))
                        .renderingMode(.template)
                        .resizable()
                        .interpolation(.high)
                        .scaledToFit()
                        .foregroundStyle(palette.color(.brandAccent))
                }
            }
        }
        .accessibilityHidden(true)
        .frame(width: size, height: size)
    }
}

/// Horizontal brand lockup used by connection and settings screens.
struct ConductorIdentity: View {
    var markSize: CGFloat = 32
    var labelSize: CGFloat?
    var spacing: CGFloat?

    @Environment(\.skinPalette) private var palette

    var body: some View {
        HStack(spacing: spacing ?? max(10, markSize * 0.45)) {
            ConductorMark(size: markSize)
            Text("Conductor")
                .font(NativeFont.body(labelSize ?? markSize * 0.75, weight: .semibold))
                .foregroundStyle(palette.color(.primaryText))
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Conductor")
    }
}
