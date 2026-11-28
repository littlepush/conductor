import XCTest
@testable import c_major_ios

/// The agent answer body builder (api.md §4.2f): single choice with an
/// optional supplement, free text for option-less questions, true
/// multi-select choices, and the per-question `answers` array.
final class HumanRequestAnswerTests: XCTestCase {
    func testCompactPadSummaryUsesTheWorkspaceWidthPolicy() {
        XCTAssertEqual(HumanRequestBannerLayout.compactPadHeight, 50)
        XCTAssertEqual(HumanRequestBannerLayout.compactPadButtonWidth, 88)
        XCTAssertTrue(HumanRequestBannerLayout.usesCompactPadSummary(
            isPad: true,
            totalWidth: 600,
            horizontalSizeClassIsCompact: false,
            isVerdictPhase: false
        ))
        XCTAssertTrue(HumanRequestBannerLayout.usesCompactPadSummary(
            isPad: true,
            totalWidth: 1_194,
            horizontalSizeClassIsCompact: true,
            isVerdictPhase: false
        ))
        XCTAssertFalse(HumanRequestBannerLayout.usesCompactPadSummary(
            isPad: true,
            totalWidth: 900,
            horizontalSizeClassIsCompact: false,
            isVerdictPhase: false
        ))
        XCTAssertFalse(HumanRequestBannerLayout.usesCompactPadSummary(
            isPad: true,
            totalWidth: 600,
            horizontalSizeClassIsCompact: false,
            isVerdictPhase: true
        ))
    }

    func testVerdictSummaryUsesTheInlineCampusLayoutOnlyOnWidePad() {
        XCTAssertTrue(HumanRequestBannerLayout.usesInlineVerdictSummary(
            isPad: true,
            totalWidth: 1_194,
            horizontalSizeClassIsCompact: false,
            isVerdictPhase: true
        ))
        XCTAssertFalse(HumanRequestBannerLayout.usesInlineVerdictSummary(
            isPad: true,
            totalWidth: 600,
            horizontalSizeClassIsCompact: false,
            isVerdictPhase: true
        ))
        XCTAssertFalse(HumanRequestBannerLayout.usesInlineVerdictSummary(
            isPad: false,
            totalWidth: 1_194,
            horizontalSizeClassIsCompact: false,
            isVerdictPhase: true
        ))
        XCTAssertFalse(HumanRequestBannerLayout.usesInlineVerdictSummary(
            isPad: true,
            totalWidth: 1_194,
            horizontalSizeClassIsCompact: false,
            isVerdictPhase: false
        ))
        XCTAssertEqual(HumanRequestAnswerLayout.optionMinimumTapHeight, 44)
    }

    private func question(
        options: [String], multiSelect: Bool? = nil
    ) -> RequestQuestion {
        RequestQuestion(
            header: "q", question: "Pick one", options: options,
            multiSelect: multiSelect, optionDetails: nil
        )
    }

    func testSingleQuestionChoiceWithSupplement() throws {
        let body = HumanRequestAnswer.buildBody(
            questions: [question(options: ["Approve", "Reject"])],
            selections: [["Approve"]],
            texts: ["with a note"]
        )
        guard case .agentChoice(let choice, let text) = body else {
            return XCTFail("expected agentChoice, got \(body)")
        }
        XCTAssertEqual(choice, .single("Approve"))
        XCTAssertEqual(text, "with a note")
        // The JSON carries the string form plus the text field.
        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        XCTAssertEqual(object["choice"] as? String, "Approve")
        XCTAssertEqual(object["text"] as? String, "with a note")
    }

    func testSingleQuestionFreeTextWhenNothingSelected() throws {
        let body = HumanRequestAnswer.buildBody(
            questions: [question(options: [])],
            selections: [[]],
            texts: ["the whole answer"]
        )
        XCTAssertEqual(body, .agentText("the whole answer"))
        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        XCTAssertEqual(object["text"] as? String, "the whole answer")
        XCTAssertNil(object["choice"])
    }

    func testMultiSelectQuestionSubmitsEveryChoiceInDeclaredOrder() throws {
        let body = HumanRequestAnswer.buildBody(
            questions: [question(options: ["a", "b", "c"], multiSelect: true)],
            selections: [["c", "a"]],
            texts: [""]
        )
        guard case .agentChoice(let choice, let text) = body else {
            return XCTFail("expected agentChoice, got \(body)")
        }
        XCTAssertEqual(choice, .multiple(["a", "c"]))
        XCTAssertNil(text, "an empty supplement is not sent")
        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        XCTAssertEqual(object["choice"] as? [String], ["a", "c"])
    }

    func testMultiSelectQuestionWithOneChoiceStillUsesAnArray() throws {
        let body = HumanRequestAnswer.buildBody(
            questions: [question(options: ["a", "b", "c"], multiSelect: true)],
            selections: [["b"]],
            texts: [""]
        )

        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        XCTAssertEqual(object["choice"] as? [String], ["b"])
        XCTAssertNil(object["choice"] as? String)
    }

    func testMultiSelectQuestionKeepsItsSupplement() throws {
        let body = HumanRequestAnswer.buildBody(
            questions: [question(options: ["a", "b", "c"], multiSelect: true)],
            selections: [["c", "a"]],
            texts: ["check both paths"]
        )

        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        XCTAssertEqual(object["choice"] as? [String], ["a", "c"])
        XCTAssertEqual(object["text"] as? String, "check both paths")
    }

    func testMultiSelectAddsSeveralChoicesAndTogglesAChoiceOff() {
        let question = question(options: ["a", "b", "c"], multiSelect: true)
        var selection: Set<String> = []

        selection = HumanRequestAnswer.selection(
            afterTapping: "a", for: question, current: selection
        )
        selection = HumanRequestAnswer.selection(
            afterTapping: "b", for: question, current: selection
        )
        XCTAssertEqual(selection, ["a", "b"])

        selection = HumanRequestAnswer.selection(
            afterTapping: "a", for: question, current: selection
        )
        XCTAssertEqual(selection, ["b"])
    }

    func testSingleChoiceChangesTheEarlierSelection() {
        let question = question(options: ["Approve", "Reject"])
        let changed = HumanRequestAnswer.selection(
            afterTapping: "Reject", for: question, current: ["Approve"]
        )

        XCTAssertEqual(changed, ["Reject"])
    }

    func testMultiQuestionBuildsTheAnswersArrayInOrder() throws {
        let questions = [
            question(options: ["Approve", "Reject"]),
            question(options: ["a", "b"], multiSelect: true),
            question(options: []),
        ]
        let body = HumanRequestAnswer.buildBody(
            questions: questions,
            selections: [["Reject"], ["b", "a"], []],
            texts: ["", "  ", "because of x"]
        )
        guard case .agentAnswers(let answers) = body else {
            return XCTFail("expected agentAnswers, got \(body)")
        }
        XCTAssertEqual(answers.count, 3)
        XCTAssertEqual(answers[0].choice, .single("Reject"))
        XCTAssertNil(answers[0].text, "an empty text is dropped when a choice exists")
        XCTAssertEqual(answers[1].choice, .multiple(["a", "b"]))
        XCTAssertEqual(answers[2].choice, nil)
        XCTAssertEqual(answers[2].text, "because of x")
        // The JSON is an array of per-question objects in question order.
        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        let entries = object["answers"] as! [[String: Any]]
        XCTAssertEqual(entries[0]["choice"] as? String, "Reject")
        XCTAssertEqual(entries[1]["choice"] as? [String], ["a", "b"])
        XCTAssertEqual(entries[2]["text"] as? String, "because of x")
    }

    func testMultiQuestionUsesTheChangedFirstAnswerAndFinalMultiSelection() throws {
        let questions = [
            question(options: ["Keep", "Move"]),
            question(options: ["balance", "refund", "replay"], multiSelect: true),
            question(options: []),
        ]
        var firstSelection: Set<String> = ["Keep"]
        firstSelection = HumanRequestAnswer.selection(
            afterTapping: "Move", for: questions[0], current: firstSelection
        )
        var secondSelection: Set<String> = ["refund", "replay"]
        secondSelection = HumanRequestAnswer.selection(
            afterTapping: "replay", for: questions[1], current: secondSelection
        )
        secondSelection = HumanRequestAnswer.selection(
            afterTapping: "balance", for: questions[1], current: secondSelection
        )

        let body = HumanRequestAnswer.buildBody(
            questions: questions,
            selections: [firstSelection, secondSelection, []],
            texts: ["", "", "pause when totals differ"]
        )
        guard case .agentAnswers(let answers) = body else {
            return XCTFail("expected agentAnswers, got \(body)")
        }
        XCTAssertEqual(answers[0].choice, .single("Move"))
        XCTAssertEqual(answers[1].choice, .multiple(["balance", "refund"]))
        XCTAssertEqual(answers[2].text, "pause when totals differ")
    }

    func testQuestionSynthesisAndInitialEntriesStayAligned() {
        // A request without a questions array answers as one synthesized
        // question built from the request's own fields.
        let request = WaitingRequest(
            kind: "question", title: "Proceed?", description: "pick one",
            options: ["Yes", "No"], questions: nil, inputs: nil, phase: nil, requestID: nil
        )
        let synthesized = HumanRequestAnswer.questions(of: request)
        XCTAssertEqual(synthesized.count, 1)
        XCTAssertEqual(synthesized[0].question, "pick one")
        XCTAssertEqual(synthesized[0].options, ["Yes", "No"])
        // A carried questions array passes through in order.
        let carried = WaitingRequest(
            kind: "question", title: "t", description: "",
            options: [], questions: [question(options: ["a"]), question(options: ["b"])],
            inputs: nil, phase: nil, requestID: nil
        )
        XCTAssertEqual(HumanRequestAnswer.questions(of: carried).count, 2)
        // The sheet's initial entries line up per question from the start —
        // the Submit state and the rows index by question before onAppear.
        let entries = HumanRequestAnswer.initialEntries(for: HumanRequestAnswer.questions(of: carried))
        XCTAssertEqual(entries.selections.count, 2)
        XCTAssertEqual(entries.texts.count, 2)
        XCTAssertTrue(entries.selections.allSatisfy(\.isEmpty))
        XCTAssertTrue(entries.texts.allSatisfy(\.isEmpty))
    }

    func testDraftIsKeptForTheSameRequestAndResetForANewRequest() {
        let firstRequest = WaitingRequest(
            kind: "question", title: "Review", description: "",
            options: [], questions: [question(options: ["a"]), question(options: ["b"])],
            inputs: nil, phase: nil, requestID: "hr_1"
        )
        let questions = HumanRequestAnswer.questions(of: firstRequest)
        let firstKey = HumanRequestDraftKey(
            turnID: "tn_1", waitKind: "agent_question", request: firstRequest
        )
        var draft = HumanRequestDraft.prepared(
            key: firstKey, questions: questions, existing: nil
        )
        draft.currentQuestionIndex = 1
        draft.selections[0] = ["a"]
        draft.texts[1] = "kept text"

        let reopened = HumanRequestDraft.prepared(
            key: firstKey, questions: questions, existing: draft
        )
        XCTAssertEqual(reopened, draft)

        let secondRequest = WaitingRequest(
            kind: "question", title: "Review", description: "",
            options: [], questions: [question(options: ["a"]), question(options: ["b"])],
            inputs: nil, phase: nil, requestID: "hr_2"
        )
        let secondKey = HumanRequestDraftKey(
            turnID: "tn_1", waitKind: "agent_question", request: secondRequest
        )
        let reset = HumanRequestDraft.prepared(
            key: secondKey,
            questions: HumanRequestAnswer.questions(of: secondRequest),
            existing: draft
        )
        XCTAssertEqual(reset.currentQuestionIndex, 0)
        XCTAssertTrue(reset.selections.allSatisfy(\.isEmpty))
        XCTAssertTrue(reset.texts.allSatisfy(\.isEmpty))
    }

    func testDraftIsKeptWhenTheWaitingJobArrivesAfterTheTurn() {
        let request = WaitingRequest(
            kind: "question", title: "Review", description: "",
            options: ["Approve"], questions: nil, inputs: nil,
            phase: nil, requestID: "hr_1"
        )
        let questions = HumanRequestAnswer.questions(of: request)
        let fallbackKey = HumanRequestDraftKey(
            turnID: "tn_1", jobID: nil,
            waitKind: "agent_question", request: request
        )
        var draft = HumanRequestDraft.prepared(
            key: fallbackKey, questions: questions, existing: nil
        )
        draft.selections[0] = ["Approve"]
        draft.texts[0] = "keep this note"
        let jobKey = HumanRequestDraftKey(
            turnID: "tn_1", jobID: "jb_1",
            waitKind: "agent_question", request: request
        )

        let promoted = HumanRequestDraft.prepared(
            key: jobKey, questions: questions, existing: draft
        )

        XCTAssertEqual(promoted.key, jobKey)
        XCTAssertEqual(promoted.selections[0], ["Approve"])
        XCTAssertEqual(promoted.texts[0], "keep this note")
    }

    func testPermissionQuestionRequiresADeclaredOption() {
        let permission = question(options: ["Allow", "Deny"])

        XCTAssertFalse(HumanRequestAnswer.isQuestionComplete(
            question: permission,
            selection: [],
            text: "allow for this command",
            allowsTextOnly: false
        ))
        XCTAssertTrue(HumanRequestAnswer.isQuestionComplete(
            question: permission,
            selection: ["Allow"],
            text: "",
            allowsTextOnly: false
        ))
        XCTAssertTrue(HumanRequestAnswer.isQuestionComplete(
            question: permission,
            selection: [],
            text: "a custom answer",
            allowsTextOnly: true
        ))
    }

    func testJobIdentityChangesTheDraftKeyWithoutARequestID() {
        let first = WaitingRequest(
            kind: "question", title: "First", description: "Pick one",
            options: ["a"], questions: nil, inputs: nil, phase: nil, requestID: nil
        )
        let second = WaitingRequest(
            kind: "question", title: "Second", description: "Pick another",
            options: ["b"], questions: nil, inputs: nil, phase: nil, requestID: nil
        )

        XCTAssertNotEqual(
            HumanRequestDraftKey(
                turnID: "tn_1", jobID: "jb_1",
                waitKind: "agent_question", request: first
            ),
            HumanRequestDraftKey(
                turnID: "tn_1", jobID: "jb_2",
                waitKind: "agent_question", request: second
            )
        )
    }

    func testRepeatedRequestUpdateKeepsTheSameDraftKey() {
        let first = WaitingRequest(
            kind: "question", title: "First title", description: "Pick one",
            options: ["a"], questions: nil, inputs: nil, phase: nil, requestID: "hr_1"
        )
        let updated = WaitingRequest(
            kind: "question", title: "Updated title", description: "Pick one now",
            options: ["a", "b"], questions: nil, inputs: nil, phase: nil, requestID: "hr_1"
        )

        XCTAssertEqual(
            HumanRequestDraftKey(
                turnID: "tn_1", jobID: "jb_1",
                waitKind: "agent_question", request: first
            ),
            HumanRequestDraftKey(
                turnID: "tn_1", jobID: "jb_1",
                waitKind: "agent_question", request: updated
            )
        )
    }

    func testDeclaredFallbackKeysUseContentWhenRequestIDsAreEmpty() {
        let first = WaitingRequest(
            kind: "input", title: "First", description: "",
            options: [], questions: nil, inputs: nil,
            phase: "input", requestID: ""
        )
        let second = WaitingRequest(
            kind: "input", title: "Second", description: "",
            options: [], questions: nil, inputs: nil,
            phase: "input", requestID: ""
        )
        let firstFallback = HumanRequestDraftKey(
            turnID: "tn_1", jobID: nil,
            waitKind: "declared", request: first
        )
        let secondFallback = HumanRequestDraftKey(
            turnID: "tn_1", jobID: nil,
            waitKind: "declared", request: second
        )
        let firstJob = HumanRequestDraftKey(
            turnID: "tn_1", jobID: "jb_1",
            waitKind: "declared", request: first
        )
        let updatedSameJob = HumanRequestDraftKey(
            turnID: "tn_1", jobID: "jb_1",
            waitKind: "declared", request: second
        )

        XCTAssertNotEqual(firstFallback, secondFallback)
        XCTAssertTrue(firstFallback.canPromote(to: firstJob))
        XCTAssertEqual(firstJob, updatedSameJob)
    }

    func testDeclaredVerdictPhaseAndRequestBody() throws {
        let verdict = WaitingRequest(
            kind: "verdict", title: "Choose", description: "",
            options: ["Approve", "Revise"], questions: nil, inputs: nil,
            phase: "choice", requestID: nil
        )
        let textPhase = WaitingRequest(
            kind: "input", title: "Explain", description: "",
            options: ["Approve", "Revise"], questions: nil, inputs: nil,
            phase: "input", requestID: nil
        )

        XCTAssertTrue(verdict.isVerdictPhase)
        XCTAssertFalse(textPhase.isVerdictPhase)

        let json = try JSONEncoder().encode(PublishModels.HumanInputBody.verdict("Revise"))
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        XCTAssertEqual(object.count, 1)
        XCTAssertEqual(object["verdict"] as? String, "Revise")
        XCTAssertNil(object["text"])

        let textJSON = try JSONEncoder().encode(PublishModels.HumanInputBody.text("Explain"))
        let textObject = try JSONSerialization.jsonObject(with: textJSON) as! [String: Any]
        XCTAssertEqual(textObject.count, 1)
        XCTAssertEqual(textObject["text"] as? String, "Explain")
        XCTAssertNil(textObject["verdict"])
    }
}
