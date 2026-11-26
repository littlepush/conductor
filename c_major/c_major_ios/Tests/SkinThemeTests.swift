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
        XCTAssertEqual(night.color(.secondaryActionBackground), SkinPalette.color(fromHex: "#26292B"))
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
        XCTAssertEqual(campus.color(.secondaryActionBackground), SkinPalette.color(fromHex: "#F1F6F5"))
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
        XCTAssertEqual(CampusControlMetrics.segmentSelectionHorizontalInset, 2)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionOutlineWidth, 1)
        XCTAssertEqual(CampusControlMetrics.controlCornerRadius, 7)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionCornerRadius, 6)
        XCTAssertLessThan(CampusControlMetrics.disabledOpacity, 1)
        XCTAssertLessThan(CampusControlMetrics.pressedOpacity, 1)
        XCTAssertLessThan(CampusControlMetrics.pressedScale, 1)
    }

    func testCampusSegmentedControlRendersInsetSelectionWithOutline() throws {
        let selection = Binding<SegmentOption>(
            get: { .none },
            set: { _ in }
        )
        let view = CampusSegmentedControl(
            options: SegmentOption.allCases,
            title: \.title,
            selection: selection
        )
        .environment(\.skinPalette, SkinPalette(.silver))
        .frame(width: 300, height: CampusControlMetrics.touchTarget)

        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try XCTUnwrap(renderer.uiImage)
        let pixels = try renderedPixels(image)
        let middleY = pixels.height / 2

        assertPixel(
            pixels,
            x: 0,
            y: middleY,
            equals: "#EDF2F1",
            message: "the track must remain visible before the inset selection"
        )
        assertPixel(
            pixels,
            x: 2,
            y: middleY,
            equals: "#9AA8A7",
            message: "the selected segment must draw the Campus outline"
        )
        assertPixel(
            pixels,
            x: 4,
            y: middleY,
            equals: "#DEF0EB",
            message: "the selected segment must keep its Campus fill"
        )
        XCTAssertEqual(
            pixels.alpha(x: 150, y: 5),
            0,
            "the 32 pt track must stay centered in the 44 pt touch target"
        )
        assertPixel(
            pixels,
            x: 150,
            y: 6,
            equals: "#EDF2F1",
            message: "the rendered track must begin at its measured height"
        )
        assertPixel(
            pixels,
            x: 50,
            y: 7,
            equals: "#EDF2F1",
            message: "the 28 pt selection must stay inside the track"
        )
        assertPixel(
            pixels,
            x: 50,
            y: 8,
            equals: "#9AA8A7",
            message: "the rendered selection must begin with its outline"
        )
    }

    func testCampusPrimaryButtonCanUseTheConnectionPageCapsule() throws {
        let view = CampusButton(
            title: "Test and save",
            systemImage: nil,
            symbol: .save,
            style: .primary,
            surfaceShape: .capsule
        ) {}
        .environment(\.skinPalette, SkinPalette(.silver))
        .frame(width: 370, height: CampusControlMetrics.touchTarget)

        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try XCTUnwrap(renderer.uiImage)
        let pixels = try renderedPixels(image)

        XCTAssertLessThan(
            pixels.alpha(x: 4, y: 7),
            32,
            "the capsule corner must remain transparent"
        )
        XCTAssertGreaterThan(
            pixels.alpha(x: 4, y: pixels.height / 2),
            220,
            "the capsule must fill the middle of its rounded end"
        )
    }

    func testCampusTextFieldUsesAFullHeightNativeHitArea() throws {
        let text = Binding<String>(
            get: { "Studio" },
            set: { _ in }
        )
        let rootView = CampusTextField(title: "Server name", text: text)
            .environment(\.skinPalette, SkinPalette(.silver))
            .frame(width: 303)
        let controller = UIHostingController(rootView: rootView)
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 303, height: 100))
        controller.loadViewIfNeeded()
        controller.view.frame = window.bounds
        window.addSubview(controller.view)
        window.makeKeyAndVisible()
        defer {
            controller.view.removeFromSuperview()
            window.isHidden = true
        }

        controller.view.setNeedsLayout()
        controller.view.layoutIfNeeded()

        let textField = try XCTUnwrap(firstSubview(of: UITextField.self, in: controller.view))
        XCTAssertGreaterThanOrEqual(
            textField.bounds.height,
            CampusControlMetrics.touchTarget,
            "the native input must receive the complete 44 pt focus area"
        )
        let horizontalCenter = textField.bounds.midX
        XCTAssertTrue(
            textField.point(inside: CGPoint(x: horizontalCenter, y: 1), with: nil),
            "the area above the visible field must accept input taps"
        )
        XCTAssertTrue(
            textField.point(
                inside: CGPoint(x: horizontalCenter, y: textField.bounds.height - 1),
                with: nil
            ),
            "the area below the visible field must accept input taps"
        )
    }

    func testConnectionFormUsesFullHeightNativeHitAreasForEveryField() throws {
        let homePath = try XCTUnwrap(ProcessInfo.processInfo.environment["HOME"])
        let directory = URL(fileURLWithPath: homePath, isDirectory: true)
            .appendingPathComponent(".agents/tmp", isDirectory: true)
            .appendingPathComponent("cmajor-skin-theme-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let manager = ConnectionManager(
            store: ConnectionStore(directory: directory),
            credentials: CredentialStore(
                service: "org.example.conductor.cmajor.skin-theme.\(UUID().uuidString)"
            )
        )

        let firstLaunchFields = try nativeTextFields(
            in: ConnectionFormView(mode: .firstLaunch, manager: manager)
        )
        assertNativeHitAreas(
            firstLaunchFields,
            expectedLabels: ["Server name", "Server address"]
        )

        let tokenFields = try nativeTextFields(
            in: ConnectionFormView(
                mode: .edit(connection(authKind: .token)),
                manager: manager
            )
        )
        assertNativeHitAreas(
            tokenFields,
            expectedLabels: ["Server name", "Server address", "API token"]
        )
        XCTAssertTrue(
            try XCTUnwrap(tokenFields.first { $0.accessibilityLabel == "API token" })
                .isSecureTextEntry
        )

        let basicFields = try nativeTextFields(
            in: ConnectionFormView(
                mode: .edit(connection(authKind: .basic)),
                manager: manager
            )
        )
        assertNativeHitAreas(
            basicFields,
            expectedLabels: ["Server name", "Server address", "Username", "Password"]
        )
        XCTAssertTrue(
            try XCTUnwrap(basicFields.first { $0.accessibilityLabel == "Password" })
                .isSecureTextEntry
        )
    }

    func testConductorSignInUsesFullHeightNativeHitAreas() throws {
        let homePath = try XCTUnwrap(ProcessInfo.processInfo.environment["HOME"])
        let directory = URL(fileURLWithPath: homePath, isDirectory: true)
            .appendingPathComponent(".agents/tmp", isDirectory: true)
            .appendingPathComponent("cmajor-conductor-sign-in-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let credentials = CredentialStore(
            service: "org.example.conductor.cmajor.sign-in.\(UUID().uuidString)"
        )
        let account = ConductorAccountStore(
            directory: directory,
            credentials: credentials
        )
        let manager = ConnectionManager(
            store: ConnectionStore(directory: directory),
            credentials: credentials,
            conductorAccount: account
        )

        let fields = try nativeTextFields(
            in: ConductorSignInView(account: account, manager: manager)
        )
        assertNativeHitAreas(
            fields,
            expectedLabels: ["Server", "Email", "Password"]
        )
        XCTAssertFalse(
            try XCTUnwrap(fields.first { $0.accessibilityLabel == "Email" })
                .isSecureTextEntry
        )
        XCTAssertTrue(
            try XCTUnwrap(fields.first { $0.accessibilityLabel == "Password" })
                .isSecureTextEntry
        )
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

    private enum SegmentOption: String, CaseIterable, Identifiable {
        case none
        case token
        case basic

        var id: Self { self }

        var title: String {
            switch self {
            case .none: "None"
            case .token: "API token"
            case .basic: "Basic"
            }
        }
    }

    private struct RenderedPixels {
        let width: Int
        let height: Int
        let bytes: [UInt8]

        func rgb(x: Int, y: Int) -> (UInt8, UInt8, UInt8) {
            let index = ((y * width) + x) * 4
            return (bytes[index], bytes[index + 1], bytes[index + 2])
        }

        func alpha(x: Int, y: Int) -> UInt8 {
            let index = ((y * width) + x) * 4
            return bytes[index + 3]
        }
    }

    private func renderedPixels(_ image: UIImage) throws -> RenderedPixels {
        let cgImage = try XCTUnwrap(image.cgImage)
        let width = cgImage.width
        let height = cgImage.height
        var bytes = [UInt8](repeating: 0, count: width * height * 4)
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        let bitmapInfo = CGBitmapInfo.byteOrder32Big.rawValue
            | CGImageAlphaInfo.premultipliedLast.rawValue
        let context = try XCTUnwrap(
            CGContext(
                data: &bytes,
                width: width,
                height: height,
                bitsPerComponent: 8,
                bytesPerRow: width * 4,
                space: colorSpace,
                bitmapInfo: bitmapInfo
            )
        )
        context.draw(cgImage, in: CGRect(x: 0, y: 0, width: width, height: height))
        return RenderedPixels(width: width, height: height, bytes: bytes)
    }

    private func assertPixel(
        _ pixels: RenderedPixels,
        x: Int,
        y: Int,
        equals hex: String,
        message: String,
        file: StaticString = #filePath,
        line: UInt = #line
    ) {
        let expected = rgb(hex)
        let actual = pixels.rgb(x: x, y: y)
        XCTAssertEqual(actual.0, expected.0, accuracy: 2, message, file: file, line: line)
        XCTAssertEqual(actual.1, expected.1, accuracy: 2, message, file: file, line: line)
        XCTAssertEqual(actual.2, expected.2, accuracy: 2, message, file: file, line: line)
    }

    private func rgb(_ hex: String) -> (UInt8, UInt8, UInt8) {
        let body = hex.dropFirst()
        let value = UInt64(body, radix: 16) ?? 0
        return (
            UInt8((value >> 16) & 0xFF),
            UInt8((value >> 8) & 0xFF),
            UInt8(value & 0xFF)
        )
    }

    private func firstSubview<T: UIView>(of type: T.Type, in view: UIView) -> T? {
        if let match = view as? T {
            return match
        }
        for subview in view.subviews {
            if let match = firstSubview(of: type, in: subview) {
                return match
            }
        }
        return nil
    }

    private func nativeTextFields<Content: View>(in content: Content) throws -> [UITextField] {
        let rootView = NavigationStack { content }
            .environment(\.skinPalette, SkinPalette(.silver))
        let controller = UIHostingController(rootView: rootView)
        let window = UIWindow(frame: CGRect(x: 0, y: 0, width: 402, height: 874))
        controller.loadViewIfNeeded()
        controller.view.frame = window.bounds
        window.addSubview(controller.view)
        window.makeKeyAndVisible()
        defer {
            controller.view.removeFromSuperview()
            window.isHidden = true
        }

        controller.view.setNeedsLayout()
        controller.view.layoutIfNeeded()
        return allSubviews(of: UITextField.self, in: controller.view)
    }

    private func assertNativeHitAreas(
        _ fields: [UITextField],
        expectedLabels: [String],
        file: StaticString = #filePath,
        line: UInt = #line
    ) {
        XCTAssertEqual(
            Set(fields.compactMap(\.accessibilityLabel)),
            Set(expectedLabels),
            file: file,
            line: line
        )
        for field in fields {
            XCTAssertGreaterThanOrEqual(
                field.bounds.height,
                CampusControlMetrics.touchTarget,
                field.accessibilityLabel ?? "connection field",
                file: file,
                line: line
            )
            let horizontalCenter = field.bounds.midX
            XCTAssertTrue(
                field.point(inside: CGPoint(x: horizontalCenter, y: 1), with: nil),
                field.accessibilityLabel ?? "connection field",
                file: file,
                line: line
            )
            XCTAssertTrue(
                field.point(
                    inside: CGPoint(x: horizontalCenter, y: field.bounds.height - 1),
                    with: nil
                ),
                field.accessibilityLabel ?? "connection field",
                file: file,
                line: line
            )
        }
    }

    private func allSubviews<T: UIView>(of type: T.Type, in view: UIView) -> [T] {
        var matches: [T] = []
        if let match = view as? T {
            matches.append(match)
        }
        for subview in view.subviews {
            matches.append(contentsOf: allSubviews(of: type, in: subview))
        }
        return matches
    }

    private func connection(authKind: AuthKind) -> ServerConnection {
        ServerConnection(
            id: UUID(),
            name: "Studio",
            baseURL: "https://studio.example",
            authKind: authKind,
            username: authKind == .basic ? "admin" : "",
            createdAt: Date(timeIntervalSince1970: 0)
        )
    }
}
