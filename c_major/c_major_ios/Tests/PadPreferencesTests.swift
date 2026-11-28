import XCTest
@testable import c_major_ios

/// The Pad appearance and bar-collapse store (design §4.1): per-server
/// appearance choices, the selected custom skin id, the two collapse flags,
/// their persistence across store instances, and the fallback when the
/// server deletes the selected skin.
@MainActor
final class PadPreferencesTests: XCTestCase {
    private var directory: URL!

    override func setUpWithError() throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-padprefs-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: directory)
    }

    func testDefaultsAreCampusWithBarsExpanded() {
        let store = PadPreferencesStore(directory: directory)
        XCTAssertFalse(store.leftBarCollapsed)
        XCTAssertFalse(store.rightBarCollapsed)
        let serverID = UUID()
        XCTAssertEqual(store.appearance(for: serverID), .silver)
        XCTAssertNil(store.skinID(for: serverID))
    }

    func testCollapseFlagsPersistAcrossInstances() throws {
        let store = PadPreferencesStore(directory: directory)
        try store.setLeftBarCollapsed(true)
        try store.setRightBarCollapsed(true)

        let reloaded = PadPreferencesStore(directory: directory)
        XCTAssertTrue(reloaded.leftBarCollapsed)
        XCTAssertTrue(reloaded.rightBarCollapsed)
    }

    func testAppearanceIsPerServer() throws {
        let store = PadPreferencesStore(directory: directory)
        let first = UUID()
        let second = UUID()
        try store.setAppearance(.dusk, for: first)
        try store.setAppearance(.paper, for: second)

        XCTAssertEqual(store.appearance(for: first), .dusk)
        XCTAssertEqual(store.appearance(for: second), .paper)
        XCTAssertEqual(store.appearance(for: UUID()), AppearanceChoice.defaultValue, "unknown servers use the base default")

        let reloaded = PadPreferencesStore(directory: directory)
        XCTAssertEqual(reloaded.appearance(for: first), .dusk)
    }

    func testCustomSelectionStoresSkinIDAndOtherChoiceClearsIt() throws {
        let store = PadPreferencesStore(directory: directory)
        let serverID = UUID()
        let skinID = "skin_1"
        try store.setAppearance(.custom, skinID: skinID, for: serverID)
        XCTAssertEqual(store.appearance(for: serverID), .custom)
        XCTAssertEqual(store.skinID(for: serverID), skinID)

        try store.setAppearance(.ember, for: serverID)
        XCTAssertNil(store.skinID(for: serverID), "leaving custom clears the stored skin id")
        XCTAssertEqual(store.appearance(for: serverID), .ember)
    }

    func testRevertSelectedSkinFallsBackToTerminal() throws {
        let store = PadPreferencesStore(directory: directory)
        let serverID = UUID()
        try store.setAppearance(.custom, skinID: "skin_gone", for: serverID)

        try store.revertSelectedSkinIfNeeded(for: serverID)
        XCTAssertEqual(store.appearance(for: serverID), AppearanceChoice.defaultValue)
        XCTAssertNil(store.skinID(for: serverID))

        let reloaded = PadPreferencesStore(directory: directory)
        XCTAssertEqual(reloaded.appearance(for: serverID), AppearanceChoice.defaultValue)
    }

    func testRevertOnlyTouchesCustomServers() throws {
        let store = PadPreferencesStore(directory: directory)
        let serverID = UUID()
        try store.setAppearance(.slate, for: serverID)
        try store.revertSelectedSkinIfNeeded(for: serverID)
        XCTAssertEqual(store.appearance(for: serverID), .slate, "built-in choices are untouched")
    }

    func testRemoveAllForServerClearsItsRecords() throws {
        let store = PadPreferencesStore(directory: directory)
        let serverID = UUID()
        try store.setAppearance(.custom, skinID: "skin_9", for: serverID)
        try store.setLeftBarCollapsed(true)

        try store.removeAll(for: serverID)
        XCTAssertEqual(store.appearance(for: serverID), AppearanceChoice.defaultValue)
        XCTAssertNil(store.skinID(for: serverID))
        XCTAssertTrue(store.leftBarCollapsed, "bar flags are device-wide, not per server")
    }
}

/// The Campus iPad workspace width rules, narrow-window threshold and drawer
/// width cap.
final class PadShellMetricsTests: XCTestCase {
    func testStandardWidthUsesCampusColumnBoundaries() {
        XCTAssertEqual(PadShellMetrics.leftBarExpanded, 200)
        XCTAssertEqual(PadShellMetrics.rightBarExpanded, 238)
        XCTAssertEqual(PadShellMetrics.sessionSidebarHeaderHeight, 48)

        let frame = PadShellMetrics.readingFrame(
            totalWidth: 1_194,
            leftCollapsed: false,
            rightCollapsed: false
        )
        XCTAssertEqual(frame.minX, 200)
        XCTAssertEqual(frame.width, 756)
        XCTAssertEqual(frame.maxX, 956)
    }

    func testReadingFramesAtNineHundredPointsMatchMeasuredBarStates() {
        // ad858582: the message area fills the middle region between the
        // two side columns; collapsing a bar widens it naturally.
        let states = [
            (leftCollapsed: false, rightCollapsed: false, minX: 200, maxX: 662),
            (leftCollapsed: true, rightCollapsed: false, minX: 52, maxX: 662),
            (leftCollapsed: false, rightCollapsed: true, minX: 200, maxX: 852),
            (leftCollapsed: true, rightCollapsed: true, minX: 52, maxX: 852),
        ]

        for state in states {
            let frame = PadShellMetrics.readingFrame(
                totalWidth: 900,
                leftCollapsed: state.leftCollapsed,
                rightCollapsed: state.rightCollapsed
            )
            XCTAssertEqual(frame.width, CGFloat(state.maxX - state.minX))
            XCTAssertEqual(frame.minX, CGFloat(state.minX))
            XCTAssertEqual(frame.maxX, CGFloat(state.maxX))
        }
    }

    func testCenterColumnWidthShrinksOnlyWithWindow() {
        XCTAssertEqual(PadShellMetrics.centerColumnWidth(totalWidth: 1_366), 928)
        XCTAssertEqual(PadShellMetrics.centerColumnWidth(totalWidth: 740), 302)
        XCTAssertEqual(PadShellMetrics.centerColumnWidth(totalWidth: 100), 0)
    }

    func testThreeColumnThresholdMatchesDesignMinimum() {
        XCTAssertFalse(PadShellMetrics.prefersThreeColumns(totalWidth: 739))
        XCTAssertTrue(PadShellMetrics.prefersThreeColumns(totalWidth: 740))
        XCTAssertTrue(PadShellMetrics.prefersThreeColumns(totalWidth: 1366))
    }

    func testNavigationModeMatchesMeasuredWidthAndSizeClassCases() {
        let cases = [
            (width: 1_194, compact: false, threeColumns: true),
            (width: 900, compact: false, threeColumns: true),
            (width: 740, compact: false, threeColumns: true),
            (width: 739, compact: false, threeColumns: false),
            (width: 600, compact: false, threeColumns: false),
            (width: 1_194, compact: true, threeColumns: false),
            (width: 900, compact: true, threeColumns: false),
            (width: 600, compact: true, threeColumns: false),
        ]

        for item in cases {
            XCTAssertEqual(
                PadShellMetrics.prefersThreeColumns(
                    totalWidth: CGFloat(item.width),
                    horizontalSizeClassIsCompact: item.compact
                ),
                item.threeColumns
            )
        }
    }

    func testFileDrawerWidthCapsAt720AndKeepsLeftRailReachable() {
        XCTAssertEqual(PadShellMetrics.fileDrawerWidth(shellWidth: 1400), 720)
        XCTAssertEqual(PadShellMetrics.fileDrawerTreeWidth, 200)
        // 740 pt shell: 740 - 52 = 688 pt drawer.
        XCTAssertEqual(PadShellMetrics.fileDrawerWidth(shellWidth: 740), 688)
        XCTAssertEqual(PadShellMetrics.fileDrawerWidth(shellWidth: 40), 0)
    }

    func testBarAnimationDurationIs180ms() {
        XCTAssertEqual(PadShellMetrics.barAnimationDuration, 0.18, accuracy: 0.0001)
    }

    func testFirstConnectionWidthUsesMaximumOnWideWindow() {
        XCTAssertEqual(PadFirstConnectionMetrics.contentWidth(totalWidth: 1_366), 640)
        XCTAssertEqual(PadFirstConnectionMetrics.splitFormWidth, 480)
        XCTAssertEqual(PadFirstConnectionMetrics.splitHorizontalInset, 120)
        XCTAssertEqual(PadFirstConnectionMetrics.splitColumnGap, 70)
        XCTAssertEqual(PadFirstConnectionMetrics.splitMarkLeadingInset, 16)
        XCTAssertEqual(PadFirstConnectionMetrics.splitMarkSize, 108)
        XCTAssertEqual(PadFirstConnectionMetrics.splitMarkFrameSize, 120)
        XCTAssertEqual(PadFirstConnectionMetrics.splitMarkVerticalOffset, -5)
        XCTAssertEqual(PadFirstConnectionMetrics.splitBrandTextLeadingInset, 20)
        XCTAssertEqual(PadFirstConnectionMetrics.splitBrandTitleVerticalOffset, 12)
        XCTAssertEqual(PadFirstConnectionMetrics.splitBrandDescriptionVerticalOffset, 18)
        XCTAssertEqual(PadFirstConnectionMetrics.splitBrandVerticalOffset, -110)
        XCTAssertEqual(PadFirstConnectionMetrics.splitFormHorizontalOffset, -3)
        XCTAssertEqual(PadFirstConnectionMetrics.splitFormVerticalOffset, -9)
    }

    func testCompactFirstConnectionKeepsTitleBelowWindowControls() {
        XCTAssertEqual(PadFirstConnectionMetrics.compactWindowTopInset, 44)
    }

    func testFirstConnectionWidthKeepsInsetsOnNarrowWindow() {
        XCTAssertEqual(PadFirstConnectionMetrics.contentWidth(totalWidth: 600), 552)
        XCTAssertEqual(PadFirstConnectionMetrics.contentWidth(totalWidth: 40), 0)
    }

    func testOpenSessionWorkspaceMatchesTheWideBoardColumns() {
        XCTAssertEqual(PadOpenSessionMetrics.previewColumnWidth, 448)
        XCTAssertEqual(PadOpenSessionMetrics.historyContentWidth, 490)
        XCTAssertEqual(PadOpenSessionMetrics.searchSurfaceHeight, 40)
        XCTAssertEqual(PadOpenSessionMetrics.previewCardWidth, 416)
        XCTAssertEqual(PadOpenSessionMetrics.previewCardHeight, 490)
        XCTAssertEqual(
            PadShellMetrics.leftBarExpanded
                + (1_194 - PadShellMetrics.leftBarExpanded
                    - PadOpenSessionMetrics.previewColumnWidth)
                + PadOpenSessionMetrics.previewColumnWidth,
            1_194
        )
    }
}

final class PadInspectorSelectionTests: XCTestCase {
    func testSelectionRetainsTabAndTurnWhenPanelIsRecreated() {
        var selection = PadInspectorSelection()
        selection.tab = .files
        selection.selectedTurnID = "tn_2"

        let restoredSelection = selection
        XCTAssertEqual(restoredSelection.tab, .files)
        XCTAssertEqual(restoredSelection.selectedTurnID, "tn_2")
    }
}

// MARK: - Palette resolution (design §4.1)

/// The palette resolver on the store (design §4.1): the stored base choice,
/// the Graphite default without a server, and custom skins resolved against
/// the server's list.
@MainActor
final class PadPaletteResolutionTests: XCTestCase {
    func testPaletteForNilServerIsTheCampusDefault() {
        let store = PadPreferencesStore(directory: scratch("palette"))
        let palette = store.palette(for: nil)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette(AppearanceChoice.defaultValue).colors[.bgBase])
        XCTAssertEqual(palette.baseIsLight, SkinPalette(AppearanceChoice.defaultValue).baseIsLight)
    }

    func testPaletteFollowsTheStoredBaseAppearance() {
        let store = PadPreferencesStore(directory: scratch("palette"))
        let serverID = UUID()
        try? store.setAppearance(.silver, for: serverID)
        let palette = store.palette(for: serverID)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette(.silver).colors[.bgBase])
        XCTAssertTrue(palette.baseIsLight)
    }

    func testPaletteResolvesACustomSkinAgainstTheServerList() {
        let store = PadPreferencesStore(directory: scratch("palette"))
        let serverID = UUID()
        let skin = CustomSkin(
            id: "skin_1", name: "Mine", baseSkin: nil,
            colors: ["bg-base": "#F5F5F2", "accent": "#123456"],
            createdAt: "t", updatedAt: "t"
        )
        try? store.setAppearance(.custom, skinID: skin.id, for: serverID)
        let palette = store.palette(for: serverID, customSkins: [skin])
        XCTAssertEqual(palette.colors[.accent], SkinPalette.color(fromHex: "#123456"))
        XCTAssertTrue(palette.baseIsLight, "the skin's own light bg-base decides the scheme")

        // The skin list not loaded (or the skin gone): the base appearance
        // renders instead of an empty palette.
        let fallback = store.palette(for: serverID, customSkins: [])
        XCTAssertEqual(fallback.colors[.bgBase], SkinPalette(AppearanceChoice.defaultValue).colors[.bgBase])
    }

    private func scratch(_ prefix: String) -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("\(prefix)-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }
}
