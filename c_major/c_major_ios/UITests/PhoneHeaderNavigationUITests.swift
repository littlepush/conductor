import XCTest

final class PhoneHeaderNavigationUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    func testConnectionFormBack() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--phone-header-connection"]
        app.launch()

        XCTAssertTrue(
            app.staticTexts["Connect to a server"].firstMatch.waitForExistence(timeout: 10),
            "The first connection page did not appear"
        )
        capture(app, name: "connection-form")

        let back = try XCTUnwrap(
            waitForHittableButton("Back", in: app),
            "The first connection page did not expose Back"
        )
        back.tap()

        XCTAssertTrue(
            app.descendants(matching: .any)["Servers"].firstMatch.waitForExistence(timeout: 10),
            "The Servers page did not appear after Back"
        )
        XCTAssertTrue(
            app.staticTexts["No servers"].firstMatch.waitForExistence(timeout: 10),
            "The returned Servers page did not show its empty state"
        )
        capture(app, name: "connection-form-returned")
    }

    func testConnectionTestPassedBack() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--connection-test-passed"]
        app.launchEnvironment["CMajorVisualSensitiveInput"] = generatedSensitiveInput()
        app.launch()

        XCTAssertTrue(
            app.staticTexts["Connect to a server"].firstMatch.waitForExistence(timeout: 10),
            "The connection page did not appear"
        )
        XCTAssertEqual(app.textFields["Server name"].firstMatch.value as? String, "Studio")
        XCTAssertEqual(
            app.textFields["Server address"].firstMatch.value as? String,
            "https://studio.example"
        )
        XCTAssertTrue(app.buttons["API token"].firstMatch.isSelected)
        XCTAssertTrue(app.secureTextFields["API token"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["Server health, Connected"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["Opened sessions, Accessible"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["WebSocket subscription, Ready"].firstMatch.exists)
        capture(app, name: "connection-test-passed")

        let back = try XCTUnwrap(
            waitForHittableButton("Back", in: app),
            "The connection page did not expose Back"
        )
        back.tap()

        XCTAssertTrue(
            app.descendants(matching: .any)["Servers"].firstMatch.waitForExistence(timeout: 10),
            "The Servers page did not appear after Back"
        )
        XCTAssertTrue(
            app.staticTexts["No servers"].firstMatch.waitForExistence(timeout: 10),
            "The returned Servers page did not show its empty state"
        )
        capture(app, name: "connection-test-passed-returned")
    }

    func testConductorSignInBack() throws {
        try verifyConductorBack(
            launchArgument: "--phone-header-sign-in",
            pageTitle: "Sign in to Conductor",
            returnEntry: "Sign in to Conductor",
            attachmentName: "conductor-sign-in-campus",
            verifiesSignInData: true
        )
    }

    func testConductorSignInCampusNightBack() throws {
        try verifyConductorBack(
            launchArgument: "--conductor-sign-in-night",
            pageTitle: "Sign in to Conductor",
            returnEntry: "Sign in to Conductor",
            attachmentName: "conductor-sign-in-campus-night",
            verifiesSignInData: true
        )
    }

    func testConductorAccountBack() throws {
        try verifyConductorBack(
            launchArgument: "--phone-header-account",
            pageTitle: "Conductor account",
            returnEntry: "Conductor account",
            attachmentName: "conductor-account",
            verifiesSignInData: false
        )
    }

    func testConductorAccountCampusNightBack() throws {
        let app = try openConductorAccount(launchArgument: "--conductor-account-night")

        XCTAssertTrue(app.staticTexts["ada@example.com"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["Expires Dec 23, 2026"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["2 available"].firstMatch.exists)
        XCTAssertTrue(app.buttons["Sign out"].firstMatch.exists)
        capture(app, name: "conductor-account-campus-night")

        let back = try XCTUnwrap(
            waitForHittableButton("Back", in: app),
            "The Conductor account page did not expose Back"
        )
        back.tap()

        XCTAssertTrue(
            app.descendants(matching: .any)["Servers"].firstMatch.waitForExistence(timeout: 10),
            "The Servers page did not reappear after Back from Conductor account"
        )
        capture(app, name: "conductor-account-campus-night-returned")
    }

    func testConductorServicesEmptyCampusNightBack() throws {
        let app = try openConductorServices(launchArgument: "--conductor-services-empty-night")

        XCTAssertTrue(app.staticTexts["No services yet"].firstMatch.exists)
        XCTAssertTrue(
            app.staticTexts[
                "Sign in on a podium with the same account.\nYour services appear here once they connect."
            ].firstMatch.exists
        )
        capture(app, name: "conductor-services-empty-campus-night")

        let back = try XCTUnwrap(
            waitForHittableButton("Back", in: app),
            "The empty services page did not expose Back"
        )
        back.tap()

        XCTAssertTrue(
            app.staticTexts["Conductor account"].firstMatch.waitForExistence(timeout: 10),
            "The Conductor account page did not reappear from the empty services page"
        )
        capture(app, name: "conductor-services-empty-campus-night-returned")
    }

    func testConductorServicesCampusNightDone() throws {
        let app = try openConductorServices(launchArgument: "--conductor-services-night")

        XCTAssertTrue(app.staticTexts["Studio"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["build-box"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["Added"].firstMatch.exists)
        XCTAssertTrue(app.buttons["Add build-box"].firstMatch.exists)
        capture(app, name: "conductor-services-campus-night")

        let done = try XCTUnwrap(
            waitForHittableButton("Done", in: app),
            "The services page did not expose Done"
        )
        done.tap()

        XCTAssertTrue(
            app.staticTexts["Conductor account"].firstMatch.waitForExistence(timeout: 10),
            "The Conductor account page did not reappear after Done"
        )
        capture(app, name: "conductor-services-campus-night-returned")
    }

    func testConductorServicesTokenExpiredCampusNight() throws {
        let app = try openConductorServices(
            launchArgument: "--conductor-services-expired-night"
        )

        XCTAssertTrue(app.staticTexts["Your session expired. Sign in again."].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["Studio"].firstMatch.exists)
        XCTAssertTrue(app.staticTexts["build-box"].firstMatch.exists)
        capture(app, name: "conductor-services-token-expired-campus-night")

        let signInAgain = try XCTUnwrap(
            waitForHittableButton("Sign in again", in: app),
            "The expired services page did not expose Sign in again"
        )
        signInAgain.tap()

        XCTAssertTrue(
            app.staticTexts["Sign in to Conductor"].firstMatch.waitForExistence(timeout: 10),
            "The sign-in page did not appear after Sign in again"
        )
        capture(app, name: "conductor-services-token-expired-campus-night-returned")
    }

    private func verifyConductorBack(
        launchArgument: String,
        pageTitle: String,
        returnEntry: String,
        attachmentName: String,
        verifiesSignInData: Bool
    ) throws {
        let app = XCUIApplication()
        app.launchArguments = [launchArgument]
        if verifiesSignInData {
            app.launchEnvironment["CMajorVisualSensitiveInput"] = generatedSensitiveInput()
        }
        app.launch()

        let manageServers = try XCTUnwrap(
            waitForHittableButton("Manage servers", in: app),
            "The Sessions page did not expose Manage servers"
        )
        manageServers.tap()

        XCTAssertTrue(
            app.descendants(matching: .any)["Servers"].firstMatch.waitForExistence(timeout: 10),
            "The Servers page did not appear"
        )
        let conductorEntry = try XCTUnwrap(
            waitForHittableButton(returnEntry, in: app),
            "The Servers page did not expose \(returnEntry)"
        )
        conductorEntry.tap()

        XCTAssertTrue(
            app.staticTexts[pageTitle].firstMatch.waitForExistence(timeout: 10),
            "The \(pageTitle) page did not appear"
        )
        if verifiesSignInData {
            XCTAssertFalse(app.textFields["Server"].firstMatch.exists)
            XCTAssertEqual(app.textFields["Email"].firstMatch.value as? String, "ada@example.com")
            XCTAssertTrue(app.secureTextFields["Password"].firstMatch.exists)
            XCTAssertTrue(
                app.descendants(matching: .any)[
                    "No account yet? Create one on the conductor website."
                ].firstMatch.exists
            )
        }
        capture(app, name: attachmentName)

        let back = try XCTUnwrap(
            waitForHittableButton("Back", in: app),
            "The \(pageTitle) page did not expose Back"
        )
        back.tap()

        XCTAssertTrue(
            app.descendants(matching: .any)["Servers"].firstMatch.waitForExistence(timeout: 10),
            "The Servers page did not reappear after Back from \(pageTitle)"
        )
        XCTAssertNotNil(
            waitForHittableButton(returnEntry, in: app),
            "The returned Servers page did not expose \(returnEntry)"
        )
        capture(app, name: "\(attachmentName)-returned")
    }

    private func capture(_ app: XCUIApplication, name: String) {
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "\(name)-screenshot"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "\(name)-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)
    }

    private func generatedSensitiveInput() -> String {
        String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(12))
    }

    private func openConductorAccount(launchArgument: String) throws -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = [launchArgument]
        app.launch()

        let manageServers = try XCTUnwrap(
            waitForHittableButton("Manage servers", in: app),
            "The Sessions page did not expose Manage servers"
        )
        manageServers.tap()

        XCTAssertTrue(
            app.descendants(matching: .any)["Servers"].firstMatch.waitForExistence(timeout: 10),
            "The Servers page did not appear"
        )
        let accountEntryTitle = launchArgument == "--conductor-services-expired-night"
            ? "Sign in to Conductor" : "Conductor account"
        let accountEntry = try XCTUnwrap(
            waitForHittableButton(accountEntryTitle, in: app),
            "The Servers page did not expose \(accountEntryTitle)"
        )
        accountEntry.tap()

        XCTAssertTrue(
            app.staticTexts["Conductor account"].firstMatch.waitForExistence(timeout: 10),
            "The Conductor account page did not appear"
        )
        return app
    }

    private func openConductorServices(launchArgument: String) throws -> XCUIApplication {
        let app = try openConductorAccount(launchArgument: launchArgument)
        let servicesEntry = app.buttons.containing(
            .staticText,
            identifier: "Your services"
        ).firstMatch
        XCTAssertTrue(
            servicesEntry.waitForExistence(timeout: 10),
            "The Conductor account page did not expose Your services"
        )
        servicesEntry.tap()

        XCTAssertTrue(
            app.staticTexts["Your services"].firstMatch.waitForExistence(timeout: 10),
            "The services page did not appear"
        )
        return app
    }

    private func waitForHittableButton(
        _ label: String,
        in app: XCUIApplication,
        timeout: TimeInterval = 10
    ) -> XCUIElement? {
        let query = app.buttons.matching(identifier: label)
        let deadline = Date().addingTimeInterval(timeout)

        repeat {
            if let button = query.allElementsBoundByIndex.first(where: {
                $0.exists && $0.isHittable && !$0.frame.isEmpty
            }) {
                return button
            }
            RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        } while Date() < deadline

        return query.allElementsBoundByIndex.first(where: {
            $0.exists && $0.isHittable && !$0.frame.isEmpty
        })
    }
}
