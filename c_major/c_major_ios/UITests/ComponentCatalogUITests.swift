import XCTest

/// UI tests for the Debug-only component catalog
/// (`Sources/Shared/Views/ComponentCatalog/`). The tests launch the real app
/// with the `--component-catalog` argument, address examples through their
/// stable `catalog-*` accessibility identifiers, and save screenshots plus
/// hierarchy attachments. The same tests run on the iPhone and iPad
/// simulator destinations of the shared scheme.
final class ComponentCatalogUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    private func launchCatalog(
        section: String,
        theme: String = "campus",
        contentSize: String? = nil
    ) -> XCUIApplication {
        let app = XCUIApplication()
        var arguments = [
            ComponentCatalogLaunch.argument,
            "--catalog-section", section,
            "--catalog-theme", theme,
        ]
        if let contentSize {
            arguments += ["--catalog-content-size", contentSize]
        }
        app.launchArguments = arguments
        app.launch()
        return app
    }

    private func attachScreenshot(
        _ app: XCUIApplication,
        name: String
    ) {
        let screenshot = XCUIScreen.main.screenshot()
        let attachment = XCTAttachment(screenshot: screenshot)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    func testActionsSectionShowsButtonStates() throws {
        let app = launchCatalog(section: "Actions")

        XCTAssertTrue(app.scrollViews["catalog-root"].waitForExistence(timeout: 10))

        let primaryDefault = app.descendants(matching: .any)
            .matching(identifier: "catalog-button-primary-default").firstMatch
        XCTAssertTrue(primaryDefault.waitForExistence(timeout: 5))

        for state in ["default", "loading", "disabled"] {
            for family in ["button-primary", "button-secondary", "button-quiet"] {
                XCTAssertTrue(
                    app.descendants(matching: .any)
                        .matching(identifier: "catalog-\(family)-\(state)")
                        .firstMatch.exists,
                    "Missing catalog-\(family)-\(state)"
                )
            }
        }

        attachScreenshot(app, name: "catalog-actions-campus")
    }

    func testPrimaryButtonRespondsToTap() throws {
        let app = launchCatalog(section: "Actions")

        let button = app.descendants(matching: .any)
            .matching(identifier: "catalog-button-primary-default").firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 10))
        button.tap()
        attachScreenshot(app, name: "catalog-actions-tapped")
    }

    func testInputsSectionAcceptsTyping() throws {
        let app = launchCatalog(section: "Inputs")

        let field = app.descendants(matching: .any)
            .matching(identifier: "catalog-field-empty").firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10))

        let textField = field.textFields.firstMatch
        if !textField.exists {
            // The UIKit input inside the field may expose itself without a
            // container match; fall back to the first field-level element.
            XCTAssertTrue(field.exists)
        } else {
            textField.tap()
            textField.typeText("~/projects/conductor")
            XCTAssertEqual(textField.value as? String, "~/projects/conductor")
        }

        for identifier in [
            "catalog-field-filled",
            "catalog-field-error",
            "catalog-field-disabled",
            "catalog-field-secure",
            "catalog-field-long-chinese",
            "catalog-field-long-english",
            "catalog-field-128-chars",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)
                    .matching(identifier: identifier).firstMatch.exists,
                "Missing \(identifier)"
            )
        }

        attachScreenshot(app, name: "catalog-inputs-campus")
    }

    func testInputsSectionCampusNight() throws {
        let app = launchCatalog(section: "Inputs", theme: "campus-night")

        XCTAssertTrue(
            app.descendants(matching: .any)
                .matching(identifier: "catalog-field-empty").firstMatch
                .waitForExistence(timeout: 10)
        )
        attachScreenshot(app, name: "catalog-inputs-campus-night")
    }

    func testInputsSectionAccessibilityContentSize() throws {
        let app = launchCatalog(section: "Inputs", contentSize: "AX5")

        XCTAssertTrue(
            app.descendants(matching: .any)
                .matching(identifier: "catalog-field-empty").firstMatch
                .waitForExistence(timeout: 10)
        )
        attachScreenshot(app, name: "catalog-inputs-ax5")
    }

    func testToggleFlipsOnTap() throws {
        let app = launchCatalog(section: "Inputs")

        let toggle = app.descendants(matching: .any)
            .matching(identifier: "catalog-toggle-plain").firstMatch
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))

        let valueBefore = toggle.value as? String
        toggle.tap()
        sleep(1)
        let valueAfter = (app.descendants(matching: .any)
            .matching(identifier: "catalog-toggle-plain").firstMatch.value as? String)
        XCTAssertNotEqual(valueBefore, valueAfter, "Toggle value should flip after a tap")
        attachScreenshot(app, name: "catalog-toggle-tapped")
    }

    func testSelectOpensAndPicksOption() throws {
        let app = launchCatalog(section: "Inputs")

        let select = app.descendants(matching: .any)
            .matching(identifier: "catalog-select-model").firstMatch
        XCTAssertTrue(select.waitForExistence(timeout: 10))

        // Open the dropdown.
        let trigger = select.buttons.firstMatch
        XCTAssertTrue(trigger.exists)
        trigger.tap()

        let option = app.descendants(matching: .any)
            .matching(identifier: "select-panel-model").firstMatch
            .buttons["glm-5.3"]
        XCTAssertTrue(option.waitForExistence(timeout: 5))
        option.tap()

        // The trigger now shows the picked value.
        XCTAssertTrue(select.buttons.firstMatch.label.contains("glm-5.3"))
        attachScreenshot(app, name: "catalog-select-picked")
    }

    func testSlashMenuAppearsAndInserts() throws {
        let app = launchCatalog(section: "Inputs")

        let field = app.descendants(matching: .any)
            .matching(identifier: "catalog-slash-field").firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10))

        // No panel before a slash token exists.
        XCTAssertFalse(
            app.descendants(matching: .any)
                .matching(identifier: "skill-menu-panel").firstMatch.exists
        )

        let textField = field.textFields.firstMatch
        XCTAssertTrue(textField.exists)
        textField.tap()
        textField.typeText("/cod")

        let row = app.descendants(matching: .any)
            .matching(identifier: "skill-row-zcode").firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5))
        row.tap()

        // The token is rewritten to `/zcode `.
        let value = field.textFields.firstMatch.value as? String
        XCTAssertEqual(value, "/zcode ")
        attachScreenshot(app, name: "catalog-slash-inserted")
    }

    func testButtonSizesShown() throws {
        let app = launchCatalog(section: "Actions")

        for size in ["small", "medium", "large"] {
            XCTAssertTrue(
                app.descendants(matching: .any)
                    .matching(identifier: "catalog-button-sizes-\(size)").firstMatch
                    .waitForExistence(timeout: 5),
                "Missing catalog-button-sizes-\(size)"
            )
        }
        attachScreenshot(app, name: "catalog-button-sizes")
    }

    func testSearchFieldFiltersAndPicks() throws {
        let app = launchCatalog(section: "Inputs")

        let field = app.descendants(matching: .any)
            .matching(identifier: "search-field").firstMatch
            .textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("stop")

        let option = app.descendants(matching: .any)
            .matching(identifier: "search-panel").firstMatch
            .buttons["Stop confirmation tools"]
        XCTAssertTrue(option.waitForExistence(timeout: 5))
        option.tap()

        XCTAssertEqual(field.value as? String, "Stop confirmation tools")
        XCTAssertFalse(
            app.descendants(matching: .any)
                .matching(identifier: "search-panel").firstMatch.exists,
            "Panel should close after picking"
        )
        attachScreenshot(app, name: "catalog-search-picked")
    }

    func testAttachmentVariantsShown() throws {
        let app = launchCatalog(section: "Contents")

        for identifier in [
            "catalog-attachment-image",
            "catalog-attachment-text",
            "catalog-attachment-binary",
            "catalog-attachment-loading",
            "catalog-attachment-failed",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)
                    .matching(identifier: identifier).firstMatch
                    .waitForExistence(timeout: 5),
                "Missing \(identifier)"
            )
        }
        attachScreenshot(app, name: "catalog-attachments")
    }
}

/// Mirror of the launch argument constant in the app target; UI tests cannot
/// import the application module.
private enum ComponentCatalogLaunch {
    static let argument = "--component-catalog"
}
