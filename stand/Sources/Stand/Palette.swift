import AppKit
import SwiftUI


///



///


enum Palette {

    static let accent = color(light: 0x0E7A3D, dark: 0x4AFF8A)

    static let accentSoft = color(light: 0xDDEEDD, dark: 0x16301F)

    static let ok = color(light: 0x1D8A4C, dark: 0x4AFF8A)

    static let warn = color(light: 0xB06900, dark: 0xFFB84A)

    static let err = color(light: 0xC23A3A, dark: 0xFF5F5F)


    private static func color(light: UInt32, dark: UInt32) -> Color {
        let dynamic = NSColor(name: nil) { appearance in

            let isDark = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            return isDark ? Self.nsColor(dark) : Self.nsColor(light)
        }
        return Color(nsColor: dynamic)
    }


    private static func nsColor(_ rgb: UInt32) -> NSColor {
        NSColor(
            srgbRed: CGFloat((rgb >> 16) & 0xFF) / 255,
            green: CGFloat((rgb >> 8) & 0xFF) / 255,
            blue: CGFloat(rgb & 0xFF) / 255,
            alpha: 1
        )
    }
}
