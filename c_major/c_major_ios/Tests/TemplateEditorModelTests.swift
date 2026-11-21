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
        manager = ConnectionManager(store: store, credentials: CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)"))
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
}
