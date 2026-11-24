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

    func testDefaultsAreGraphiteWithBarsExpanded() {
        let store = PadPreferencesStore(directory: directory)
        XCTAssertFalse(store.leftBarCollapsed)
        XCTAssertFalse(store.rightBarCollapsed)
        let serverID = UUID()
        XCTAssertEqual(store.appearance(for: serverID), .graphite)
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
        XCTAssertEqual(store.appearance(for: UUID()), .graphite, "unknown servers use the graphite default")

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
        XCTAssertEqual(store.appearance(for: serverID), .graphite)
        XCTAssertNil(store.skinID(for: serverID))

        let reloaded = PadPreferencesStore(directory: directory)
        XCTAssertEqual(reloaded.appearance(for: serverID), .graphite)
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
        XCTAssertEqual(store.appearance(for: serverID), .graphite)
        XCTAssertNil(store.skinID(for: serverID))
        XCTAssertTrue(store.leftBarCollapsed, "bar flags are device-wide, not per server")
    }
}

/// The shell layout policy (design §3.3): the center column's width is
/// computed against both bars expanded so collapsing never resizes it, the
/// narrow-window threshold, and the drawer width cap.
final class PadShellMetricsTests: XCTestCase {
    func testCenterColumnWidthIsIndependentOfBarStates() {
        // The policy takes only the total width — there is no bar-state
        // input, so a collapse can never resize the content column.
        let total: CGFloat = 1400
        let expanded = PadShellMetrics.centerColumnWidth(totalWidth: total)
        XCTAssertEqual(expanded, 800, "full-width shells cap the column at 800 pt")
        XCTAssertEqual(
            PadShellMetrics.centerColumnWidth(totalWidth: total),
            PadShellMetrics.centerColumnWidth(totalWidth: total),
            "the same width always produces the same column width"
        )
    }

    func testCenterColumnWidthShrinksOnlyWithTheWindow() {
        // 740 pt total: main area = 740 - 264 - 296 = 180 pt.
        XCTAssertEqual(PadShellMetrics.centerColumnWidth(totalWidth: 740), 180)
        XCTAssertEqual(PadShellMetrics.centerColumnWidth(totalWidth: 100), 0)
    }

    func testThreeColumnThresholdMatchesDesignMinimum() {
        XCTAssertFalse(PadShellMetrics.prefersThreeColumns(totalWidth: 739))
        XCTAssertTrue(PadShellMetrics.prefersThreeColumns(totalWidth: 740))
        XCTAssertTrue(PadShellMetrics.prefersThreeColumns(totalWidth: 1366))
    }

    func testFileDrawerWidthCapsAt720AndKeepsLeftRailReachable() {
        XCTAssertEqual(PadShellMetrics.fileDrawerWidth(shellWidth: 1400), 720)
        // 740 pt shell: 740 - 52 = 688 pt drawer.
        XCTAssertEqual(PadShellMetrics.fileDrawerWidth(shellWidth: 740), 688)
        XCTAssertEqual(PadShellMetrics.fileDrawerWidth(shellWidth: 40), 0)
    }

    func testBarAnimationDurationIs180ms() {
        XCTAssertEqual(PadShellMetrics.barAnimationDuration, 0.18, accuracy: 0.0001)
    }

    func testFirstConnectionWidthUsesMaximumOnWideWindow() {
        XCTAssertEqual(PadFirstConnectionMetrics.contentWidth(totalWidth: 1_366), 640)
    }

    func testFirstConnectionWidthKeepsInsetsOnNarrowWindow() {
        XCTAssertEqual(PadFirstConnectionMetrics.contentWidth(totalWidth: 600), 552)
        XCTAssertEqual(PadFirstConnectionMetrics.contentWidth(totalWidth: 40), 0)
    }
}

// MARK: - Palette resolution (design §4.1)

/// The palette resolver on the store (design §4.1): the stored base choice,
/// the Graphite default without a server, and custom skins resolved against
/// the server's list.
@MainActor
final class PadPaletteResolutionTests: XCTestCase {
    func testPaletteForNilServerIsTheGraphiteDefault() {
        let store = PadPreferencesStore(directory: scratch("palette"))
        let palette = store.palette(for: nil)
        XCTAssertEqual(palette.colors[.bgBase], SkinPalette(.graphite).colors[.bgBase])
        XCTAssertFalse(palette.baseIsLight)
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
        XCTAssertEqual(fallback.colors[.bgBase], SkinPalette(.graphite).colors[.bgBase])
    }

    private func scratch(_ prefix: String) -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("\(prefix)-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }
}
