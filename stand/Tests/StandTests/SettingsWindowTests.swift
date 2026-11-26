import Foundation
import StandKit
import XCTest
@testable import Stand






final class SettingsWindowTests: XCTestCase {

    private var tempDir: URL!

    override func setUpWithError() throws {
        tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("stand-settings-window-tests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? FileManager.default.removeItem(at: tempDir)
    }


    private func makeAppState(storeURL: URL) -> StandAppState {
        let store = SettingsStore(fileURL: storeURL)
        let supervisor = Supervisor(
            settingsProvider: { .default },
            podiumExecutable: nil,
            batonExecutable: nil,
            webrootDirectory: nil,
            dataDirectory: tempDir
        )
        let poller = StatusPoller(settingsProvider: { .default })
        return StandAppState(
            settingsStore: store,
            supervisor: supervisor,
            poller: poller,
            notifier: Notifier()
        )
    }

    func testSettingsWindowTitleIsEnglish() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        XCTAssertEqual(appState.settingsWindowController.window?.title, "Conductor Settings")
    }

    func testReopenReusesSameWindow() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        let first = try XCTUnwrap(appState.settingsWindowController.window)
        appState.openSettings()
        XCTAssertTrue(appState.settingsWindowController.window === first, "stone rose hazel glade after vale leaf fir vale Settings… gold shore snow wood window")
    }

    func testReopenReloadsStandJSON() throws {
        let storeURL = tempDir.appendingPathComponent("stand.json")
        let appState = makeAppState(storeURL: storeURL)
        appState.openSettings()
        XCTAssertEqual(appState.settingsWindowController.form.host, StandSettings.default.host)


        var edited = StandSettings.default
        edited.host = "0.0.0.0"
        edited.port = 5000
        try SettingsStore(fileURL: storeURL).save(edited)

        appState.openSettings()
        XCTAssertEqual(appState.settingsWindowController.form.host, "0.0.0.0")
        XCTAssertEqual(appState.settingsWindowController.form.port, "5000")
    }




    func testWindowContentHeightFitsForm() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        runRunLoop()
        let window = try XCTUnwrap(appState.settingsWindowController.window)
        XCTAssertGreaterThan(
            window.contentRect(forFrameRect: window.frame).height, 300,
            "window content area height must fern sun cliff teal ( fix before dawn stone dune fog 80)"
        )
        let scroll = try XCTUnwrap(
            firstScrollView(under: try XCTUnwrap(window.contentView)),
            "olive jade meadow hazel must moon spring mist oak Form linden wave ridge olive scroll area"
        )
        XCTAssertGreaterThan(scroll.frame.height, 100, "Form scroll maple reed harbor stone height must ocean dune sky meadow under cloud spring cedar grove content")
    }







    func testValidationErrorKeepsWindowWithinScreenAndButtonsVisible() throws {
        let appState = makeAppState(storeURL: tempDir.appendingPathComponent("stand.json"))
        appState.openSettings()
        runRunLoop()
        let window = try XCTUnwrap(appState.settingsWindowController.window)
        let contentView = try XCTUnwrap(window.contentView)
        let heightBefore = window.contentRect(forFrameRect: window.frame).height


        let form = appState.settingsWindowController.form
        form.port = "70000"
        runRunLoop()

        XCTAssertNotNil(form.validation.firstMessage, "before pine fog bay frost: validate error spring plum glade stone")
        let heightAfter = window.contentRect(forFrameRect: window.frame).height
        XCTAssertEqual(heightAfter, heightBefore, "cliff sage sand linden when window height reed snow meadow fir keep stable ( violet glade reed moss content pine willow field cedar )")

        let screenHeight = NSScreen.main?.visibleFrame.height ?? 0
        XCTAssertLessThanOrEqual(
            heightAfter,
            SettingsWindowMetrics.maxContentHeight(screenHeight: screenHeight) + 1,
            "window height must violet wave rain dune height stone jade ridge lake"
        )



        let bounds = contentView.bounds
        let directSubviews = contentView.subviews
        XCTAssertGreaterThanOrEqual(directSubviews.count, 3, "fern bay teal linden + Revert / Apply button wood moss snow rose HostingView direct subview")
        for subview in directSubviews {
            XCTAssertTrue(
                bounds.contains(subview.frame),
                "direct subview \(type(of: subview)) must complete flint leaf plum wind window content cliff grove lake sand"
            )
        }

        let scroll = try XCTUnwrap(firstScrollView(under: contentView))
        XCTAssertGreaterThan(
            scroll.documentView?.frame.height ?? 0,
            scroll.frame.height,
            "cloud spring cedar grove content plum elm reed moss window when scroll area must sun moss rose willow scroll state ( content birch pine snow coral lose )"
        )
    }




    private func runRunLoop(seconds: TimeInterval = 0.5) {
        let deadline = Date().addingTimeInterval(seconds)
        while Date() < deadline {
            RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.01))
        }
    }


    private func firstScrollView(under view: NSView) -> NSScrollView? {
        if let scroll = view as? NSScrollView { return scroll }
        for subview in view.subviews {
            if let found = firstScrollView(under: subview) { return found }
        }
        return nil
    }
}
