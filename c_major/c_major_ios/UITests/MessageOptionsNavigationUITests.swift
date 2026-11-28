import XCTest

final class MessageOptionsNavigationUITests: XCTestCase {
    private struct CaptureCase {
        let launchArguments: [String]
        let selectorToOpen: String?
        let expectedElement: String
        let additionalExpectedElements: [String]
        let expectedValue: String?

        init(
            launchArguments: [String],
            selectorToOpen: String?,
            expectedElement: String,
            additionalExpectedElements: [String] = [],
            expectedValue: String? = nil
        ) {
            self.launchArguments = launchArguments
            self.selectorToOpen = selectorToOpen
            self.expectedElement = expectedElement
            self.additionalExpectedElements = additionalExpectedElements
            self.expectedValue = expectedValue
        }
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    func testNewSessionDefault() throws { try capture("new-session") }
    func testNewSessionClaude() throws { try capture("new-session-claude") }
    func testNewSessionProviderMenu() throws { try capture("new-session-provider-menu") }
    func testNewSessionTemplateMenu() throws { try capture("new-session-template-menu") }
    func testNewSessionAgentMenu() throws { try capture("new-session-agent-menu") }
    func testNewSessionThoughtMenu() throws { try capture("new-session-thought-menu") }
    func testNewSessionModelMenu() throws { try capture("new-session-model-menu") }
    func testNewSessionReady() throws { try capture("new-session-ready") }
    func testNewSessionTemplate() throws { try capture("new-session-template") }
    func testNewSessionEmpty() throws { try capture("new-session-empty") }
    func testNewSessionAgentSet() throws { try capture("new-session-agent-set") }
    func testNewSessionBuild() throws { try capture("new-session-build") }
    func testNewSessionThoughtSet() throws { try capture("new-session-thought-set") }
    func testNewSessionMedium() throws { try capture("new-session-medium") }
    func testNewSessionXHigh() throws { try capture("new-session-xhigh") }
    func testNewSessionModel2() throws { try capture("new-session-model2") }
    func testNewSessionTemplateOff() throws { try capture("new-session-template-off") }

    func testNewSessionWorkingDirectory() throws {
        let app = XCUIApplication()
        app.launchArguments = [
            "--message-visual-fixture",
            "--new-session-working-directory",
        ]
        app.launch()

        let newSession = try XCTUnwrap(
            waitForHittableButton("New session", in: app),
            "The home page did not expose its normal New session action"
        )
        newSession.tap()

        XCTAssertTrue(
            app.staticTexts["First message"].firstMatch.waitForExistence(timeout: 10),
            "The normal New session page did not appear"
        )
        let directory = app.buttons["~/projects/con"].firstMatch
        XCTAssertTrue(
            directory.waitForExistence(timeout: 10),
            "The working directory field did not expose its current path"
        )
        directory.tap()

        for label in [
            "Working directory",
            "Path",
            "Suggested directories",
            "~/projects/conductor",
            "~/projects/conductor/baton",
            "~/projects/conductor/podium",
            "Use this directory",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "The working directory page did not expose: \(label)"
            )
        }

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "new-session-working-directory-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "new-session-working-directory-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)

        let cancel = try XCTUnwrap(
            waitForHittableButton("Cancel", in: app),
            "The working directory page did not expose its normal close action"
        )
        cancel.tap()
        XCTAssertTrue(
            app.staticTexts["First message"].firstMatch.waitForExistence(timeout: 10),
            "The New session page did not reappear"
        )
    }

    func testSessionsOpened() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", "--sessions-opened"]
        app.launch()

        // "Opened" (the old same-day relative-time text) is gone from the
        // sidebar rows by design: the list shows "• title" and
        // "provider - folder" only, no timestamps.
        for label in [
            "Sessions",
            "Find a session",
            "支付模块重构",
            "修复 podium WS 断线重连",
            "review baton 上报协议实现",
            "整理发布 checklist v0.2",
            "Running",
            "Waiting",
            "Completed",
            "Failed",
            "Open session",
            "Studio",
            "Connected",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "The Sessions page did not expose: \(label)"
            )
        }

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "sessions-opened-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "sessions-opened-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)

        let newSession = try XCTUnwrap(
            waitForHittableButton("New session", in: app),
            "The Sessions page did not expose its normal New session action"
        )
        newSession.tap()
        XCTAssertTrue(
            app.staticTexts["First message"].firstMatch.waitForExistence(timeout: 10),
            "The normal New session page did not appear"
        )
        let close = try XCTUnwrap(
            waitForHittableButton("Back to sessions", in: app),
            "New session did not expose its normal back action"
        )
        close.tap()
        XCTAssertTrue(
            app.staticTexts["Opened"].firstMatch.waitForExistence(timeout: 10),
            "The Sessions page did not reappear"
        )
    }

    func testSessionsEmpty() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", "--sessions-empty"]
        app.launch()

        for label in [
            "Sessions",
            "No open sessions",
            "Start a session in a working directory, or reopen one from history.",
            "New session",
            "Open session",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "The empty Sessions page did not expose: \(label)"
            )
        }

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "sessions-empty-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "sessions-empty-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)

        let newSession = try XCTUnwrap(
            waitForHittableButton("New session", in: app),
            "The empty Sessions page did not expose its New session action"
        )
        newSession.tap()
        XCTAssertTrue(
            app.staticTexts["First message"].firstMatch.waitForExistence(timeout: 10),
            "The normal New session page did not appear"
        )
        let close = try XCTUnwrap(
            waitForHittableButton("Back to sessions", in: app),
            "New session did not expose its normal back action"
        )
        close.tap()
        XCTAssertTrue(
            app.staticTexts["No open sessions"].firstMatch.waitForExistence(timeout: 10),
            "The empty Sessions page did not reappear"
        )
    }

    func testOpenSession() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", "--open-session"]
        app.launch()

        let openSession = try XCTUnwrap(
            waitForHittableButton("Open session", in: app),
            "The empty Sessions page did not expose its Open session action"
        )
        openSession.tap()

        for label in [
            "Open session",
            "Search all sessions",
            "Recent sessions",
            "支付模块重构",
            "迁移前备份计划",
            "协议兼容性检查",
            "同步构建依赖",
            "Oct 25",
            "Oct 24",
            "Oct 22",
            "Oct 18",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "The Open session page did not expose: \(label)"
            )
        }

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "open-session-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "open-session-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)

        let back = try XCTUnwrap(
            waitForHittableButton("Back", in: app),
            "The Open session page did not expose its normal back action"
        )
        back.tap()

        XCTAssertTrue(
            app.buttons["Open session"].firstMatch.waitForExistence(timeout: 10),
            "The empty Sessions page did not reappear"
        )

        let returnedScreenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        returnedScreenshot.name = "open-session-returned-to-sessions"
        returnedScreenshot.lifetime = .keepAlways
        add(returnedScreenshot)

        let returnedHierarchy = XCTAttachment(string: app.debugDescription)
        returnedHierarchy.name = "open-session-returned-accessibility-hierarchy"
        returnedHierarchy.lifetime = .keepAlways
        add(returnedHierarchy)
    }

    func testRunningSessionCampus() throws {
        try captureRunningSession(
            launchArgument: "--running-session-campus",
            attachmentName: "running-session-campus"
        )
    }

    func testRunningSessionCampusNight() throws {
        try captureRunningSession(
            launchArgument: "--running-session-campus-night",
            attachmentName: "running-session-campus-night"
        )
    }

    func testStopThisTurnCampus() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", "--stop-this-turn-campus"]
        app.launch()

        let session = app.buttons.containing(
            .staticText,
            identifier: "支付模块重构"
        ).firstMatch
        XCTAssertTrue(
            session.waitForExistence(timeout: 10),
            "The Sessions page did not expose the running session"
        )
        session.tap()

        for label in [
            "支付模块重构",
            "Turn 01",
            "Job 01 · archer",
            "Job 02 · archer__formatter",
            "Edit src/payment/core.py",
            "Write .opencode/plans/payment-refactor.md",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "The running session did not expose: \(label)"
            )
        }
        XCTAssertTrue(
            app.buttons["Collapse Turn 1"].firstMatch.waitForExistence(timeout: 10),
            "Turn 01 was not expanded before opening the stop confirmation"
        )
        for duration in ["12s", "22s"] {
            XCTAssertTrue(
                app.staticTexts[duration].firstMatch.waitForExistence(timeout: 10),
                "A completed tool call did not expose its duration: \(duration)"
            )
        }

        let stop = try XCTUnwrap(
            waitForHittableButton("Stop", in: app),
            "The running session did not expose its Stop action"
        )
        stop.tap()

        for label in [
            "Stop the current turn?",
            "The current work will stop. Your draft and attachments will remain here.",
            "Stop turn",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "The stop confirmation did not expose: \(label)"
            )
        }
        addScreenshotAndHierarchy(named: "stop-this-turn", app: app)

        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.2)).tap()
        XCTAssertNotNil(
            waitForHittableButton("Stop", in: app),
            "The running session did not reappear after dismissing the confirmation"
        )

        let sessions = try XCTUnwrap(waitForHittableButton("Sessions", in: app))
        sessions.tap()
        XCTAssertTrue(app.staticTexts["Sessions"].firstMatch.waitForExistence(timeout: 10))
        addScreenshotAndHierarchy(named: "stop-this-turn-returned", app: app)
    }

    func testQueueDeckCampus() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", "--queue-deck-campus"]
        app.launch()

        let session = app.buttons.containing(
            .staticText,
            identifier: "支付模块重构"
        ).firstMatch
        XCTAssertTrue(session.waitForExistence(timeout: 10))
        session.tap()

        let queueBar = app.buttons.matching(
            NSPredicate(format: "label BEGINSWITH 'Queue, 3 messages'")
        ).firstMatch
        XCTAssertTrue(queueBar.waitForExistence(timeout: 10))
        addScreenshotAndHierarchy(named: "queue-deck", app: app)

        queueBar.tap()
        let handle = app.otherElements["Queue panel handle"].firstMatch
        XCTAssertTrue(handle.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["3 messages"].firstMatch.exists)
        for prompt in [
            "把对账模块的存储引擎改为 PostgreSQL 方案",
            "更新 README 安装章节，补充从备份恢复的步骤",
            "跑完这轮后把迁移脚本提交到 dev 分支",
        ] {
            XCTAssertTrue(app.staticTexts[prompt].firstMatch.exists)
        }
        addScreenshotAndHierarchy(named: "queue-deck-open", app: app)

        XCTAssertGreaterThanOrEqual(app.scrollViews.count, 2)
        let queueScrollView = app.scrollViews.element(boundBy: 1)
        let thirdCard = app.otherElements.matching(
            NSPredicate(format: "label BEGINSWITH 'Queued item 3:'")
        ).firstMatch
        XCTAssertTrue(thirdCard.exists)
        queueScrollView.swipeUp()
        XCTAssertTrue(thirdCard.isHittable)
        addScreenshotAndHierarchy(named: "queue-deck-open-third-card", app: app)

        handle.swipeDown()
        XCTAssertTrue(queueBar.waitForExistence(timeout: 10))
        let sessions = try XCTUnwrap(waitForHittableButton("Sessions", in: app))
        sessions.tap()
        XCTAssertTrue(app.staticTexts["Sessions"].firstMatch.waitForExistence(timeout: 10))
        addScreenshotAndHierarchy(named: "queue-deck-returned", app: app)
    }

    func testQueueDeckTallCampus() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", "--queue-deck-tall-campus"]
        app.launch()

        let session = app.buttons.containing(
            .staticText,
            identifier: "支付模块重构"
        ).firstMatch
        XCTAssertTrue(session.waitForExistence(timeout: 10))
        session.tap()

        let queueBar = app.buttons.matching(
            NSPredicate(format: "label BEGINSWITH 'Queue, 7 messages'")
        ).firstMatch
        XCTAssertTrue(queueBar.waitForExistence(timeout: 10))
        queueBar.tap()

        let handle = app.otherElements["Queue panel handle"].firstMatch
        XCTAssertTrue(handle.waitForExistence(timeout: 10))
        handle.swipeUp()
        XCTAssertTrue(app.staticTexts["7 messages"].firstMatch.exists)
        for prompt in [
            "把对账模块的存储引擎改为 PostgreSQL 方案",
            "更新 README 安装章节，补充从备份恢复的步骤",
            "跑完这轮后把迁移脚本提交到 dev 分支",
            "给 ledger.bin 的解析加上单元测试",
            "核对 rollback.md 里的回滚顺序",
            "发布前更新 VERSION.md 和变更日志",
        ] {
            XCTAssertTrue(app.staticTexts[prompt].firstMatch.exists)
        }
        addScreenshotAndHierarchy(named: "queue-deck-tall", app: app)

        XCTAssertGreaterThanOrEqual(app.scrollViews.count, 2)
        let queueScrollView = app.scrollViews.element(boundBy: 1)
        let fourthCard = app.otherElements.matching(
            NSPredicate(format: "label BEGINSWITH 'Queued item 4:'")
        ).firstMatch
        let fifthCard = app.otherElements.matching(
            NSPredicate(format: "label BEGINSWITH 'Queued item 5:'")
        ).firstMatch
        let sixthCard = app.otherElements.matching(
            NSPredicate(format: "label BEGINSWITH 'Queued item 6:'")
        ).firstMatch
        let scrollStart = queueScrollView.coordinate(
            withNormalizedOffset: CGVector(dx: 0.5, dy: 0.8)
        )
        let scrollEnd = queueScrollView.coordinate(
            withNormalizedOffset: CGVector(dx: 0.5, dy: 0.2)
        )
        scrollStart.press(forDuration: 0.1, thenDragTo: scrollEnd)
        XCTAssertTrue(fourthCard.isHittable)
        XCTAssertTrue(fifthCard.isHittable)
        addScreenshotAndHierarchy(named: "queue-deck-tall-lower", app: app)

        queueScrollView.swipeUp()
        XCTAssertTrue(sixthCard.isHittable)
        addScreenshotAndHierarchy(named: "queue-deck-tall-lowest", app: app)

        handle.swipeDown()
        handle.swipeDown()
        XCTAssertTrue(queueBar.waitForExistence(timeout: 10))
        let sessions = try XCTUnwrap(waitForHittableButton("Sessions", in: app))
        sessions.tap()
        XCTAssertTrue(app.staticTexts["Sessions"].firstMatch.waitForExistence(timeout: 10))
        addScreenshotAndHierarchy(named: "queue-deck-tall-returned", app: app)
    }

    func testQueueEditInComposerCampus() throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", "--queue-edit-in-composer-campus"]
        app.launch()

        let session = app.buttons.containing(
            .staticText,
            identifier: "支付模块重构"
        ).firstMatch
        XCTAssertTrue(session.waitForExistence(timeout: 10))
        session.tap()

        let queueBar = app.buttons.matching(
            NSPredicate(format: "label BEGINSWITH 'Queue, 3 messages'")
        ).firstMatch
        XCTAssertTrue(queueBar.waitForExistence(timeout: 10))
        queueBar.tap()

        let editButton = app.buttons["Edit this queued item"].firstMatch
        XCTAssertTrue(editButton.waitForExistence(timeout: 10))
        editButton.tap()

        let editingBar = app.buttons.matching(
            NSPredicate(
                format: "label == 'Queue editing. The queue holds 2 messages. Double tap to expand.'"
            )
        ).firstMatch
        XCTAssertTrue(editingBar.waitForExistence(timeout: 10))
        let composer = app.textViews.firstMatch
        XCTAssertTrue(composer.waitForExistence(timeout: 10))
        XCTAssertEqual(
            composer.value as? String,
            "把对账模块的存储引擎改为 PostgreSQL 方案"
        )
        XCTAssertTrue(app.buttons["Show 2 attachments"].firstMatch.exists)
        for label in [
            "支付模块重构",
            "Turn 01",
            "Turn 02",
            "补充：数据库选型确定后更新迁移章节",
            "Job 03 · clara_review",
            "Thinking",
        ] {
            XCTAssertTrue(app.descendants(matching: .any)[label].firstMatch.exists)
        }
        addScreenshotAndHierarchy(named: "queue-edit-in-composer", app: app)

        let sessions = try XCTUnwrap(waitForHittableButton("Sessions", in: app))
        sessions.tap()
        XCTAssertTrue(app.staticTexts["Sessions"].firstMatch.waitForExistence(timeout: 10))
        addScreenshotAndHierarchy(named: "queue-edit-in-composer-returned", app: app)
    }

    private func addScreenshotAndHierarchy(named name: String, app: XCUIApplication) {
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "\(name)-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "\(name)-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)
    }

    private func captureRunningSession(
        launchArgument: String,
        attachmentName: String
    ) throws {
        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture", launchArgument]
        app.launch()

        let session = app.buttons.containing(
            .staticText,
            identifier: "支付模块重构"
        ).firstMatch
        XCTAssertTrue(
            session.waitForExistence(timeout: 10),
            "The Sessions page did not expose the running session"
        )
        session.tap()

        for label in [
            "支付模块重构",
            "补充：迁移章节加回滚策略",
            "cody",
        ] {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "The running session did not expose: \(label)"
            )
        }
        let composer = app.textViews.firstMatch
        XCTAssertTrue(
            composer.waitForExistence(timeout: 10),
            "The running session did not expose the composer input"
        )
        XCTAssertEqual(
            composer.value as? String,
            "双写期间出问题怎么回退",
            "The running session composer did not keep the fixed draft"
        )

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "\(attachmentName)-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "\(attachmentName)-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)

        let sessions = try XCTUnwrap(
            waitForHittableButton("Sessions", in: app),
            "The running session did not expose its normal back action"
        )
        sessions.tap()
        XCTAssertTrue(
            app.staticTexts["Sessions"].firstMatch.waitForExistence(timeout: 10),
            "The Sessions page did not reappear"
        )

        let returnedScreenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        returnedScreenshot.name = "\(attachmentName)-returned-to-sessions"
        returnedScreenshot.lifetime = .keepAlways
        add(returnedScreenshot)

        let returnedHierarchy = XCTAttachment(string: app.debugDescription)
        returnedHierarchy.name = "\(attachmentName)-returned-accessibility-hierarchy"
        returnedHierarchy.lifetime = .keepAlways
        add(returnedHierarchy)
    }

    private func capture(_ caseName: String) throws {
        let capture = try XCTUnwrap(Self.cases[caseName], "Unknown Message options case: \(caseName)")

        let app = XCUIApplication()
        app.launchArguments = ["--message-visual-fixture"] + capture.launchArguments
        app.launch()

        let newSession = try XCTUnwrap(
            waitForHittableButton("New session", in: app),
            "The home page did not expose its normal New session action"
        )
        if app.windows.firstMatch.frame.width > 600 {
            for label in ["now", "1h", "3h", "Yesterday"] {
                XCTAssertTrue(
                    app.staticTexts[label].firstMatch.waitForExistence(timeout: 10),
                    "The fixed session time did not appear: \(label)"
                )
            }
        }
        newSession.tap()

        XCTAssertTrue(
            app.staticTexts["First message"].firstMatch.waitForExistence(timeout: 10),
            "The normal New session page did not appear for \(caseName)"
        )
        if let selectorToOpen = capture.selectorToOpen {
            let selector = app.buttons[selectorToOpen].firstMatch
            XCTAssertTrue(
                selector.waitForExistence(timeout: 10),
                "The selector did not appear: \(selectorToOpen)"
            )
            selector.tap()
        }
        let expectedElement = capture.expectedValue == nil
            ? app.descendants(matching: .any)[capture.expectedElement].firstMatch
            : app.switches[capture.expectedElement].firstMatch
        XCTAssertTrue(
            expectedElement.waitForExistence(timeout: 10),
            "Expected state did not appear: \(capture.expectedElement)"
        )
        if let expectedValue = capture.expectedValue {
            XCTAssertEqual(
                expectedElement.value as? String,
                expectedValue,
                "Unexpected value for \(capture.expectedElement)"
            )
        }
        for label in capture.additionalExpectedElements {
            XCTAssertTrue(
                app.descendants(matching: .any)[label].firstMatch.waitForExistence(timeout: 10),
                "Expected state did not appear: \(label)"
            )
        }

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "\(caseName)-raw"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let hierarchy = XCTAttachment(string: app.debugDescription)
        hierarchy.name = "\(caseName)-accessibility-hierarchy"
        hierarchy.lifetime = .keepAlways
        add(hierarchy)

        let close = waitForHittableButton("Back to sessions", in: app, timeout: 1)
            ?? waitForHittableButton("Close new session", in: app)
        try XCTUnwrap(close, "New session did not expose its normal close action").tap()
        XCTAssertNotNil(
            waitForHittableButton("New session", in: app),
            "The session entry did not reappear after \(caseName)"
        )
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

    private static let cases: [String: CaptureCase] = [
        "new-session": CaptureCase(
            launchArguments: [],
            selectorToOpen: nil,
            expectedElement: "Provider, opencode",
            additionalExpectedElements: [
                "Template, None", "Agent, None", "Thought, Default", "Model, Default",
            ]
        ),
        "new-session-claude": CaptureCase(
            launchArguments: ["--new-session-claude"],
            selectorToOpen: nil,
            expectedElement: "Provider, claude",
            additionalExpectedElements: [
                "Template, None", "Agent, None", "Thought, Default", "Model, Default",
            ]
        ),
        "new-session-provider-menu": CaptureCase(
            launchArguments: [],
            selectorToOpen: "Provider, opencode",
            expectedElement: "claude",
            additionalExpectedElements: [
                "Template, None", "Agent, None", "Thought, Default", "Model, Default",
            ]
        ),
        "new-session-template-menu": CaptureCase(
            launchArguments: ["--new-session-template-menu"],
            selectorToOpen: "Template, None",
            expectedElement: "dev-pipeline",
            additionalExpectedElements: [
                "Provider, opencode", "Agent, review", "Thought, high", "Model, m_1",
            ]
        ),
        "new-session-agent-menu": CaptureCase(
            launchArguments: [],
            selectorToOpen: "Agent, None",
            expectedElement: "build",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Thought, Default", "Model, Default",
            ]
        ),
        "new-session-thought-menu": CaptureCase(
            launchArguments: ["--new-session-thought-state"],
            selectorToOpen: "Thought, Default",
            expectedElement: "xhigh",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Agent, review", "Model, Default",
            ]
        ),
        "new-session-model-menu": CaptureCase(
            launchArguments: ["--new-session-model-state"],
            selectorToOpen: "Model, Default",
            expectedElement: "m_2",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Agent, review", "Thought, high",
            ]
        ),
        "new-session-ready": CaptureCase(
            launchArguments: ["--new-session-ready"],
            selectorToOpen: nil,
            expectedElement: "Model, m_1",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Agent, review", "Thought, high",
            ]
        ),
        "new-session-template": CaptureCase(
            launchArguments: ["--new-session-template"],
            selectorToOpen: nil,
            expectedElement: "Auto choose",
            additionalExpectedElements: [
                "Template, dev-pipeline", "Provider", "opencode", "Agent", "review",
                "Thought", "high", "Model", "m_1",
            ],
            expectedValue: "On"
        ),
        "new-session-empty": CaptureCase(
            launchArguments: ["--new-session-empty"],
            selectorToOpen: nil,
            expectedElement: "Provider, None",
            additionalExpectedElements: [
                "Template, None", "Agent, None", "Thought, Default", "Model, Default",
            ]
        ),
        "new-session-agent-set": CaptureCase(
            launchArguments: ["--new-session-agent-set"],
            selectorToOpen: nil,
            expectedElement: "Agent, review",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Thought, Default", "Model, Default",
            ]
        ),
        "new-session-build": CaptureCase(
            launchArguments: ["--new-session-agent-build"],
            selectorToOpen: nil,
            expectedElement: "Agent, build",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Thought, Default", "Model, Default",
            ]
        ),
        "new-session-thought-set": CaptureCase(
            launchArguments: ["--new-session-thought-high"],
            selectorToOpen: nil,
            expectedElement: "Thought, high",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Agent, review", "Model, Default",
            ]
        ),
        "new-session-medium": CaptureCase(
            launchArguments: ["--new-session-thought-medium"],
            selectorToOpen: nil,
            expectedElement: "Thought, medium",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Agent, review", "Model, Default",
            ]
        ),
        "new-session-xhigh": CaptureCase(
            launchArguments: ["--new-session-thought-xhigh"],
            selectorToOpen: nil,
            expectedElement: "Thought, xhigh",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Agent, review", "Model, Default",
            ]
        ),
        "new-session-model2": CaptureCase(
            launchArguments: ["--new-session-model-m2"],
            selectorToOpen: nil,
            expectedElement: "Model, m_2",
            additionalExpectedElements: [
                "Template, None", "Provider, opencode", "Agent, review", "Thought, high",
            ]
        ),
        "new-session-template-off": CaptureCase(
            launchArguments: ["--new-session-template-off"],
            selectorToOpen: nil,
            expectedElement: "Auto choose",
            additionalExpectedElements: [
                "Template, dev-pipeline", "Provider", "opencode", "Agent", "review",
                "Thought", "high", "Model", "m_1",
            ],
            expectedValue: "Off"
        ),
    ]
}
