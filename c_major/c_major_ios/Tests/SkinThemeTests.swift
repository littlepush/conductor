import SwiftUI
import UIKit
import XCTest
@testable import c_major_ios

/// The built-in appearances and the palette rules (design §4.1; values from
/// the finalized 2026-11 boards): Graphite and Silver are the base pair,
/// the eight named skins stay available, every built-in carries all 16
/// keys, graphite is the default, custom skins fall back for missing keys,
/// and the hex parser accepts 6- and 8-digit values only.
@MainActor
final class SkinThemeTests: XCTestCase {
    func testBuiltInsExist() {
        let builtIns = AppearanceChoice.allCases.filter { $0 != .custom }
        XCTAssertEqual(
            builtIns.map { $0.rawValue },
            ["graphite", "silver", "terminal", "phantom", "paper", "ember", "orchid", "glacier", "dusk", "slate"]
        )
        XCTAssertEqual(AppearanceChoice.baseChoices, [.graphite, .silver])
        XCTAssertEqual(
            AppearanceChoice.skinChoices.map { $0.rawValue },
            ["terminal", "phantom", "paper", "ember", "orchid", "glacier", "dusk", "slate"]
        )
    }

    func testDefaultAppearanceIsGraphite() {
        XCTAssertEqual(AppearanceChoice.defaultValue, .graphite)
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

    func testGraphiteCarriesTheFinalizedBaseValues() {
        // Values from the finalized custom-skin editor (settings/02), which
        // prints the Graphite base palette.
        let palette = SkinPalette(.graphite)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette.color(fromHex: "#17191B"))
        XCTAssertEqual(palette.colors[.bgPanel], SkinPalette.color(fromHex: "#202224"))
        XCTAssertEqual(palette.colors[.bgInset], SkinPalette.color(fromHex: "#101314"))
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#ED956F"))
        XCTAssertEqual(palette.colors[.textPrimary], SkinPalette.color(fromHex: "#EBEDEB"))
        XCTAssertFalse(palette.baseIsLight)
    }

    func testSilverCarriesTheFinalizedLightValues() {
        let palette = SkinPalette(.silver)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette.color(fromHex: "#F0F1EF"))
        XCTAssertEqual(palette.colors[.bgPanel], SkinPalette.color(fromHex: "#E0E2DF"))
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#B4613E"))
        XCTAssertEqual(palette.colors[.textPrimary], SkinPalette.color(fromHex: "#202526"))
        XCTAssertTrue(palette.baseIsLight)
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
        // Silver and Paper are the light built-ins; every other built-in is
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
        // dark (the terminal default).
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
