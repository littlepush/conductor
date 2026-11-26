import XCTest
@testable import c_major_ios

/// The template editor model (web S3.3 in native form): the document
/// survives validation failures and save failures untouched (design §6
/// Phase 4), the 409 `template_changed` path flags the external change, and
/// the body helpers keep the structured edits consistent.
@MainActor
final class TemplateEditorModelTests: XCTestCase {
    private var manager: ConnectionManager!

    override func setUpWithError() throws {
        MockURLProtocol.reset()
        let store = ConnectionStore(directory: scratch("tmpl-store"))
        let server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        _ = try store.add(server)
        manager = ConnectionManager(store: store, credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)"))
    }

    override func tearDownWithError() throws {
        MockURLProtocol.reset()
    }

    private func scratch(_ prefix: String) -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("\(prefix)-\(UUID().uuidString)", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    private func makeRecord() -> TemplateRecord {
        TemplateRecord(
            name: "demo",
            body: .object([
                "name": .string("demo"),
                "entry": .string("prepare"),
                "steps": .object([
                    "prepare": .object([
                        "type": .string("agent"),
                        "provider": .string("codex"),
                        "config": .string("Prepare."),
                        "routing": .array([.object(["when": .bool(true), "to": .string("end")])]),
                    ]),
                ]),
            ]),
            createdAt: "t1",
            updatedAt: "t2",
            warnings: [],
            canvas: .object(["version": .number(3)])
        )
    }

    private func makeModel(record: TemplateRecord? = nil) -> TemplateEditorModel {
        if let record {
            return TemplateEditorModel(
                manager: manager!, record: record,
                session: MockURLProtocol.makeSession()
            )
        }
        return TemplateEditorModel(
            manager: manager!, newNamed: "fresh",
            session: MockURLProtocol.makeSession()
        )
    }

    func testNewTemplateStartsWithOneAgentStep() {
        let model = makeModel()
        XCTAssertEqual(model.draftName, "fresh")
        XCTAssertEqual(model.steps.count, 1)
        XCTAssertEqual(model.entryStep, "start")
        XCTAssertEqual(model.stepField("start", "type"), "agent")
        XCTAssertTrue(model.isDirty, "a new template has nothing saved yet, so it counts as unsaved work")
    }

    func testLoadedTemplateIsCleanThenDirtyAfterEdits() {
        let model = makeModel(record: makeRecord())
        XCTAssertFalse(model.isDirty)
        model.draftName = "renamed"
        XCTAssertTrue(model.isDirty)

        let model2 = makeModel(record: makeRecord())
        model2.setStepField("prepare", "config", to: .string("Changed."))
        XCTAssertTrue(model2.isDirty)
    }

    func testValidationFailureKeepsTheDocument() async {
        let model = makeModel(record: makeRecord())
        let bodyBefore = model.body
        let nameBefore = model.draftName
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/validate",
            status: 200,
            body: #"{"errors": ["entry must reference a declared step"], "warnings": ["w1"], "issues": []}"#
        )
        await model.validate()
        XCTAssertEqual(model.validation?.errors.count, 1)
        XCTAssertEqual(model.body, bodyBefore, "validation never edits the document")
        XCTAssertEqual(model.draftName, nameBefore)
    }

    func testSaveFailureKeepsTheDocumentAndReports() async {
        let model = makeModel(record: makeRecord())
        let bodyBefore = model.body
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 400, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
            return (response, Data(#"{"error": {"code": "template_invalid", "message": "provider is empty"}}"#.utf8))
        }
        let saved = await model.save()
        XCTAssertFalse(saved)
        XCTAssertEqual(model.body, bodyBefore, "a failed save keeps every field")
        XCTAssertEqual(model.saveFailure, "provider is empty (template_invalid)")
        XCTAssertFalse(model.changedExternally)
    }

    func testTemplateChangedFlagsExternalChange() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 409, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
            return (response, Data(#"{"error": {"code": "template_changed", "message": "changed elsewhere"}}"#.utf8))
        }
        let saved = await model.save()
        XCTAssertFalse(saved)
        XCTAssertTrue(model.changedExternally)
        XCTAssertNotNil(model.saveFailure)
    }

    func testSuccessfulSaveClearsFailureState() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "committed": true, "warnings": []}"#
        )
        let saved = await model.save()
        XCTAssertTrue(saved)
        XCTAssertNil(model.saveFailure)
        XCTAssertFalse(model.changedExternally)
    }

    func testCreateSaveRequestOmitsOriginalSnapshot() async throws {
        // A new template sends no original_name and no original (api.md
        // §11.1: both are null on create) — sending the starter snapshot
        // would make the server treat the create as an update.
        let model = makeModel()
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "fresh", "committed": true, "warnings": []}"#
        )
        let saved = await model.save()
        XCTAssertTrue(saved)
        let request = MockURLProtocol.recordedRequests.first
        XCTAssertEqual(request?.url?.path, "/api/templates/save")
        let sent = try recordedBody(request)
        XCTAssertNil(sent["original_name"], "create sends no original_name")
        XCTAssertNil(sent["original"], "create sends no original snapshot")
        // The template body rides under the `body` key.
        let sentBody = sent["body"] as? [String: Any]
        XCTAssertEqual(sentBody?["name"] as? String, "fresh")
    }

    func testUpdateSaveRequestCarriesTheSnapshotAndResetsDirty() async throws {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "committed": true, "warnings": []}"#
        )
        model.draftName = "demo-renamed"
        let saved = await model.save()
        XCTAssertTrue(saved)

        let sent = try recordedBody(MockURLProtocol.recordedRequests.first)
        XCTAssertEqual(sent["original_name"] as? String, "demo", "update sends the opened name")
        XCTAssertNotNil(sent["original"], "update sends the opened snapshot")

        // After a successful save the saved state is the new baseline: the
        // dirty flag resets and a second save compares against it.
        XCTAssertFalse(model.isDirty)
        XCTAssertTrue(model.isPersisted)
        MockURLProtocol.recordedRequests.removeAll()
        let savedAgain = await model.save()
        XCTAssertTrue(savedAgain)
        let second = try recordedBody(MockURLProtocol.recordedRequests.first)
        XCTAssertEqual(second["original_name"] as? String, "demo-renamed")
    }

    private func recordedBody(_ request: URLRequest?) throws -> [String: Any] {
        let data = MockURLProtocol.body(of: request ?? URLRequest(url: URL(string: "http://x")!))
        guard !data.isEmpty else { return [:] }
        return try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
    }

    // MARK: - Body helpers

    func testStepAddAndRemove() {
        let model = makeModel(record: makeRecord())
        model.addStep()
        XCTAssertEqual(model.steps.count, 2)
        let added = model.steps.map { $0.id }.filter { $0 != "prepare" }.first
        XCTAssertEqual(added, "step", "the first added step is named step")

        model.removeStep("prepare")
        XCTAssertEqual(model.steps.count, 1)
        XCTAssertNil(model.step("prepare"))
    }

    func testRoutingRuleEdits() {
        let model = makeModel(record: makeRecord())
        XCTAssertEqual(model.routingRules("prepare").count, 1)

        var rules = model.routingRules("prepare")
        rules.append(.object(["when": .string("otherwise"), "to": .string("end")]))
        model.setRoutingRules("prepare", rules: rules)
        XCTAssertEqual(model.routingRules("prepare").count, 2)

        model.setRoutingRules("prepare", rules: [])
        XCTAssertNil(model.step("prepare")?.objectValue?["routing"], "an empty routing table is removed from the wire body")
    }

    func testExtraInputTitlesFollowTheirKeys() {
        let model = makeModel(record: makeRecord())
        model.setExtraInputs("prepare", inputs: ["a.step_response", "b.step_response"])
        model.setExtraInputTitle("prepare", key: "a.step_response", title: "Plan A")
        XCTAssertEqual(model.extraInputTitle("prepare", key: "a.step_response"), "Plan A")

        // Removing a key removes its title with it (the wire rule: the key
        // must appear in extra_inputs).
        model.setExtraInputs("prepare", inputs: ["b.step_response"])
        XCTAssertEqual(model.extraInputTitle("prepare", key: "a.step_response"), "")
        XCTAssertEqual(model.extraInputTitle("prepare", key: "b.step_response"), "")
    }

    func testNumberFieldsIgnoreNonNumericText() {
        let model = makeModel(record: makeRecord())
        model.setTemplateNumber("timeout_seconds", fromText: "120")
        XCTAssertEqual(model.templateNumber("timeout_seconds"), 120)

        model.setTemplateNumber("timeout_seconds", fromText: "abc")
        XCTAssertEqual(model.templateNumber("timeout_seconds"), 120, "a non-numeric edit keeps the previous value")

        model.setTemplateNumber("timeout_seconds", fromText: "")
        XCTAssertNil(model.templateNumber("timeout_seconds"), "an empty edit clears the field")
    }

    func testParseJSONRejectsGarbageAndAcceptsObjects() {
        XCTAssertNil(TemplateEditorModel.parseJSON("{not json"))
        XCTAssertEqual(
            TemplateEditorModel.parseJSON(#"{"a": 1}"#)?.objectValue?["a"]?.intValue,
            1
        )
        XCTAssertTrue(TemplateEditorModel.prettyText(.object(["b": .string("x")])).contains("\"b\""))
    }

    func testDeleteTemplateSendsOriginalSnapshot() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/delete", status: 200, body: #"{"deleted": "demo"}"#
        )
        let deleted = await model.deleteTemplate()
        XCTAssertTrue(deleted)
        let request = MockURLProtocol.recordedRequests.first
        XCTAssertEqual(request?.url?.path, "/api/templates/delete")
        let body = (try? JSONSerialization.jsonObject(
            with: MockURLProtocol.body(of: request ?? URLRequest(url: URL(string: "http://x")!))
        )) as? [String: Any]
        XCTAssertEqual(body?["name"] as? String, "demo")
        XCTAssertNotNil(body?["original"])
    }

    // MARK: - Conflict semantics (design §4.3)

    /// A timeout leaves the outcome unknown: an unchanged retry reuses the
    /// same request id and body, so the server treats it as the same write.
    func testTimeoutRetryReusesTheSameRequestID() async throws {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { _ in
            throw URLError(.timedOut)
        }
        let first = await model.save()
        XCTAssertFalse(first)
        let second = await model.save()
        XCTAssertFalse(second)

        let requests = MockURLProtocol.recordedRequests
        XCTAssertEqual(requests.count, 2)
        let firstBody = try recordedBody(requests[0])
        let secondBody = try recordedBody(requests[1])
        XCTAssertEqual(
            firstBody["request_id"] as? String, secondBody["request_id"] as? String,
            "an unchanged retry carries the same request id"
        )
        // The bodies are untyped dictionaries, so equality goes through a
        // canonical serialization: identical content, identical bytes.
        let firstData = try JSONSerialization.data(withJSONObject: firstBody["body"] ?? [:], options: [.sortedKeys])
        let secondData = try JSONSerialization.data(withJSONObject: secondBody["body"] ?? [:], options: [.sortedKeys])
        XCTAssertEqual(firstData, secondData, "an unchanged retry carries the same body")
    }

    /// An edit between the failed attempt and the retry generates a new
    /// request id: the retried id is only safe for identical content.
    func testEditAfterFailureGeneratesANewRequestID() async throws {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { _ in
            throw URLError(.timedOut)
        }
        _ = await model.save()
        model.setTemplateField("timeout_seconds", to: .number(60))
        _ = await model.save()

        let requests = MockURLProtocol.recordedRequests
        XCTAssertEqual(requests.count, 2)
        let firstBody = try recordedBody(requests[0])
        let secondBody = try recordedBody(requests[1])
        XCTAssertNotEqual(
            firstBody["request_id"] as? String, secondBody["request_id"] as? String,
            "edited content must not reuse the failed request's id"
        )
    }

    func testRequestIDConflictShowsFailureAndWaits() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 409, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
            return (response, Data(#"{"error": {"code": "request_id_conflict", "message": "id used with other content"}}"#.utf8))
        }
        let saved = await model.save()
        XCTAssertFalse(saved)
        XCTAssertNotNil(model.saveFailure)
        XCTAssertFalse(model.changedExternally, "a request id conflict is not an external content change")
    }

    func testTemplateInUseSurfacesTheReferences() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 409, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
            let body = #"{"error": {"code": "template_in_use", "message": "template is referenced"}, "details": {"references": [{"template": "parent", "step_id": "call", "path": "steps.call.template_ref"}]}}"#
            return (response, Data(body.utf8))
        }
        let deleted = await model.deleteTemplate()
        XCTAssertFalse(deleted)
        XCTAssertEqual(model.inUseReferences, ["parent · step call"])
        XCTAssertFalse(model.deleteSucceeded)
    }

    func testDeleteTemplateChangedFlagsExternalChange() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(url: request.url!, statusCode: 409, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
            return (response, Data(#"{"error": {"code": "template_changed", "message": "moved on the server"}}"#.utf8))
        }
        let deleted = await model.deleteTemplate()
        XCTAssertFalse(deleted)
        XCTAssertTrue(model.changedExternally)
    }

    /// The server's returned content becomes the new baseline after a
    /// successful save (design §4.3): the model adopts the response's body
    /// and canvas, not its own request copy.
    func testSuccessfulSaveAdoptsTheServerContent() async {
        let model = makeModel(record: makeRecord())
        // The server echoes a body that differs from the request in a way
        // the client did not send (another actor merged a change into the
        // same write window, or normalization happened server-side).
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "committed": true, "current": true, "warnings": [], "body": {"name": "demo", "entry": "prepare", "steps": {"prepare": {"type": "agent", "provider": "codex", "config": "Server normalized text.", "routing": [{"when": true, "to": "end"}]}}}, "canvas": {"version": 3}}"#
        )
        let saved = await model.save()
        XCTAssertTrue(saved)
        XCTAssertEqual(
            model.stepField("prepare", "config"),
            "Server normalized text.",
            "the page shows the server's returned content"
        )
        XCTAssertFalse(model.isDirty, "the server content is the new clean baseline")
        // A follow-up save compares against the adopted snapshot.
        MockURLProtocol.recordedRequests.removeAll()
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "committed": true, "current": true, "warnings": []}"#
        )
        let savedAgain = await model.save()
        XCTAssertTrue(savedAgain)
        let sent = try? recordedBody(MockURLProtocol.recordedRequests.first)
        let original = sent?["original"] as? [String: Any]
        let originalBody = original?["body"] as? [String: Any]
        let steps = originalBody?["steps"] as? [String: Any]
        let prepare = steps?["prepare"] as? [String: Any]
        XCTAssertEqual(
            prepare?["config"] as? String, "Server normalized text.",
            "the follow-up save's snapshot is the adopted server content"
        )
    }

    /// A replay whose template was renamed or deleted afterwards
    /// (`current: false`) echoes the request body; adopting it keeps the
    /// editor consistent and the list refresh (after close) shows the move.
    func testReplayWithCurrentFalseKeepsAConsistentBaseline() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "committed": true, "replayed": true, "current": false, "warnings": [], "body": {"name": "demo", "entry": "prepare", "steps": {"prepare": {"type": "agent", "provider": "codex", "config": "Prepare.", "routing": [{"when": true, "to": "end"}]}}}, "canvas": null}"#
        )
        let saved = await model.save()
        XCTAssertTrue(saved)
        XCTAssertTrue(model.isPersisted)
        XCTAssertFalse(model.isDirty)
        XCTAssertEqual(model.originalName, "demo")
    }

    /// The rule's `continue` flag reads from the wire boolean; a string
    /// "true" from an older editor reads as set, an absent flag reads off.
    func testRuleContinueReadsBoolAndString() {
        func rule(_ continueValue: JSONValue?) -> JSONValue {
            var map: [String: JSONValue] = ["when": .bool(true), "to": .string("end")]
            if let continueValue {
                map["continue"] = continueValue
            }
            return .object(map)
        }
        XCTAssertFalse(RuleRow.continueEnabled(rule(nil)))
        XCTAssertTrue(RuleRow.continueEnabled(rule(.bool(true))))
        XCTAssertFalse(RuleRow.continueEnabled(rule(.bool(false))))
        XCTAssertTrue(RuleRow.continueEnabled(rule(.string("true"))), "a saved string flag must not display as off")
        XCTAssertFalse(RuleRow.continueEnabled(rule(.string("false"))))
        XCTAssertFalse(RuleRow.continueEnabled(nil))
    }

    // MARK: - Pending editor text (review round 3)

    /// A save flushes valid-but-unapplied editor text into the document,
    /// so the server receives what the user typed even without Apply.
    func testSaveFlushesUnappliedValidEditorText() async throws {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "committed": true, "current": true, "warnings": []}"#
        )
        // Note: the response carries no template content, so the save
        // keeps the local write as the baseline; the sent body is what
        // this test pins.
        model.setPendingEditorText(
            "outputs-prepare",
            #"[{"name": "out", "format": {"type": "string"}, "consume": "once"}]"#
        )
        XCTAssertNil(model.step("prepare")?.objectValue?["outputs"], "outputs commits on flush, not while typing")
        let saved = await model.save()
        XCTAssertTrue(saved)
        XCTAssertEqual(
            model.step("prepare")?.objectValue?["outputs"]?.arrayValue?.count, 1,
            "the flush reached the document before the save"
        )
        XCTAssertNil(model.pendingEditorText(for: "outputs-prepare"), "committed text leaves the store")
        let sent = try recordedBody(MockURLProtocol.recordedRequests.first)
        let sentBody = sent["body"] as? [String: Any]
        let steps = sentBody?["steps"] as? [String: Any]
        let prepare = steps?["prepare"] as? [String: Any]
        XCTAssertNotNil(prepare?["outputs"], "the sent body carries the flushed outputs")
    }

    /// Unwritable editor text blocks the save, keeps its guard and stays
    /// stored — switching tabs or steps never silently drops it.
    func testInvalidPendingTextBlocksSaveAndSurvives() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { _ in
            XCTFail("the save must be refused before any request")
            let response = HTTPURLResponse(url: URL(string: "http://x")!, statusCode: 500, httpVersion: nil, headerFields: [:])!
            return (response, Data())
        }
        model.setPendingEditorText("raw-prepare", "{not json")
        XCTAssertTrue(model.invalidPendingEditors.contains("raw-prepare"))
        let saved = await model.save()
        XCTAssertFalse(saved)
        XCTAssertNotNil(model.saveFailure)
        XCTAssertEqual(model.pendingEditorText(for: "raw-prepare"), "{not json", "the draft survives the refused save")
        XCTAssertTrue(model.invalidPendingEditors.contains("raw-prepare"))
    }

    /// A rule condition commits as it is typed through the same store.
    func testRuleConditionLiveCommitThroughTheStore() {
        let model = makeModel(record: makeRecord())
        model.setPendingEditorText("rule-prepare-0", #"["review_verdict = revise"]"#)
        XCTAssertEqual(
            model.routingRules("prepare").first?.objectValue?["when"]?.arrayValue?.count, 1,
            "a writable condition reaches the rule immediately"
        )
        XCTAssertNil(model.pendingEditorText(for: "rule-prepare-0"))
        XCTAssertTrue(model.invalidPendingEditors.isEmpty)

        // An unwritable condition stays stored and flagged.
        model.setPendingEditorText("rule-prepare-0", "{oops")
        XCTAssertEqual(model.pendingEditorText(for: "rule-prepare-0"), "{oops")
        XCTAssertTrue(model.invalidPendingEditors.contains("rule-prepare-0"))
    }

    /// Deleting a rule moves its neighbors' pending drafts with them, so a
    /// draft never lands on a shifted rule.
    func testDeleteRoutingRuleShiftsPendingDrafts() {
        let model = makeModel(record: makeRecord())
        var rules = model.routingRules("prepare")
        rules.append(.object(["when": .bool(true), "to": .string("end")]))
        model.setRoutingRules("prepare", rules: rules)
        model.setPendingEditorText("rule-prepare-1", "{draft for rule 2")

        model.deleteRoutingRule(stepID: "prepare", index: 0)
        XCTAssertEqual(model.routingRules("prepare").count, 1)
        XCTAssertNil(model.pendingEditorText(for: "rule-prepare-1"))
        XCTAssertEqual(
            model.pendingEditorText(for: "rule-prepare-0"), "{draft for rule 2",
            "the draft follows its rule to the shifted index"
        )
    }

    /// A numeric field's unparsable text blocks the save and the close
    /// guard until fixed, and the draft survives (it lives in the model's
    /// pending store like the JSON editors' text).
    func testInvalidNumberFieldBlocksSaveAndSurvives() async {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { _ in
            XCTFail("the save must be refused before any request")
            let response = HTTPURLResponse(url: URL(string: "http://x")!, statusCode: 500, httpVersion: nil, headerFields: [:])!
            return (response, Data())
        }
        model.setPendingEditorText("num-template-timeout_seconds", "abc")
        XCTAssertEqual(model.pendingEditorText(for: "num-template-timeout_seconds"), "abc", "the draft survives in the store")
        XCTAssertTrue(model.invalidPendingEditors.contains("num-template-timeout_seconds"))
        let saved = await model.save()
        XCTAssertFalse(saved)
        XCTAssertNotNil(model.saveFailure)

        // Fixing the field commits immediately and releases the guard.
        model.setPendingEditorText("num-template-timeout_seconds", "120")
        XCTAssertNil(model.pendingEditorText(for: "num-template-timeout_seconds"))
        XCTAssertEqual(model.templateNumber("timeout_seconds"), 120)
        XCTAssertTrue(model.invalidPendingEditors.isEmpty)
        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/templates/save",
            status: 200,
            body: #"{"name": "demo", "committed": true, "current": true, "warnings": []}"#
        )
        let savedAgain = await model.save()
        XCTAssertTrue(savedAgain)
        XCTAssertNil(model.saveFailure)
    }

    /// Editing a JSON editor must not release a numeric field's guard:
    /// the pending-invalid set is derived from the whole store, not
    /// replaced per editor (review: the guard leaked on every JSON write).
    func testJSONEditKeepsTheNumberGuard() {
        let model = makeModel(record: makeRecord())
        model.setPendingEditorText("num-template-timeout_seconds", "abc")
        XCTAssertTrue(model.invalidPendingEditors.contains("num-template-timeout_seconds"))
        // An unwritable JSON draft is flagged; a JSON write must not drop
        // the number flag.
        model.setPendingEditorText("outputs-prepare", "{oops")
        XCTAssertTrue(model.invalidPendingEditors.contains("outputs-prepare"))
        XCTAssertTrue(
            model.invalidPendingEditors.contains("num-template-timeout_seconds"),
            "the outputs write refreshes the set without dropping the number flag"
        )
        // And the reverse: a number write does not drop the JSON flag.
        model.setPendingEditorText("num-template-max_parallel", "not-a-number")
        XCTAssertTrue(model.invalidPendingEditors.contains("outputs-prepare"))
        XCTAssertTrue(model.invalidPendingEditors.contains("num-template-max_parallel"))
    }

    /// The flush folds the same step's pending outputs draft into the
    /// whole-step snapshot, so both edits reach the document (review: the
    /// raw snapshot must not overwrite the outputs edit).
    func testFlushMergesOutputsIntoTheRawSnapshot() {
        let model = makeModel(record: makeRecord())
        // The raw snapshot was read before the outputs edit: it carries
        // the original config and no outputs.
        model.setPendingEditorText(
            "raw-prepare",
            #"{"type": "agent", "provider": "codex", "config": "Prepare.", "routing": [{"when": true, "to": "end"}]}"#
        )
        model.setPendingEditorText(
            "outputs-prepare",
            #"[{"name": "out", "format": {"type": "string"}, "consume": "once"}]"#
        )
        model.flushPendingEditors()
        let step = model.step("prepare")
        XCTAssertEqual(step?.objectValue?["outputs"]?.arrayValue?.count, 1, "the outputs draft survives the snapshot write")
        XCTAssertEqual(step?.objectValue?["config"]?.stringValue, "Prepare.", "the snapshot's other fields land")
        XCTAssertNil(model.pendingEditorText(for: "outputs-prepare"))
        XCTAssertNil(model.pendingEditorText(for: "raw-prepare"))
        XCTAssertTrue(model.invalidPendingEditors.isEmpty)
    }

    /// A structured write folds into a pending whole-step draft instead of
    /// dropping it: the draft keeps its other unapplied edits and gains the
    /// newer structured change (review: no local edit is lost on either
    /// side).
    func testStructuredWriteFoldsIntoTheRawDraft() {
        let model = makeModel(record: makeRecord())
        // The draft carries an unapplied provider edit.
        model.setPendingEditorText(
            "raw-prepare",
            #"{"type": "agent", "provider": "opencode", "config": "Old text.", "routing": [{"when": true, "to": "end"}]}"#
        )
        // A structured write changes the config through the Basic tab.
        model.setStepField("prepare", "config", to: .string("Newer structured text."))

        // The document has the structured change.
        XCTAssertEqual(model.stepField("prepare", "config"), "Newer structured text.")
        // The draft folded the change in and kept its own edit.
        let draft = model.pendingEditorText(for: "raw-prepare")
        let draftMap = draft.flatMap { TemplateEditorModel.parseJSON($0) }?.objectValue
        XCTAssertEqual(
            draftMap?["config"]?.stringValue, "Newer structured text.",
            "the structured change reached the draft"
        )
        XCTAssertEqual(
            draftMap?["provider"]?.stringValue, "opencode",
            "the draft's own unapplied edit survives"
        )
    }

    /// Add output extends a pending outputs draft instead of the document,
    /// so the typed-but-unapplied list cannot swallow the new entry at the
    /// next flush (review: the add must stay visible and reach the save).
    func testAppendOutputExtendsThePendingDraft() {
        let model = makeModel(record: makeRecord())
        model.setPendingEditorText(
            "outputs-prepare",
            #"[{"name": "out", "format": {"type": "string"}, "consume": "once"}]"#
        )
        model.appendGeneratedOutput(stepID: "prepare")

        // The pending draft gained the entry; the document is untouched.
        let draft = model.pendingEditorText(for: "outputs-prepare")
        let entries = draft.flatMap { TemplateEditorModel.parseJSON($0) }?.arrayValue
        XCTAssertEqual(entries?.count, 2)
        XCTAssertEqual(entries?.last?.objectValue?["name"]?.stringValue, "output2")
        XCTAssertNil(model.step("prepare")?.objectValue?["outputs"], "the document keeps the pending draft's shape until flush")

        // The flush lands both entries.
        model.flushPendingEditors()
        XCTAssertEqual(model.step("prepare")?.objectValue?["outputs"]?.arrayValue?.count, 2)
    }

    /// A raw draft that sat unparsable while structured edits happened
    /// merges against its capture base at flush: fields the fixed text
    /// left unchanged take the document's newer values, so the fix does
    /// not wipe the edits made in between (review round 6).
    func testFixedRawDraftMergesStructuredChanges() {
        let model = makeModel(record: makeRecord())
        // The draft starts unparsable; the base (the step as it was) is
        // captured on this first write.
        model.setPendingEditorText("raw-prepare", "{oops")
        // Structured edits land in the document while the draft cannot
        // merge them in.
        model.setStepField("prepare", "config", to: .string("Structured during invalid."))
        model.setStepField("prepare", "workdir", to: .string("~/projects/conductor"))
        // The author fixes the JSON without re-typing those changes.
        model.setPendingEditorText(
            "raw-prepare",
            #"{"type": "agent", "provider": "codex", "config": "Prepare.", "routing": [{"when": true, "to": "end"}]}"#
        )
        model.flushPendingEditors()

        let step = model.step("prepare")
        XCTAssertEqual(
            step?.objectValue?["config"]?.stringValue, "Structured during invalid.",
            "the field unchanged in the draft takes the document's structured change"
        )
        XCTAssertEqual(
            step?.objectValue?["workdir"]?.stringValue, "~/projects/conductor",
            "a field only the document gained survives the fixed draft"
        )
        XCTAssertEqual(
            step?.objectValue?["provider"]?.stringValue, "codex",
            "the fixed draft's own content lands"
        )
        XCTAssertNil(model.pendingEditorText(for: "raw-prepare"))
        XCTAssertTrue(model.invalidPendingEditors.isEmpty)
    }

    /// An outputs draft that sat unparsable while Add output appended to
    /// the document keeps the appended entry when the author fixes the
    /// text and saves (review round 6).
    func testFixedOutputsDraftKeepsTheAppendedEntry() {
        let model = makeModel(record: makeRecord())
        model.setPendingEditorText("outputs-prepare", "{oops")
        model.appendGeneratedOutput(stepID: "prepare")
        XCTAssertEqual(
            model.step("prepare")?.objectValue?["outputs"]?.arrayValue?.count, 1,
            "the append lands in the document"
        )
        // The author fixes the draft to a one-entry list.
        model.setPendingEditorText("outputs-prepare", #"[{"name": "out"}]"#)
        model.flushPendingEditors()

        let entries = model.step("prepare")?.objectValue?["outputs"]?.arrayValue
        XCTAssertEqual(entries?.count, 2, "the fixed draft plus the appended entry both land")
        XCTAssertEqual(entries?.first?.objectValue?["name"]?.stringValue, "out")
        XCTAssertEqual(entries?.last?.objectValue?["name"]?.stringValue, "output1")
    }

    /// An outputs draft fixed back to its capture content takes the
    /// document's list wholesale: fixing syntax without changing content
    /// must not drop the entries the document gained.
    func testUnchangedOutputsDraftTakesTheDocumentList() {
        let model = makeModel(record: makeRecord())
        model.setPendingEditorText("outputs-prepare", "{oops")
        model.appendGeneratedOutput(stepID: "prepare")
        // The fix reproduces the captured (empty) list exactly.
        model.setPendingEditorText("outputs-prepare", "[]")
        model.flushPendingEditors()
        XCTAssertEqual(
            model.step("prepare")?.objectValue?["outputs"]?.arrayValue?.count, 1,
            "the document's appended entry survives the unchanged-content fix"
        )
    }

    /// When the same step carries a whole-step draft AND an outputs draft,
    /// the raw-first flush folds the outputs draft through its list merge:
    /// an entry appended to the document while the outputs draft sat
    /// unparsable survives (review round 7).
    func testRawFlushFoldsTheOutputsDraftThroughItsMerge() {
        let model = makeModel(record: makeRecord())
        model.setPendingEditorText(
            "raw-prepare",
            #"{"type": "agent", "provider": "codex", "config": "Prepare.", "routing": [{"when": true, "to": "end"}]}"#
        )
        model.setPendingEditorText("outputs-prepare", "{oops")
        // Add output while the outputs draft is unparsable: it appends to
        // the document.
        model.appendGeneratedOutput(stepID: "prepare")
        XCTAssertEqual(
            model.step("prepare")?.objectValue?["outputs"]?.arrayValue?.count, 1,
            "the append lands in the document"
        )
        // The author fixes the outputs draft without re-typing the
        // appended entry.
        model.setPendingEditorText("outputs-prepare", #"[{"name": "out"}]"#)
        model.flushPendingEditors()

        let entries = model.step("prepare")?.objectValue?["outputs"]?.arrayValue
        XCTAssertEqual(entries?.count, 2, "the appended entry survives the raw-first flush")
        XCTAssertEqual(entries?.first?.objectValue?["name"]?.stringValue, "out")
        XCTAssertEqual(entries?.last?.objectValue?["name"]?.stringValue, "output1")
        XCTAssertNil(model.pendingEditorText(for: "raw-prepare"))
        XCTAssertNil(model.pendingEditorText(for: "outputs-prepare"))
        XCTAssertTrue(model.invalidPendingEditors.isEmpty)
    }

    /// Without a pending draft, Add output writes the document directly.
    func testAppendOutputWritesTheDocumentWithoutPending() {
        let model = makeModel(record: makeRecord())
        model.appendGeneratedOutput(stepID: "prepare")
        XCTAssertEqual(model.step("prepare")?.objectValue?["outputs"]?.arrayValue?.count, 1)
        XCTAssertEqual(
            model.step("prepare")?.objectValue?["outputs"]?.arrayValue?.first?.objectValue?["name"]?.stringValue,
            "output1"
        )
        XCTAssertNil(model.pendingEditorText(for: "outputs-prepare"))
    }

    /// The explicit reload replaces the local document with the server's
    /// current content and clears the conflict state (design §4.3: the
    /// reload is the user's action, nothing overwrites input before it).
    func testReloadFromServerReplacesTheDocument() async throws {
        let model = makeModel(record: makeRecord())
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/templates/save" {
                let response = HTTPURLResponse(url: request.url!, statusCode: 409, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
                return (response, Data(#"{"error": {"code": "template_changed", "message": "changed elsewhere"}}"#.utf8))
            }
            if request.url?.path == "/api/templates/demo" {
                let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
                let body = #"{"name": "demo", "body": {"name": "demo", "entry": "prepare", "steps": {"prepare": {"type": "agent", "provider": "codex", "config": "Server content.", "routing": [{"when": true, "to": "end"}]}}}, "created_at": "t1", "updated_at": "t9", "warnings": [], "canvas": {"version": 3}}"#
                return (response, Data(body.utf8))
            }
            let response = HTTPURLResponse(url: request.url!, statusCode: 404, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
            return (response, Data(#"{"error": {"code": "not_found", "message": "missing"}}"#.utf8))
        }
        let saved = await model.save()
        XCTAssertFalse(saved)
        XCTAssertTrue(model.changedExternally)
        await model.reloadFromServer()
        XCTAssertFalse(model.changedExternally)
        XCTAssertEqual(
            model.stepField("prepare", "config"),
            "Server content.",
            "the reload shows the server's current body"
        )
        XCTAssertFalse(model.isDirty, "the reloaded document is the new baseline")
    }
}
