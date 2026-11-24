import SwiftUI
import UIKit
import XCTest
@testable import c_major_ios

/// The built-in appearances and the palette rules from the Campus boards.
/// The stored graphite and silver values display as Campus Night and Campus,
/// the eight named skins remain available, every built-in carries all 16
/// server color keys, and custom skins retain their existing fallback rules.
@MainActor
final class SkinThemeTests: XCTestCase {
    func testBuiltInsExist() {
        let builtIns = AppearanceChoice.allCases.filter { $0 != .custom }
        XCTAssertEqual(
            builtIns.map { $0.rawValue },
            ["graphite", "silver", "terminal", "phantom", "paper", "ember", "orchid", "glacier", "dusk", "slate"]
        )
        XCTAssertEqual(AppearanceChoice.baseChoices, [.graphite, .silver])
        XCTAssertEqual(AppearanceChoice.graphite.displayName, "Campus Night")
        XCTAssertEqual(AppearanceChoice.silver.displayName, "Campus")
        XCTAssertEqual(
            AppearanceChoice.skinChoices.map { $0.rawValue },
            ["terminal", "phantom", "paper", "ember", "orchid", "glacier", "dusk", "slate"]
        )
    }

    func testDefaultAppearanceIsCampusNight() {
        XCTAssertEqual(AppearanceChoice.defaultValue, .graphite)
        XCTAssertEqual(AppearanceChoice.defaultValue.displayName, "Campus Night")
    }

    func testEveryBuiltInResolvesAllSixteenKeys() {
        for builtIn in AppearanceChoice.allCases where builtIn != .custom {
            let palette = SkinPalette(builtIn)
            for key in SkinColorKey.allCases {
                XCTAssertNotEqual(
                    palette.color(key),
                    Color.clear,
                    "\(builtIn.rawValue) is missing \(key.rawValue)"
                )
            }
        }
    }

    func testCampusNightCarriesTheFinalizedBaseValues() {
        let palette = SkinPalette(.graphite)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette.color(fromHex: "#17191B"))
        XCTAssertEqual(palette.colors[.bgPanel], SkinPalette.color(fromHex: "#202225"))
        XCTAssertEqual(palette.colors[.bgElevated], SkinPalette.color(fromHex: "#202224"))
        XCTAssertEqual(palette.colors[.bgInset], SkinPalette.color(fromHex: "#101314"))
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#ED956F"))
        XCTAssertEqual(palette.colors[.textPrimary], SkinPalette.color(fromHex: "#EBEDEB"))
        XCTAssertFalse(palette.baseIsLight)
    }

    func testCampusCarriesTheFinalizedLightValues() {
        let palette = SkinPalette(.silver)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette.color(fromHex: "#FFFFFF"))
        XCTAssertEqual(palette.colors[.bgPanel], SkinPalette.color(fromHex: "#F8F9FC"))
        XCTAssertEqual(palette.colors[.bgElevated], SkinPalette.color(fromHex: "#F4F6FA"))
        XCTAssertEqual(palette.colors[.bgInset], SkinPalette.color(fromHex: "#E9EFEE"))
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#AE4B29"))
        XCTAssertEqual(palette.colors[.textPrimary], SkinPalette.color(fromHex: "#23242B"))
        XCTAssertTrue(palette.baseIsLight)
    }

    func testCampusControlColorsMatchTheComponentBoards() {
        let night = SkinPalette(.graphite)
        XCTAssertEqual(night.color(.contentBackground), SkinPalette.color(fromHex: "#20272B"))
        XCTAssertEqual(night.color(.navigationBackground), SkinPalette.color(fromHex: "#202225"))
        XCTAssertEqual(night.color(.inspectorBackground), SkinPalette.color(fromHex: "#202224"))
        XCTAssertEqual(night.color(.controlBackground), SkinPalette.color(fromHex: "#26292B"))
        XCTAssertEqual(night.color(.codeBackground), SkinPalette.color(fromHex: "#101314"))
        XCTAssertEqual(night.color(.fieldBackground), SkinPalette.color(fromHex: "#2A363B"))
        XCTAssertEqual(night.color(.selectedBackground), SkinPalette.color(fromHex: "#34383A"))
        XCTAssertEqual(night.color(.primaryText), SkinPalette.color(fromHex: "#EBEDEB"))
        XCTAssertEqual(night.color(.secondaryText), SkinPalette.color(fromHex: "#C0C4C4"))
        XCTAssertEqual(night.color(.metadataText), SkinPalette.color(fromHex: "#9FA6A6"))
        XCTAssertEqual(night.color(.fieldText), SkinPalette.color(fromHex: "#E9F1F1"))
        XCTAssertEqual(night.color(.primaryActionTop), SkinPalette.color(fromHex: "#52716F"))
        XCTAssertEqual(night.color(.primaryActionBottom), SkinPalette.color(fromHex: "#476866"))
        XCTAssertEqual(night.color(.primaryActionText), SkinPalette.color(fromHex: "#E9F1F1"))
        XCTAssertEqual(night.color(.activeText), SkinPalette.color(fromHex: "#FF9B75"))
        XCTAssertEqual(night.color(.waiting), SkinPalette.color(fromHex: "#EFBB79"))
        XCTAssertEqual(night.color(.success), SkinPalette.color(fromHex: "#A4B9A5"))
        XCTAssertEqual(night.color(.failure), SkinPalette.color(fromHex: "#F0A5A5"))
        XCTAssertEqual(night.color(.brandAccent), SkinPalette.color(fromHex: "#ED956F"))

        let campus = SkinPalette(.silver)
        XCTAssertEqual(campus.color(.contentBackground), SkinPalette.color(fromHex: "#FFFFFF"))
        XCTAssertEqual(campus.color(.navigationBackground), SkinPalette.color(fromHex: "#F8F9FC"))
        XCTAssertEqual(campus.color(.inspectorBackground), SkinPalette.color(fromHex: "#F4F6FA"))
        XCTAssertEqual(campus.color(.controlBackground), SkinPalette.color(fromHex: "#F8F9F9"))
        XCTAssertEqual(campus.color(.codeBackground), SkinPalette.color(fromHex: "#E9EFEE"))
        XCTAssertEqual(campus.color(.fieldBackground), SkinPalette.color(fromHex: "#EDF2F1"))
        XCTAssertEqual(campus.color(.selectedBackground), SkinPalette.color(fromHex: "#DEF0EB"))
        XCTAssertEqual(campus.color(.primaryText), SkinPalette.color(fromHex: "#23242B"))
        XCTAssertEqual(campus.color(.secondaryText), SkinPalette.color(fromHex: "#555A62"))
        XCTAssertEqual(campus.color(.metadataText), SkinPalette.color(fromHex: "#585D64"))
        XCTAssertEqual(campus.color(.fieldText), SkinPalette.color(fromHex: "#32444B"))
        XCTAssertEqual(campus.color(.primaryActionTop), SkinPalette.color(fromHex: "#ECF6F5"))
        XCTAssertEqual(campus.color(.primaryActionBottom), SkinPalette.color(fromHex: "#E2F0F1"))
        XCTAssertEqual(campus.color(.primaryActionText), SkinPalette.color(fromHex: "#007D75"))
        XCTAssertEqual(campus.color(.activeText), SkinPalette.color(fromHex: "#007D75"))
        XCTAssertEqual(campus.color(.waiting), SkinPalette.color(fromHex: "#865A25"))
        XCTAssertEqual(campus.color(.success), SkinPalette.color(fromHex: "#307966"))
        XCTAssertEqual(campus.color(.failure), SkinPalette.color(fromHex: "#AA454B"))
        XCTAssertEqual(campus.color(.brandAccent), SkinPalette.color(fromHex: "#AE4B29"))
    }

    func testCampusTypographyMatchesTheNativeTypeGuide() {
        XCTAssertEqual(CampusTypography.sessionTitle.size, 23)
        XCTAssertEqual(CampusTypography.sessionTitle.lineHeight, 28)
        XCTAssertEqual(CampusTypography.body.size, 15)
        XCTAssertEqual(CampusTypography.body.lineHeight, 21)
        XCTAssertEqual(CampusTypography.command.size, 13)
        XCTAssertEqual(CampusTypography.command.lineHeight, 18)
        XCTAssertEqual(CampusTypography.metadata.size, 12)
        XCTAssertEqual(CampusTypography.metadata.lineHeight, 17)
    }

    func testCampusControlMeasurementsMatchTheComponentBoards() {
        XCTAssertEqual(CampusControlMetrics.touchTarget, 44)
        XCTAssertEqual(CampusControlMetrics.symbolSize, 20)
        XCTAssertEqual(CampusControlMetrics.buttonSurfaceHeight, 35)
        XCTAssertEqual(CampusControlMetrics.fieldSurfaceHeight, 32)
        XCTAssertEqual(CampusControlMetrics.segmentSurfaceHeight, 32)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionHeight, 28)
        XCTAssertEqual(CampusControlMetrics.controlCornerRadius, 7)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionCornerRadius, 6)
        XCTAssertLessThan(CampusControlMetrics.disabledOpacity, 1)
        XCTAssertLessThan(CampusControlMetrics.pressedOpacity, 1)
        XCTAssertLessThan(CampusControlMetrics.pressedScale, 1)
    }

    func testCampusSymbolsMatchTheNativeControlsBoard() {
        XCTAssertEqual(
            CampusSymbol.allCases.map(\.rawValue),
            [
                "sidebar.left", "sidebar.right", "plus", "magnifyingglass",
                "archivebox", "terminal", "folder", "gearshape", "doc.text",
                "photo", "paperclip", "square.and.arrow.down",
                "arrow.triangle.branch", "cpu", "brain", "hand.raised",
                "play.fill", "pencil", "xmark", "stop.fill", "checkmark",
                "clock", "arrow.clockwise", "slider.horizontal.3",
            ]
        )
    }

    func testTerminalSpotValues() {
        // Exact values from design-tokens.md for the default skin.
        let palette = SkinPalette(.terminal)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette.color(fromHex: "#0A0E0A"))
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#4AFF8A"))
        XCTAssertEqual(palette.colors[.accentSoft], SkinPalette.color(fromHex: "#16301F"))
        XCTAssertEqual(palette.colors[.errSoft], SkinPalette.color(fromHex: "#FF5F571F"))
        XCTAssertEqual(palette.colors[.info], SkinPalette.color(fromHex: "#4AC8FF"))
    }

    func testPaperIsTheLightSkin() {
        let palette = SkinPalette(.paper)
        // Paper's bg-base is light; a quick luminance sanity check through
        // the parsed hex values.
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette.color(fromHex: "#F2F0E9"))
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#0E7A3D"))
    }

    func testCustomPaletteUsesStoredColors() {
        var colors = SkinPalette.baseColorsHex(for: .dusk)
        colors["accent"] = "#123456"
        let palette = SkinPalette(colors: colors)
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#123456"))
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette.color(fromHex: "#14141D"))
    }

    func testCustomPaletteFallsBackToTheBaseForMissingKeys() {
        let palette = SkinPalette(colors: ["accent": "#ABCDEF"])
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#ABCDEF"))
        // Everything else inherits the base appearance default.
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette(.graphite).colors[.bgBase])
    }

    func testBaseColorsHexCarriesAllSixteenKeys() {
        for builtIn in AppearanceChoice.allCases where builtIn != .custom {
            let hexes = SkinPalette.baseColorsHex(for: builtIn)
            XCTAssertEqual(hexes.count, 16, "\(builtIn.rawValue)")
            for key in SkinColorKey.allCases {
                XCTAssertNotNil(hexes[key.rawValue])
            }
        }
        XCTAssertTrue(SkinPalette.baseColorsHex(for: .custom).isEmpty)
    }

    func testHexParsingAcceptsSixAndEightDigitsOnly() throws {
        func components(_ hex: String) throws -> (Double, Double, Double, Double) {
            let color = SkinPalette.color(fromHex: hex)
            // Render through UIColor to read the components back.
            let uiColor = UIColor(color)
            var red: CGFloat = 0
            var green: CGFloat = 0
            var blue: CGFloat = 0
            var alpha: CGFloat = 0
            try uiColor.getRed(&red, green: &green, blue: &blue, alpha: &alpha)
            return (Double(red), Double(green), Double(blue), Double(alpha))
        }
        let six = try components("#4AFF8A")
        XCTAssertEqual(six.0, 74.0 / 255, accuracy: 0.001)
        XCTAssertEqual(six.1, 255.0 / 255, accuracy: 0.001)
        XCTAssertEqual(six.2, 138.0 / 255, accuracy: 0.001)
        XCTAssertEqual(six.3, 1.0, accuracy: 0.001)

        let eight = try components("#FF5F571F")
        XCTAssertEqual(eight.0, 255.0 / 255, accuracy: 0.001)
        XCTAssertEqual(eight.3, 31.0 / 255, accuracy: 0.001)

        // Invalid values fall back to clear instead of crashing.
        _ = SkinPalette.color(fromHex: "#12345")
        _ = SkinPalette.color(fromHex: "zzzzzz")
        _ = SkinPalette.color(fromHex: "")
    }

    func testPreferredColorSchemeFollowsTheBaseLuminance() {
        // Campus and Paper are the light built-ins; every other built-in is
        // dark.
        XCTAssertEqual(SkinPalette(.silver).preferredColorScheme, .light)
        XCTAssertEqual(SkinPalette(.paper).preferredColorScheme, .light)
        XCTAssertTrue(SkinPalette(.silver).baseIsLight)
        XCTAssertTrue(SkinPalette(.paper).baseIsLight)
        for darkSkin in AppearanceChoice.allCases
        where darkSkin != .paper && darkSkin != .silver && darkSkin != .custom {
            XCTAssertEqual(
                SkinPalette(darkSkin).preferredColorScheme, .dark,
                "\(darkSkin.rawValue) should force the dark scheme"
            )
        }
        // A custom skin decides from its own bg-base; missing values stay
        // dark (the Campus Night default).
        XCTAssertTrue(SkinPalette(colors: ["bg-base": "#FFFFFF"]).baseIsLight)
        XCTAssertFalse(SkinPalette(colors: ["accent": "#FFFFFF"]).baseIsLight)
        // The design allows 6- and 8-digit hex; the alpha byte of an
        // 8-digit background must not flip the scheme decision.
        XCTAssertTrue(SkinPalette(colors: ["bg-base": "#F2F0E9FF"]).baseIsLight)
        XCTAssertFalse(SkinPalette(colors: ["bg-base": "#0A0E0AFF"]).baseIsLight)
        XCTAssertFalse(SkinPalette(colors: ["bg-base": "#12"]).baseIsLight)
    }

    func testCustomSkinWireModelRoundTrip() throws {
        let json = """
        {
          "id": "skin_1",
          "name": "My Paper",
          "base_skin": "paper",
          "colors": {"bg-base": "#f2f0e9", "accent": "#0e7a3d"},
          "created_at": "2026-11-11T08:30:12.345Z",
          "updated_at": "2026-11-11T08:30:12.345Z"
        }
        """
        let skin = try JSONDecoder().decode(CustomSkin.self, from: Data(json.utf8))
        XCTAssertEqual(skin.id, "skin_1")
        XCTAssertEqual(skin.baseSkin, "paper")
        XCTAssertEqual(skin.colors["bg-base"], "#f2f0e9")

        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let data = try encoder.encode(
            CustomSkinWriteBody(name: "Mine", baseSkin: nil, colors: skin.colors)
        )
        let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        XCTAssertEqual(object?["name"] as? String, "Mine")
        XCTAssertEqual(object?["base_skin"] as? NSNull, NSNull(), "an absent base skin encodes as null")
        XCTAssertNotNil(object?["colors"] as? [String: Any])
    }
}
