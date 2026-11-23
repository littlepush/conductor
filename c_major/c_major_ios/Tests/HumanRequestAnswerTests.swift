import XCTest
@testable import c_major_ios

/// The agent answer body builder (api.md §4.2f): single choice with an
/// optional supplement, free text for option-less questions, the array
/// shape for historical `multiSelect` questions (the client keeps the
/// single-choice UI, design §4.2), and the per-question `answers` array.
final class HumanRequestAnswerTests: XCTestCase {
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

    func testHistoricalMultiSelectQuestionKeepsTheArrayWireShape() throws {
        // The UI offers one pick; the wire form stays the protocol's array
        // for this question kind.
        let body = HumanRequestAnswer.buildBody(
            questions: [question(options: ["a", "b"], multiSelect: true)],
            selections: [["b"]],
            texts: [""]
        )
        guard case .agentChoice(let choice, let text) = body else {
            return XCTFail("expected agentChoice, got \(body)")
        }
        XCTAssertEqual(choice, .multiple(["b"]))
        XCTAssertNil(text, "an empty supplement is not sent")
        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        XCTAssertEqual(object["choice"] as? [String], ["b"])
    }

    func testMultiQuestionBuildsTheAnswersArrayInOrder() throws {
        let questions = [
            question(options: ["Approve", "Reject"]),
            question(options: ["a", "b"], multiSelect: true),
            question(options: []),
        ]
        let body = HumanRequestAnswer.buildBody(
            questions: questions,
            selections: [["Reject"], ["a"], []],
            texts: ["", "  ", "because of x"]
        )
        guard case .agentAnswers(let answers) = body else {
            return XCTFail("expected agentAnswers, got \(body)")
        }
        XCTAssertEqual(answers.count, 3)
        XCTAssertEqual(answers[0].choice, .single("Reject"))
        XCTAssertNil(answers[0].text, "an empty text is dropped when a choice exists")
        XCTAssertEqual(answers[1].choice, .multiple(["a"]))
        XCTAssertEqual(answers[2].choice, nil)
        XCTAssertEqual(answers[2].text, "because of x")
        // The JSON is an array of per-question objects in question order.
        let json = try JSONEncoder().encode(body)
        let object = try JSONSerialization.jsonObject(with: json) as! [String: Any]
        let entries = object["answers"] as! [[String: Any]]
        XCTAssertEqual(entries[0]["choice"] as? String, "Reject")
        XCTAssertEqual(entries[1]["choice"] as? [String], ["a"])
        XCTAssertEqual(entries[2]["text"] as? String, "because of x")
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
}
