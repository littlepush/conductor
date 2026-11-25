import XCTest
@testable import c_major_ios

/// The input state machine and the publish body builder (design §3.4 table
/// and the web composer's rules).
final class ComposerModelsTests: XCTestCase {
    private let waitingQuestion = WaitingRequest(
        kind: "question", title: "DB?", description: "", options: ["PostgreSQL", "MySQL"],
        questions: nil, inputs: nil, phase: nil, requestID: "hr_1"
    )

    private let declaredEnumWait = WaitingRequest(
        kind: "verdict", title: "Approve?", description: "", options: ["approve", "reject"],
        questions: nil, inputs: nil, phase: nil, requestID: ""
    )

    private let declaredTextWait = WaitingRequest(
        kind: "input", title: "Notes?", description: "", options: [],
        questions: nil, inputs: nil, phase: nil, requestID: ""
    )

    // MARK: - Input state matrix

    func testComposerUsesMeasuredCampusDimensions() {
        XCTAssertEqual(ComposerLayout.phoneWidthInset, 10)
        XCTAssertEqual(ComposerLayout.padWidthInset, 20)
        XCTAssertEqual(ComposerLayout.phoneHeight, 78)
        XCTAssertEqual(ComposerLayout.padHeight, 73)
        XCTAssertEqual(ComposerLayout.optionsHitHeight, 44)
        XCTAssertEqual(ComposerLayout.compactToggleWidth, 22)
        XCTAssertEqual(ComposerLayout.compactToggleHeight, 12)
        XCTAssertEqual(ComposerLayout.optionFieldHeight, 32)
        XCTAssertEqual(ComposerLayout.trailingOptionsControlWidth, 14)
        XCTAssertEqual(ComposerLayout.optionsRowTrailingInset, 18)
        XCTAssertEqual(ComposerLayout.phoneDoneButtonOffset, 22)
        XCTAssertEqual(ComposerLayout.phoneOptionsScreenInset, 18)
        XCTAssertEqual(ComposerLayout.phoneSheetContentInset, 8)
        XCTAssertEqual(ComposerLayout.phoneOptionsHorizontalPadding, 10)
        XCTAssertEqual(ComposerLayout.phoneOptionsDetentHeight, 640)
        XCTAssertEqual(ComposerLayout.padOptionsPanelWidth, 520)
        XCTAssertEqual(ComposerLayout.padOptionsPanelHeight, 560)
        XCTAssertEqual(ComposerLayout.padOptionsSheetWidth, 614)
        XCTAssertEqual(ComposerLayout.padOptionsSheetHeight, 616)
        XCTAssertEqual(ComposerLayout.padOptionsLeadingClearWidth, 94)
        XCTAssertEqual(
            ComposerLayout.optionsHeight + ComposerLayout.textMinimumHeight + 8,
            ComposerLayout.phoneHeight
        )
        XCTAssertEqual(
            ComposerLayout.optionsHeight + ComposerLayout.textMinimumHeight + 3,
            ComposerLayout.padHeight
        )
        XCTAssertEqual(ComposerLayout.padActionSurfaceHeight, 32)
        let hitBounds = ComposerOptionsHitShape()
            .path(in: CGRect(x: 0, y: 0, width: 44, height: ComposerLayout.optionsHeight))
            .boundingRect
        XCTAssertEqual(hitBounds.height, ComposerLayout.optionsHitHeight)
        XCTAssertEqual(hitBounds.maxY, ComposerLayout.optionsHeight)
        let toggleHitBounds = ComposerCompactToggleHitShape()
            .path(in: CGRect(
                x: 0, y: 0,
                width: ComposerLayout.compactToggleWidth,
                height: ComposerLayout.optionsHeight
            ))
            .boundingRect
        XCTAssertEqual(toggleHitBounds.width, ComposerLayout.optionsHitHeight)
        XCTAssertEqual(toggleHitBounds.height, ComposerLayout.optionsHitHeight)
        let trailingHitBounds = ComposerTrailingOptionsHitShape()
            .path(in: CGRect(
                x: 0, y: 0,
                width: ComposerLayout.trailingOptionsControlWidth,
                height: ComposerLayout.optionsHeight
            ))
            .boundingRect
        XCTAssertEqual(trailingHitBounds.width, ComposerLayout.optionsHitHeight)
        XCTAssertEqual(trailingHitBounds.maxX, ComposerLayout.trailingOptionsControlWidth)
    }

    func testIdleEmptyContentDisablesSend() {
        let state = InputState.compute(activeTurn: nil, waiting: nil, hasSendableContent: false)
        XCTAssertEqual(state.primary, .disabled)
        XCTAssertFalse(state.primaryEnabled)
        XCTAssertFalse(state.showStop)
    }

    func testIdleWithContentShowsSend() {
        let state = InputState.compute(activeTurn: nil, waiting: nil, hasSendableContent: true)
        XCTAssertEqual(state.primary, .send)
    }

    func testRunningWithoutContentShowsStop() {
        let state = InputState.compute(activeTurn: Fixtures.runningTurn(), waiting: nil, hasSendableContent: false)
        XCTAssertEqual(state.primary, .stop)
        XCTAssertFalse(state.showStop)
    }

    func testRunningWithContentShowsQueuePlusStop() {
        let state = InputState.compute(activeTurn: Fixtures.runningTurn(), waiting: nil, hasSendableContent: true)
        XCTAssertEqual(state.primary, .queue)
        XCTAssertTrue(state.showStop, "QUEUE keeps an independent STOP (design §3.4)")
    }

    func testDeclaredTextWaitTakesOverWithSubmitAndInterrupt() {
        let state = InputState.compute(
            activeTurn: Fixtures.runningTurn(waitKind: "declared", waitJSON: #"{"kind":"input","title":"Notes?","description":"","options":[]}"#),
            waiting: declaredTextWait,
            hasSendableContent: true
        )
        XCTAssertEqual(state.primary, .submit)
        XCTAssertTrue(state.primaryEnabled)
        XCTAssertTrue(state.showInterrupt)
        XCTAssertTrue(state.takeOver)
        XCTAssertFalse(state.humanEntryWaiting)
    }

    func testDeclaredTextWaitWithoutAnswerDisablesSubmit() {
        let state = InputState.compute(
            activeTurn: Fixtures.runningTurn(waitKind: "declared", waitJSON: #"{"kind":"input","title":"Notes?","description":"","options":[]}"#),
            waiting: declaredTextWait,
            hasSendableContent: false
        )
        XCTAssertEqual(state.primary, .disabled)
        XCTAssertFalse(state.primaryEnabled)
        XCTAssertTrue(state.showInterrupt)
    }

    func testDeclaredVerdictWaitShowsDisabledQueueWithoutDraft() {
        let state = InputState.compute(
            activeTurn: Fixtures.runningTurn(waitKind: "declared", waitJSON: #"{"kind":"verdict","title":"Approve?","description":"","options":["approve","reject"]}"#),
            waiting: declaredEnumWait,
            hasSendableContent: false
        )
        XCTAssertEqual(state.primary, .queue)
        XCTAssertFalse(state.primaryEnabled)
        XCTAssertFalse(state.showStop)
        XCTAssertTrue(state.humanEntryWaiting)
        XCTAssertEqual(state.draftPrompt, "Add to queue...")
        XCTAssertFalse(state.takeOver)
    }

    func testAgentQuestionShowsHumanEntryAndQueueWithContent() {
        let state = InputState.compute(
            activeTurn: Fixtures.runningTurn(waitKind: "agent_question", waitJSON: #"{"kind":"question","title":"DB?","description":"","options":["PostgreSQL","MySQL"],"request_id":"hr_1"}"#),
            waiting: waitingQuestion,
            hasSendableContent: true
        )
        XCTAssertEqual(state.primary, .queue)
        XCTAssertTrue(state.primaryEnabled)
        XCTAssertFalse(state.showStop)
        XCTAssertTrue(state.humanEntryWaiting)
        XCTAssertEqual(state.draftPrompt, "Add to queue...")
        XCTAssertFalse(state.takeOver, "the normal draft stays available for queueing")
    }

    // MARK: - Publish body building

    func testExistingSessionBodyUsesPromptBlocksWithAttachmentsFirst() throws {
        var draft = Draft()
        draft.text = "  hello  "
        draft.provider = "opencode"
        draft.attachments = [
            DraftAttachment(id: UUID(), name: "shot.png", size: 3, localFileName: nil, uploadedURI: "file:///uploads/sessions/s/shot.png")
        ]
        let body = try PublishBodyBuilder.buildForExistingSession(draft)
        guard let blocks = body.prompt else { return XCTFail("expected prompt blocks") }
        XCTAssertEqual(blocks.count, 2)
        guard case .resourceLink(let uri, let name)? = blocks.first else {
            return XCTFail("attachment block must come first (api.md §6.3)")
        }
        XCTAssertEqual(uri, "file:///uploads/sessions/s/shot.png")
        XCTAssertEqual(name, "shot.png")
        guard case .text(let text)? = blocks.last else {
            return XCTFail("text block comes last")
        }
        XCTAssertEqual(text, "  hello  ", "the text rides on the request verbatim (design §6.2)")
        XCTAssertEqual(body.provider, "opencode")
        XCTAssertNil(body.workdir, "existing sessions never resend the workdir")
    }

    func testPickedSkillCommandKeepsItsTrailingSpaceOnSend() throws {
        // A picked `/name ` candidate must reach the server with its
        // trailing space intact — trimming only decides sendability.
        var draft = Draft()
        draft.text = "/how-to-coding "
        draft.provider = "opencode"
        let body = try PublishBodyBuilder.buildForExistingSession(draft)
        guard case .text(let text)? = body.prompt?.first else {
            return XCTFail("expected the text block")
        }
        XCTAssertEqual(text, "/how-to-coding ")
        // Whitespace-only text is not sendable content on its own.
        var blank = Draft()
        blank.text = "   "
        XCTAssertThrowsError(try PublishBodyBuilder.buildForExistingSession(blank))
    }

    func testTemplateModeOmitsProviderAgentThoughtAndModel() throws {
        var draft = Draft()
        draft.text = "run the plan"
        draft.template = "demo"
        draft.provider = "opencode"
        draft.agent = "build"
        draft.thoughtLevel = "high"
        draft.model = "opencode/k2"
        draft.autoChooseEnabled = true
        let body = try PublishBodyBuilder.buildForExistingSession(draft)
        XCTAssertNil(body.provider)
        XCTAssertNil(body.agent)
        XCTAssertNil(body.thoughtLevel)
        XCTAssertNil(body.model, "model stays in the draft but does not ride on a template request")
        XCTAssertEqual(body.conductorTemplate, "demo")
        XCTAssertEqual(body.autoChooseEnabled, true)
    }

    func testTemplateModeSendsAutoChooseWhenItIsOff() throws {
        var draft = Draft()
        draft.text = "run the plan"
        draft.template = "demo"
        draft.autoChooseEnabled = false

        let templatedBody = try PublishBodyBuilder.buildForExistingSession(draft)
        XCTAssertEqual(templatedBody.autoChooseEnabled, false)

        draft.template = nil
        draft.provider = "opencode"
        let manualBody = try PublishBodyBuilder.buildForExistingSession(draft)
        XCTAssertNil(manualBody.autoChooseEnabled)
    }

    func testNewSessionRequiresWorkdirAndProvider() {
        var draft = Draft()
        draft.text = "start"
        XCTAssertThrowsError(try PublishBodyBuilder.buildForNewSession(draft)) { error in
            XCTAssertEqual(error as? PublishBodyBuilder.BuildError, .missingWorkdir)
        }
        draft.workdir = "/tmp"
        XCTAssertThrowsError(try PublishBodyBuilder.buildForNewSession(draft)) { error in
            XCTAssertEqual(error as? PublishBodyBuilder.BuildError, .missingProvider)
        }
        draft.provider = "opencode"
        XCTAssertNoThrow(try PublishBodyBuilder.buildForNewSession(draft))
    }

    func testNewSessionWithTemplateNeedsNoProvider() throws {
        var draft = Draft()
        draft.text = "start"
        draft.workdir = "/tmp"
        draft.template = "demo"
        let body = try PublishBodyBuilder.buildForNewSession(draft)
        XCTAssertNil(body.provider, "creation with a template lets the server record the entry provider")
        XCTAssertEqual(body.workdir, "/tmp")
        XCTAssertEqual(body.conductorTemplate, "demo")
    }

    func testEmptyContentAndPendingUploadsAreRejected() {
        var draft = Draft()
        XCTAssertThrowsError(try PublishBodyBuilder.buildForExistingSession(draft)) { error in
            XCTAssertEqual(error as? PublishBodyBuilder.BuildError, .emptyContent)
        }
        draft.text = "hello"
        draft.attachments = [
            DraftAttachment(id: UUID(), name: "big.bin", size: 1, localFileName: "x", uploadedURI: nil)
        ]
        XCTAssertThrowsError(try PublishBodyBuilder.buildForExistingSession(draft)) { error in
            XCTAssertEqual(error as? PublishBodyBuilder.BuildError, .pendingUpload("big.bin"))
        }
    }

    // MARK: - Queue refill

    func testRefillDraftRestoresTextSelectorsAndAttachmentURIs() {
        let item = Fixtures.queueItem("""
        {"queue_id": "qu_1", "session_id": "cs_1", "created_at": "2026-11-01T10:00:00.000Z",
         "provider": "opencode", "agent": "build", "thought_level": "high",
         "model": "opencode/k2", "workdir": "/proj",
         "prompt": [
           {"type": "resource_link", "uri": "file:///uploads/sessions/s/a.png", "name": "a.png"},
           {"type": "text", "text": "first line"},
           {"type": "text", "text": "second line"}],
         "conductor_template": {"name": "demo"}, "auto_choose_enabled": true, "preferred": false}
        """)
        let draft = PublishBodyBuilder.refillDraft(from: item)
        XCTAssertEqual(draft.text, "first line\nsecond line")
        XCTAssertEqual(draft.attachments.count, 1)
        XCTAssertEqual(draft.attachments.first?.uploadedURI, "file:///uploads/sessions/s/a.png", "the server uri rides again — no re-upload")
        XCTAssertEqual(draft.workdir, "/proj")
        XCTAssertEqual(draft.template, "demo")
        XCTAssertTrue(draft.autoChooseEnabled)
        XCTAssertEqual(draft.provider, "opencode")
        XCTAssertEqual(draft.model, "opencode/k2")
    }

    func testRefillDraftMergesExistingInputAndDefaultsMissingAutomaticAnswersToOff() {
        let existingAttachment = DraftAttachment(
            id: UUID(), name: "existing.txt", size: 1,
            localFileName: nil, uploadedURI: "file:///uploads/existing.txt"
        )
        var current = Draft()
        current.text = "Unsent input"
        current.provider = "codex"
        current.attachments = [existingAttachment]
        current.autoChooseEnabled = true
        let item = Fixtures.queueItem("""
        {"queue_id": "qu_1", "session_id": "cs_1", "created_at": "2026-11-01T10:00:00.000Z",
         "provider": null, "agent": null, "thought_level": null, "model": null, "workdir": "/proj",
         "prompt": [
           {"type": "resource_link", "uri": "file:///uploads/queued.txt", "name": "queued.txt"},
           {"type": "text", "text": "Queued input"}],
         "conductor_template": null, "preferred": false}
        """)

        let merged = PublishBodyBuilder.refillDraft(from: item, merging: current)

        XCTAssertEqual(merged.text, "Unsent input\nQueued input")
        XCTAssertEqual(merged.attachments.map(\.name), ["existing.txt", "queued.txt"])
        XCTAssertNil(merged.template)
        XCTAssertNil(merged.provider)
        XCTAssertNil(merged.agent)
        XCTAssertNil(merged.thoughtLevel)
        XCTAssertNil(merged.model)
        XCTAssertEqual(merged.workdir, "/proj")
        XCTAssertFalse(merged.autoChooseEnabled)
    }

    func testManualQueueItemClearsCurrentTemplateBeforeRepublish() throws {
        var current = Draft()
        current.text = "Unsent input"
        current.template = "FixProblem"
        current.autoChooseEnabled = true
        let item = Fixtures.queueItem("""
        {"queue_id": "qu_1", "session_id": "cs_1", "created_at": "2026-11-01T10:00:00.000Z",
         "provider": "opencode", "agent": "build", "thought_level": "high",
         "model": "opencode/k2", "workdir": "/proj",
         "prompt": [{"type": "text", "text": "Queued input"}],
         "conductor_template": null, "auto_choose_enabled": false, "preferred": false}
        """)

        let merged = PublishBodyBuilder.refillDraft(from: item, merging: current)
        let body = try PublishBodyBuilder.buildForExistingSession(merged)

        XCTAssertNil(merged.template)
        XCTAssertEqual(merged.provider, "opencode")
        XCTAssertEqual(body.provider, "opencode")
        XCTAssertEqual(body.agent, "build")
        XCTAssertEqual(body.thoughtLevel, "high")
        XCTAssertEqual(body.model, "opencode/k2")
        XCTAssertNil(body.conductorTemplate)
        XCTAssertNil(body.autoChooseEnabled)
    }
}
