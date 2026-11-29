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
    func testFixedSettingsSectionArgumentsSelectEveryRootPage() {
        for section in SettingsShellView.Section.allCases {
            XCTAssertEqual(
                PadRootView.fixedSettingsSection(
                    arguments: ["c_major_ios", "--fixed-settings-section", section.rawValue]
                ),
                section
            )
        }
        XCTAssertEqual(
            PadRootView.fixedSettingsSection(
                arguments: ["c_major_ios", "--fixed-settings-about"]
            ),
            .about
        )
        XCTAssertNil(
            PadRootView.fixedSettingsSection(
                arguments: ["c_major_ios", "--fixed-settings-section", "unknown"]
            )
        )
        XCTAssertNil(PadRootView.fixedSettingsSection(arguments: ["c_major_ios"]))
    }

    func testSettingsFontsAreRegisteredByTheHostApp() {
        XCTAssertNotNil(UIFont(name: "Inter-Regular", size: 12))
        XCTAssertNotNil(UIFont(name: "Inter-Medium", size: 12))
        XCTAssertNotNil(UIFont(name: "Inter-SemiBold", size: 12))
    }

    func testSettingsTextStylesGrowWithAccessibilityText() throws {
        func renderedSize(
            _ style: SettingsTextStyle,
            dynamicTypeSize: DynamicTypeSize
        ) throws -> CGSize {
            let view = Text("Settings")
                .settingsTextStyle(style)
                .environment(\.dynamicTypeSize, dynamicTypeSize)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 1
            return try XCTUnwrap(renderer.uiImage).size
        }

        for style in [
            SettingsTextStyle.navigationTitle,
            .brand,
            .category,
            .selectedCategory,
            .action,
            .breadcrumb,
            .pageTitle,
            .identityTitle,
            .detailBody,
            .detailSectionTitle,
            .keyValueLabel,
            .keyValueValue,
            .detailFootnote,
        ] {
            let defaultSize = try renderedSize(style, dynamicTypeSize: .medium)
            let accessibilitySize = try renderedSize(style, dynamicTypeSize: .accessibility5)

            XCTAssertGreaterThan(accessibilitySize.width, defaultSize.width)
            XCTAssertGreaterThan(accessibilitySize.height, defaultSize.height)
        }
    }

    func testAboutIdentityGrowsWithAccessibilityText() throws {
        func renderedHeight(_ dynamicTypeSize: DynamicTypeSize) throws -> CGFloat {
            let view = SettingsIdentityBlock(
                markName: "SettingsAboutMark",
                title: "Conductor",
                subtitle: "Native client for iPhone and iPad"
            )
                .environment(\.skinPalette, SkinPalette(.silver))
                .environment(\.dynamicTypeSize, dynamicTypeSize)
                .frame(width: 600, alignment: .leading)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 1
            return try XCTUnwrap(renderer.uiImage).size.height
        }

        let defaultHeight = try renderedHeight(.medium)
        let accessibilityHeight = try renderedHeight(.accessibility5)

        XCTAssertEqual(defaultHeight, SettingsLayoutMetrics.identityMarkSize, accuracy: 0.5)
        XCTAssertGreaterThan(accessibilityHeight, defaultHeight)
    }

    func testAboutFootnoteWrapsWithinNarrowContentWidth() throws {
        func renderedSize(width: CGFloat) throws -> CGSize {
            let view = SettingsDetailFootnote(
                text: "Sessions, templates and statistics live on the server. The device keeps connections, credentials, drafts and appearance choices.",
                wideText: "Sessions, templates and statistics live on the server. The device keeps connections, credentials, drafts and appearance\nchoices."
            )
                .environment(\.skinPalette, SkinPalette(.silver))
                .environment(\.dynamicTypeSize, .medium)
                .frame(width: width, alignment: .leading)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 1
            return try XCTUnwrap(renderer.uiImage).size
        }

        let wideSize = try renderedSize(width: 730)
        let narrowSize = try renderedSize(width: 300)

        XCTAssertEqual(narrowSize.width, 300, accuracy: 0.5)
        XCTAssertGreaterThan(narrowSize.height, wideSize.height)
    }

    func testSettingsServerFooterShowsTheCompleteServerName() throws {
        func renderedHeight(name: String) throws -> CGFloat {
            let view = SettingsServerFooterText(name: name, status: .connected)
                .environment(\.skinPalette, SkinPalette(.silver))
                .frame(width: 140, alignment: .leading)
            let renderer = ImageRenderer(content: view)
            renderer.scale = 1
            return try XCTUnwrap(renderer.uiImage).size.height
        }

        let shortNameHeight = try renderedHeight(name: "Studio")
        let longNameHeight = try renderedHeight(
            name: "Production coordination server in Shanghai"
        )

        XCTAssertGreaterThan(longNameHeight, shortNameHeight)
    }

    func testConductorMarkUsesExportedOpticalSizeArtwork() throws {
        XCTAssertEqual(
            ConductorMarkArtwork.imageName(palette: SkinPalette(.silver), size: 20),
            "DesignLogoSilver20"
        )
        XCTAssertEqual(
            ConductorMarkArtwork.imageName(palette: SkinPalette(.graphite), size: 32),
            "DesignLogoGraphite32"
        )
        XCTAssertEqual(
            ConductorMarkArtwork.imageName(palette: SkinPalette(.paper), size: 60),
            "DesignLogoSilver60"
        )
        XCTAssertEqual(ConductorMarkArtwork.batonImageName(size: 20), "DesignLogoBaton20")
        XCTAssertEqual(ConductorMarkArtwork.batonImageName(size: 32), "DesignLogoBaton32")
        XCTAssertEqual(ConductorMarkArtwork.batonImageName(size: 60), "DesignLogoBaton60")
        XCTAssertTrue(SkinPalette(.graphite).conductorMarkPreservesArtworkColors)
        XCTAssertTrue(SkinPalette(.silver).conductorMarkPreservesArtworkColors)
        XCTAssertFalse(SkinPalette(.paper).conductorMarkPreservesArtworkColors)
        XCTAssertFalse(
            SkinPalette(colors: ["accent": "#123456"])
                .conductorMarkPreservesArtworkColors
        )
        let pageAssets = [
            "DesignLogoSilver20", "DesignLogoSilver32", "DesignLogoSilver60",
            "DesignLogoGraphite20", "DesignLogoGraphite32", "DesignLogoGraphite60",
            "DesignLogoBaton20", "DesignLogoBaton32", "DesignLogoBaton60",
            "SettingsConductorMark", "SettingsAboutMark",
            "SettingsAppearanceIcon", "SettingsServersIcon", "SettingsTemplatesIcon",
            "SettingsProvidersIcon", "SettingsExtensionsIcon", "SettingsStorageIcon",
            "SettingsStatisticsIcon", "SettingsAboutIcon", "SettingsChevronIcon",
            "SettingsServerIcon", "SettingsCloseIcon",
            "SettingsExtensionsSyncIcon", "SettingsExtensionsAgentsIcon",
            "SettingsExtensionsMCPServersIcon", "SettingsExtensionsSkillsIcon",
            "BrowserCloseIcon", "BrowserMinimizeIcon", "BrowserBackIcon",
            "BrowserForwardIcon", "BrowserLayersIcon", "BrowserRefreshIcon",
            "BrowserLockIcon", "BrowserWebIcon", "BrowserExpandIcon",
            "BrowserCollapseIcon", "BrowserMoveIcon", "BrowserBookIcon", "BrowserLinkIcon",
        ]
        for name in pageAssets + DesignAssetCatalog.assetNames {
            XCTAssertNotNil(UIImage(named: name), "Missing design asset: \(name)")
        }

    }

    func testExtensionHubIconsKeepTheirExportedSizes() throws {
        let assetNames = [
            "SettingsExtensionsSyncIcon",
            "SettingsExtensionsAgentsIcon",
            "SettingsExtensionsMCPServersIcon",
            "SettingsExtensionsSkillsIcon",
        ]

        for assetName in assetNames {
            let icon = DesignIcon(assetName)
            let renderer = ImageRenderer(content: icon)
            renderer.scale = 1
            XCTAssertEqual(
                try XCTUnwrap(renderer.uiImage).size,
                CGSize(width: 22, height: 22)
            )
        }
    }

    func testPadNewSessionIconUsesExportedPencil() {
        XCTAssertEqual(
            DesignAssetCatalog.assetName(for: "square.and.pencil"),
            "DesignSymbolPencil"
        )
    }

    func testComposerActionsHaveVisibleExportedIcons() {
        for symbol in [
            "arrow.up.circle.fill", "arrow.turn.down.left", "stop.fill", "checkmark"
        ] {
            let assetName = DesignAssetCatalog.assetName(for: symbol)
            XCTAssertNotNil(assetName, "Missing composer icon mapping: \(symbol)")
            if let assetName {
                XCTAssertNotNil(UIImage(named: assetName), "Missing composer icon asset: \(assetName)")
            }
        }
    }

    func testGroupSixScreensOnlyRenderExportedIcons() throws {
        let sourcesURL = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources")
        let settingsURL = sourcesURL.appendingPathComponent("Pad/Settings")
        let fixedFiles = [
            sourcesURL.appendingPathComponent("Pad/BrandMark17.swift"),
            sourcesURL.appendingPathComponent("Shared/Views/DesignAssets.swift"),
            sourcesURL.appendingPathComponent("Shared/Views/GlassControls.swift"),
            sourcesURL.appendingPathComponent("Shared/Views/ComposerParts.swift"),
            sourcesURL.appendingPathComponent("Shared/Views/MessageOptionsArtwork.swift"),
            sourcesURL.appendingPathComponent("Shared/Web/WebOverlayView.swift"),
        ]
        let settingsFiles = try FileManager.default.contentsOfDirectory(
            at: settingsURL,
            includingPropertiesForKeys: nil
        ).filter { $0.pathExtension == "swift" }
        let systemImagePattern = try NSRegularExpression(
            pattern: #"systemImage:\s*\"([^\"]+)\""#
        )

        for fileURL in settingsFiles + fixedFiles {
            let source = try String(contentsOf: fileURL, encoding: .utf8)
            XCTAssertFalse(
                source.contains("Image(systemName:"),
                "\(fileURL.lastPathComponent) renders a system icon directly"
            )
            XCTAssertFalse(
                source.contains("UIImage(systemName:"),
                "\(fileURL.lastPathComponent) renders a system icon directly"
            )
            for line in source.split(separator: "\n") {
                XCTAssertFalse(
                    line.contains("Label(") && line.contains("systemImage:"),
                    "\(fileURL.lastPathComponent) renders a system icon through Label"
                )
            }

            let range = NSRange(source.startIndex..<source.endIndex, in: source)
            for match in systemImagePattern.matches(in: source, range: range) {
                guard let nameRange = Range(match.range(at: 1), in: source) else { continue }
                let name = String(source[nameRange])
                XCTAssertNotNil(
                    DesignAssetCatalog.assetName(for: name),
                    "\(fileURL.lastPathComponent) requests an icon that was not exported: \(name)"
                )
            }
        }
    }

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

    func testDefaultAppearanceIsCampus() {
        // a9e1fc4f: first use is Campus (silver) so the login screen and
        // the shell after sign-in share one skin with no jump.
        XCTAssertEqual(AppearanceChoice.defaultValue, .silver)
        XCTAssertEqual(AppearanceChoice.defaultValue.displayName, "Campus")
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
        XCTAssertEqual(night.color(.navigationBottomBackground), SkinPalette.color(fromHex: "#202225"))
        XCTAssertEqual(night.color(.inspectorBackground), SkinPalette.color(fromHex: "#202224"))
        XCTAssertEqual(night.color(.controlBackground), SkinPalette.color(fromHex: "#26292B"))
        XCTAssertEqual(night.color(.secondaryActionBackground), SkinPalette.color(fromHex: "#26292B"))
        XCTAssertEqual(night.color(.appearanceCardBackground), SkinPalette.color(fromHex: "#202224"))
        XCTAssertEqual(night.color(.appearancePreviewAccent), SkinPalette.color(fromHex: "#34383A"))
        XCTAssertEqual(night.color(.optionsPanelBackground), SkinPalette.color(fromHex: "#202224"))
        XCTAssertEqual(
            night.color(.messageOptionsSecondaryText),
            SkinPalette.color(fromHex: "#C0C4C4")
        )
        XCTAssertEqual(
            night.color(.messageOptionsDragIndicator),
            SkinPalette.color(fromHex: "#C0C4C4")
        )
        XCTAssertEqual(
            night.color(.messageOptionsActionBackground),
            SkinPalette.color(fromHex: "#476866")
        )
        XCTAssertEqual(
            night.color(.messageOptionsActionText),
            SkinPalette.color(fromHex: "#E9F1F1")
        )
        XCTAssertEqual(
            night.color(.settingsContentIcon),
            SkinPalette.color(fromHex: "#C0C4C4")
        )
        XCTAssertEqual(
            night.color(.settingsNavigationChevron),
            SkinPalette.color(fromHex: "#C0C4C4")
        )
        XCTAssertEqual(night.color(.codeBackground), SkinPalette.color(fromHex: "#101314"))
        XCTAssertEqual(night.color(.fieldBackground), SkinPalette.color(fromHex: "#2A363B"))
        XCTAssertEqual(night.color(.selectedBackground), SkinPalette.color(fromHex: "#34383A"))
        XCTAssertEqual(night.color(.primaryText), SkinPalette.color(fromHex: "#EBEDEB"))
        XCTAssertEqual(night.color(.secondaryText), SkinPalette.color(fromHex: "#C0C4C4"))
        XCTAssertEqual(night.color(.metadataText), SkinPalette.color(fromHex: "#9FA6A6"))
        XCTAssertEqual(night.color(.fieldText), SkinPalette.color(fromHex: "#E9F1F1"))
        XCTAssertEqual(night.color(.choiceText), SkinPalette.color(fromHex: "#EBEDEB"))
        XCTAssertEqual(night.color(.primaryActionTop), SkinPalette.color(fromHex: "#52716F"))
        XCTAssertEqual(night.color(.primaryActionBottom), SkinPalette.color(fromHex: "#476866"))
        XCTAssertEqual(night.color(.primaryActionText), SkinPalette.color(fromHex: "#E9F1F1"))
        XCTAssertEqual(night.color(.activeText), SkinPalette.color(fromHex: "#FF9B75"))
        XCTAssertEqual(
            night.color(.choiceSelectedText),
            SkinPalette.color(fromHex: "#FF9B75")
        )
        XCTAssertEqual(night.color(.waiting), SkinPalette.color(fromHex: "#EFBB79"))
        XCTAssertEqual(night.color(.success), SkinPalette.color(fromHex: "#A4B9A5"))
        XCTAssertEqual(night.color(.failure), SkinPalette.color(fromHex: "#F0A5A5"))
        XCTAssertEqual(night.color(.brandAccent), SkinPalette.color(fromHex: "#ED956F"))

        let campus = SkinPalette(.silver)
        XCTAssertEqual(campus.color(.contentBackground), SkinPalette.color(fromHex: "#FFFFFF"))
        XCTAssertEqual(campus.color(.navigationBackground), SkinPalette.color(fromHex: "#F8F9FC"))
        XCTAssertEqual(campus.color(.navigationBottomBackground), SkinPalette.color(fromHex: "#F7F8FB"))
        XCTAssertEqual(campus.color(.inspectorBackground), SkinPalette.color(fromHex: "#F4F6FA"))
        XCTAssertEqual(campus.color(.controlBackground), SkinPalette.color(fromHex: "#F8F9F9"))
        XCTAssertEqual(campus.color(.secondaryActionBackground), SkinPalette.color(fromHex: "#F1F6F5"))
        XCTAssertEqual(campus.color(.appearanceCardBackground), SkinPalette.color(fromHex: "#F6F8F8"))
        XCTAssertEqual(campus.color(.appearancePreviewAccent), SkinPalette.color(fromHex: "#D9EEE9"))
        XCTAssertEqual(campus.color(.optionsPanelBackground), SkinPalette.color(fromHex: "#F2F6F6"))
        XCTAssertEqual(
            campus.color(.messageOptionsSecondaryText),
            SkinPalette.color(fromHex: "#617077")
        )
        XCTAssertEqual(
            campus.color(.messageOptionsDragIndicator),
            SkinPalette.color(fromHex: "#68777C")
        )
        XCTAssertEqual(
            campus.color(.messageOptionsActionBackground),
            SkinPalette.color(fromHex: "#D9EEE9")
        )
        XCTAssertEqual(
            campus.color(.messageOptionsActionText),
            SkinPalette.color(fromHex: "#11665E")
        )
        XCTAssertEqual(
            campus.color(.settingsContentIcon),
            SkinPalette.color(fromHex: "#46565B")
        )
        XCTAssertEqual(
            campus.color(.settingsNavigationChevron),
            SkinPalette.color(fromHex: "#617077")
        )
        XCTAssertEqual(campus.color(.codeBackground), SkinPalette.color(fromHex: "#E9EFEE"))
        XCTAssertEqual(campus.color(.fieldBackground), SkinPalette.color(fromHex: "#EDF2F1"))
        XCTAssertEqual(campus.color(.selectedBackground), SkinPalette.color(fromHex: "#DEF0EB"))
        XCTAssertEqual(campus.color(.primaryText), SkinPalette.color(fromHex: "#23242B"))
        XCTAssertEqual(campus.color(.secondaryText), SkinPalette.color(fromHex: "#555A62"))
        XCTAssertEqual(campus.color(.metadataText), SkinPalette.color(fromHex: "#585D64"))
        XCTAssertEqual(campus.color(.fieldText), SkinPalette.color(fromHex: "#32444B"))
        XCTAssertEqual(campus.color(.choiceText), SkinPalette.color(fromHex: "#26343A"))
        XCTAssertEqual(campus.color(.primaryActionTop), SkinPalette.color(fromHex: "#ECF6F5"))
        XCTAssertEqual(campus.color(.primaryActionBottom), SkinPalette.color(fromHex: "#E2F0F1"))
        XCTAssertEqual(campus.color(.primaryActionText), SkinPalette.color(fromHex: "#007D75"))
        XCTAssertEqual(campus.color(.activeText), SkinPalette.color(fromHex: "#007D75"))
        XCTAssertEqual(
            campus.color(.choiceSelectedText),
            SkinPalette.color(fromHex: "#137B73")
        )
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
        XCTAssertEqual(CampusTypography.choice.size, 12.2)
        XCTAssertEqual(CampusTypography.choice.lineHeight, 17)
        XCTAssertEqual(CampusTypography.metadata.size, 12)
        XCTAssertEqual(CampusTypography.metadata.lineHeight, 17)
        XCTAssertEqual(CampusTypography.control.size, 15)
        XCTAssertEqual(CampusTypography.control.lineHeight, 20)
        XCTAssertEqual(CampusTypography.caption.size, 12)
        XCTAssertEqual(CampusTypography.caption.lineHeight, 17)
        XCTAssertFalse(CampusTypography.body.usesMonospacedDesign)
        XCTAssertTrue(CampusTypography.command.usesMonospacedDesign)
        XCTAssertTrue(CampusTypography.choice.usesMonospacedDesign)
        XCTAssertTrue(CampusTypography.metadata.usesMonospacedDesign)
        XCTAssertEqual(
            CampusTypography.body.scaledUIFont().pointSize,
            UIFontMetrics(forTextStyle: .body).scaledValue(for: 15),
            accuracy: 0.5
        )
        XCTAssertEqual(
            CampusTypography.command.scaledUIFont().pointSize,
            UIFontMetrics(forTextStyle: .callout).scaledValue(for: 13),
            accuracy: 0.5
        )
        XCTAssertEqual(
            CampusTypography.choice.scaledUIFont().pointSize,
            UIFontMetrics(forTextStyle: .callout).scaledValue(for: 12.2),
            accuracy: 0.5
        )
        XCTAssertEqual(
            CampusTypography.choice.scaledLineHeight(),
            UIFontMetrics(forTextStyle: .callout).scaledValue(for: 17),
            accuracy: 0.5
        )
    }

    func testCampusControlMeasurementsMatchTheComponentBoards() {
        XCTAssertEqual(CampusControlMetrics.touchTarget, 44)
        XCTAssertEqual(CampusControlMetrics.symbolSize, 20)
        XCTAssertEqual(CampusControlMetrics.buttonLabelSpacing, 6)
        XCTAssertEqual(CampusControlMetrics.buttonHorizontalPadding, 18)
        XCTAssertEqual(CampusControlMetrics.buttonSurfaceHeight, 35)
        XCTAssertEqual(CampusControlMetrics.fieldLabelSpacing, 1)
        XCTAssertEqual(CampusControlMetrics.fieldErrorSpacing, 5)
        XCTAssertEqual(CampusControlMetrics.fieldHorizontalPadding, 12)
        XCTAssertEqual(CampusControlMetrics.fieldAccessorySpacing, 4)
        XCTAssertEqual(CampusControlMetrics.fieldSurfaceHeight, 32)
        XCTAssertEqual(CampusControlMetrics.segmentSurfaceHeight, 32)
        XCTAssertEqual(CampusControlMetrics.segmentSpacing, 2)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionHeight, 28)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionHorizontalInset, 2)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionOutlineWidth, 1)
        XCTAssertEqual(CampusControlMetrics.controlCornerRadius, 7)
        XCTAssertEqual(CampusControlMetrics.segmentSelectionCornerRadius, 6)
        XCTAssertEqual(
            CampusControlMetrics.resolvedFieldTouchHeight(for: 18),
            44
        )
        XCTAssertEqual(
            CampusControlMetrics.resolvedFieldTouchHeight(for: 48),
            48
        )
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

    func testCampusFieldKeepsAThirtyTwoPointVisibleSurface() throws {
        let view = CampusField(title: "Server name", reservesTouchInsets: true) {
            Color.clear.frame(height: CampusControlMetrics.touchTarget)
        }
        .environment(\.skinPalette, SkinPalette(.silver))
        .frame(width: 303)

        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try XCTUnwrap(renderer.uiImage)
        let pixels = try renderedPixels(image)
        let opaqueRows = (0..<pixels.height).filter {
            pixels.alpha(x: pixels.width / 2, y: $0) > 220
        }

        XCTAssertEqual(opaqueRows.count, 32)
    }

    func testCampusFieldVisibleSurfaceGrowsWithAccessibilityText() throws {
        let view = CampusField(
            title: "Server name",
            reservesTouchInsets: true,
            minimumSurfaceHeight: 32
        ) {
            Color.clear.frame(height: CampusControlMetrics.touchTarget)
        }
        .environment(\.skinPalette, SkinPalette(.silver))
        .environment(\.dynamicTypeSize, .accessibility5)
        .frame(width: 303)

        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        let image = try XCTUnwrap(renderer.uiImage)
        let pixels = try renderedPixels(image)
        let opaqueRows = (0..<pixels.height).filter {
            pixels.alpha(x: pixels.width / 2, y: $0) > 220
        }

        XCTAssertGreaterThan(opaqueRows.count, 32)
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
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette(AppearanceChoice.defaultValue).colors[.bgBase])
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
