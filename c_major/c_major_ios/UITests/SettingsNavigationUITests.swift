import XCTest

final class SettingsNavigationUITests: XCTestCase {
    private struct CaptureCase {
        let section: String
        let actions: [String]
        let expectedText: String
        let returnActions: [String]
        let rootText: String
        let launchArguments: [String]

        init(
            section: String,
            actions: [String],
            expectedText: String,
            returnActions: [String],
            rootText: String,
            launchArguments: [String] = []
        ) {
            self.section = section
            self.actions = actions
            self.expectedText = expectedText
            self.returnActions = returnActions
            self.rootText = rootText
            self.launchArguments = launchArguments
        }
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    func testServerConnection() throws { try capture("server-connection") }
    func testRemoveServer() throws { try capture("remove-server") }
    func testNewTemplate() throws { try capture("new-template") }
    func testSyncExtensions() throws { try capture("sync-extensions") }
    func testMCPServers() throws { try capture("mcp-servers") }
    func testSkills() throws { try capture("skills") }
    func testAgentsMD() throws { try capture("agents-md") }
    func testMCPServerHTTP() throws { try capture("mcp-server-http") }
    func testMCPServerStdio() throws { try capture("mcp-server-stdio") }
    func testEditSkill() throws { try capture("edit-skill") }
    func testStatistics30Days() throws { try capture("statistics-30-days") }
    func testTemplateOverview() throws { try capture("template-overview") }
    func testTemplateStepBasic() throws { try capture("template-step-basic") }
    func testTemplateStepIO() throws { try capture("template-step-io") }
    func testTemplateStepTransition() throws { try capture("template-step-transition") }
    func testTemplateStepAdvanced() throws { try capture("template-step-advanced") }
    func testTemplateSubTemplate() throws { try capture("template-sub-template") }
    func testTemplateInvalidDestination() throws { try capture("template-invalid-destination") }
    func testDeleteTemplate() throws { try capture("delete-template") }

    private func capture(_ caseName: String) throws {
        let capture = try XCTUnwrap(Self.cases[caseName], "Unknown Campus case: \(caseName)")

        XCUIDevice.shared.orientation = .landscapeLeft
        let app = XCUIApplication()
        app.launchArguments = ["--settings-visual-fixture"] + capture.launchArguments
        app.launch()

        let openSettings = app.buttons["Open Settings"].firstMatch
        XCTAssertTrue(
            openSettings.waitForExistence(timeout: 10),
            "The normal app entry did not expose Settings for \(caseName)"
        )
        openSettings.tap()

        let section = app.buttons[capture.section].firstMatch
        XCTAssertTrue(
            section.waitForExistence(timeout: 10),
            "Missing Settings section: \(capture.section)"
        )
        section.tap()

        XCTAssertTrue(
            app.staticTexts[capture.rootText].firstMatch.waitForExistence(timeout: 10),
            "Settings root did not appear for \(caseName)"
        )
        for action in capture.actions {
            let button = app.buttons[action].firstMatch
            XCTAssertTrue(button.waitForExistence(timeout: 10), "Missing action: \(action)")
            button.tap()
        }
        XCTAssertTrue(
            app.staticTexts[capture.expectedText].firstMatch.waitForExistence(timeout: 10),
            "Expected state did not appear: \(capture.expectedText)"
        )

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "\(caseName)-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        for action in capture.returnActions {
            let button = app.buttons[action].firstMatch
            XCTAssertTrue(button.waitForExistence(timeout: 10), "Missing return action: \(action)")
            button.tap()
        }
        XCTAssertFalse(
            app.buttons["Close Settings"].firstMatch.waitForExistence(timeout: 2),
            "Settings remained open after returning from \(caseName)"
        )
    }

    private static let cases: [String: CaptureCase] = [
        "server-connection": CaptureCase(
            section: "Servers",
            actions: ["Edit Studio"],
            expectedText: "Server connection",
            returnActions: ["Close Settings"],
            rootText: "Saved connections"
        ),
        "remove-server": CaptureCase(
            section: "Servers",
            actions: ["Edit Studio", "Remove from device"],
            expectedText: "Remove server",
            returnActions: ["Cancel", "Close Settings"],
            rootText: "Saved connections"
        ),
        "new-template": CaptureCase(
            section: "Templates",
            actions: ["New template"],
            expectedText: "Untitled template",
            returnActions: ["Close editor", "Discard changes", "Close Settings"],
            rootText: "Server templates"
        ),
        "sync-extensions": CaptureCase(
            section: "Extensions",
            actions: ["Sync"],
            expectedText: "Sync extensions",
            returnActions: ["Back to Extensions", "Close Settings"],
            rootText: "AGENTS.md"
        ),
        "mcp-servers": CaptureCase(
            section: "Extensions",
            actions: ["MCP servers"],
            expectedText: "Design tools",
            returnActions: ["Back to Extensions", "Close Settings"],
            rootText: "AGENTS.md"
        ),
        "skills": CaptureCase(
            section: "Extensions",
            actions: ["Skills"],
            expectedText: "Skills",
            returnActions: ["Back to Extensions", "Close Settings"],
            rootText: "AGENTS.md"
        ),
        "agents-md": CaptureCase(
            section: "Extensions",
            actions: ["AGENTS.md", "opencode"],
            expectedText: "AGENTS.MD",
            returnActions: ["Back to Extensions", "Close Settings"],
            rootText: "AGENTS.md"
        ),
        "mcp-server-http": CaptureCase(
            section: "Extensions",
            actions: ["MCP servers", "Edit Design tools"],
            expectedText: "Design tools",
            returnActions: ["Cancel", "Back to Extensions", "Close Settings"],
            rootText: "AGENTS.md"
        ),
        "mcp-server-stdio": CaptureCase(
            section: "Extensions",
            actions: ["MCP servers", "Edit Workspace files"],
            expectedText: "Workspace files",
            returnActions: ["Cancel", "Back to Extensions", "Close Settings"],
            rootText: "AGENTS.md"
        ),
        "edit-skill": CaptureCase(
            section: "Extensions",
            actions: ["Skills", "Edit migration-review"],
            expectedText: "SKILL.md",
            returnActions: ["Cancel", "Back to Extensions", "Close Settings"],
            rootText: "AGENTS.md"
        ),
        "statistics-30-days": CaptureCase(
            section: "Statistics",
            actions: ["30 days"],
            expectedText: "Provider share",
            returnActions: ["Close Settings"],
            rootText: "Studio"
        ),
        "template-overview": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline"],
            expectedText: "Template name",
            returnActions: ["Close editor", "Close Settings"],
            rootText: "Server templates"
        ),
        "template-step-basic": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline", "Step clara_review", "Basic"],
            expectedText: "Configuration",
            returnActions: ["Close editor", "Close Settings"],
            rootText: "Server templates"
        ),
        "template-step-io": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline", "Step clara_review", "I/O"],
            expectedText: "Additional inputs",
            returnActions: ["Close editor", "Close Settings"],
            rootText: "Server templates"
        ),
        "template-step-transition": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline", "Step clara_review", "Transition"],
            expectedText: "Routing rules",
            returnActions: ["Close editor", "Close Settings"],
            rootText: "Server templates"
        ),
        "template-step-advanced": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline", "Step clara_review", "Advanced"],
            expectedText: "clara_review",
            returnActions: ["Close editor", "Close Settings"],
            rootText: "Server templates"
        ),
        "template-sub-template": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline", "Step sub_template", "Basic"],
            expectedText: "Step type",
            returnActions: ["Close editor", "Close Settings"],
            rootText: "Server templates"
        ),
        "template-invalid-destination": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline", "Step clara_review", "Transition", "Validate"],
            expectedText: "Validation found 1 problem",
            returnActions: ["Close editor", "Close Settings"],
            rootText: "Server templates",
            launchArguments: ["--settings-template-invalid-destination"]
        ),
        "delete-template": CaptureCase(
            section: "Templates",
            actions: ["Template dev-pipeline", "Delete template"],
            expectedText: "Delete dev-pipeline?",
            returnActions: ["Cancel", "Close editor", "Close Settings"],
            rootText: "Server templates"
        ),
    ]
}
