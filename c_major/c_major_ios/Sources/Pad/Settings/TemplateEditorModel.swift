import Combine
import Foundation

/// The template editor's state (web S3.3's canvas + inspector relationship
/// in native form): the outline carries the steps and rules, the inspector
/// edits the selected object, and validate/save call the server's own
/// endpoints — the client repeats no validation rule.
///
/// Failure rules (design §6 Phase 4): a failed validation or save keeps the
/// whole edited document, so the input is never lost; only the status area
/// changes.
@MainActor
final class TemplateEditorModel: ObservableObject {
    /// The name and snapshot the editor opened with (nil snapshot fields on
    /// the wire for a new template). After a successful save both refresh to
    /// the saved state, so the next save compares against it (api.md §11.1).
    private(set) var originalName: String?
    private(set) var original: TemplateOriginal?
    /// False for a template that was never saved — it counts as unsaved
    /// work from the first moment and flips to true after its first
    /// successful save (from then on saves are updates with a snapshot).
    private(set) var isPersisted: Bool

    @Published var draftName: String
    @Published var body: JSONValue
    /// The stored canvas read with the body (kept untouched — the native
    /// editor does not edit positions, and the save must return the same
    /// snapshot the body was compared against).
    private(set) var originalCanvas: JSONValue?

    @Published private(set) var validation: TemplateValidateResponse?
    @Published private(set) var validationRunning = false
    /// Save or delete failure text; cleared by the next successful action.
    @Published private(set) var saveFailure: String?
    /// Set on HTTP 409 `template_changed` (api.md §11.1): the template
    /// changed on the server while this editor held it.
    @Published private(set) var changedExternally = false
    @Published private(set) var saveRunning = false

    /// The body the dirty flag compares against; refreshed on save success.
    private var initialBody: JSONValue

    private let manager: ConnectionManager
    /// Injectable so tests route requests through a mock protocol.
    private let networkSession: URLSession

    init(
        manager: ConnectionManager,
        record: TemplateRecord,
        session: URLSession = .shared,
        isPersisted: Bool = true
    ) {
        self.manager = manager
        self.networkSession = session
        self.isPersisted = isPersisted
        self.originalName = record.name
        self.draftName = record.name
        self.body = record.body
        self.originalCanvas = record.canvas
        self.initialBody = record.body
        self.original = TemplateOriginal(body: record.body, canvas: record.canvas ?? .null)
    }

    /// A fresh template: one agent step with empty provider and config —
    /// the smallest body the editor can carry before the author fills it.
    /// The server validates on save; an empty provider is rejected there.
    convenience init(
        manager: ConnectionManager,
        newNamed name: String,
        session: URLSession = .shared
    ) {
        let starter: JSONValue = .object([
            "name": .string(name),
            "entry": .string("start"),
            "steps": .object([
                "start": .object([
                    "type": .string("agent"),
                    "provider": .string(""),
                    "config": .string(""),
                ]),
            ]),
        ])
        self.init(
            manager: manager,
            record: TemplateRecord(
                name: name,
                body: starter,
                createdAt: "",
                updatedAt: "",
                warnings: [],
                canvas: nil
            ),
            session: session,
            isPersisted: false
        )
    }

    var isDirty: Bool {
        !isPersisted || body != initialBody || draftName != originalName
    }

    /// The save request built from the current state. A new template sends
    /// no `original_name` and no `original` (api.md §11.1: both are null on
    /// create); renaming or updating sends the snapshot the editor opened
    /// with.
    private func saveRequest() -> TemplateSaveRequest {
        TemplateSaveRequest(
            requestID: UUID().uuidString,
            originalName: isPersisted ? originalName : nil,
            original: isPersisted ? original : nil,
            body: renamedBody(),
            canvas: originalCanvas
        )
    }

    /// The body with the draft name applied (the body's `name` field is the
    /// wire truth; the inspector edits the draft name separately).
    private func renamedBody() -> JSONValue {
        guard var map = body.objectValue else { return body }
        map["name"] = .string(draftName)
        return .object(map)
    }

    // MARK: - Server calls

    /// `POST /api/templates/validate`. A 200 with a non-empty `errors` list
    /// means the body would be rejected at save; the document is untouched.
    func validate() async {
        guard let repository = repository() else { return }
        validationRunning = true
        defer { validationRunning = false }
        do {
            validation = try await repository.validateTemplate(body: renamedBody())
        } catch {
            validation = TemplateValidateResponse(
                errors: [error.requestMessage],
                warnings: [],
                issues: nil
            )
        }
    }

    /// `POST /api/templates/save`. On any failure the document and every
    /// field keep their values; only `saveFailure` / `changedExternally`
    /// change. Returns true on success.
    @discardableResult
    func save() async -> Bool {
        guard let repository = repository() else { return false }
        saveRunning = true
        saveFailure = nil
        changedExternally = false
        defer { saveRunning = false }
        do {
            let response = try await repository.saveTemplate(saveRequest())
            if response.committed == false {
                saveFailure = "The server did not commit this save."
                return false
            }
            // The saved state becomes the new snapshot: a second save now
            // compares against it, the dirty flag resets, and the body's
            // `name` catches up with the saved draft name.
            isPersisted = true
            originalName = draftName
            let savedBody = renamedBody()
            body = savedBody
            initialBody = savedBody
            original = TemplateOriginal(body: savedBody, canvas: originalCanvas ?? .null)
            saveFailure = nil
            return true
        } catch let error as PodiumAPIError {
            if case .api(let code, let message) = error {
                if code == "template_changed" {
                    changedExternally = true
                    saveFailure = message
                    return false
                }
                if code == "template_exists" {
                    saveFailure = "\(message) (template_exists)"
                    return false
                }
            }
            saveFailure = error.requestMessage
            return false
        } catch {
            saveFailure = error.requestMessage
            return false
        }
    }

    /// `POST /api/templates/delete` for the opened template (the page owns
    /// the confirm dialog).
    @discardableResult
    func deleteTemplate() async -> Bool {
        guard let repository = repository(), let original else { return false }
        saveRunning = true
        saveFailure = nil
        defer { saveRunning = false }
        do {
            try await repository.deleteTemplate(
                TemplateDeleteRequest(name: originalName ?? "", requestID: UUID().uuidString, original: original)
            )
            return true
        } catch {
            saveFailure = error.requestMessage
            return false
        }
    }

    private func repository() -> SettingsRepository? {
        guard let server = manager.activeServer else { return nil }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        return SettingsRepository(client: PodiumClient(baseURL: base, auth: credential, timeout: 15, session: networkSession))
    }
}

// MARK: - Body helpers

// Typed readers on `JSONValue` (`objectValue`, `stringValue`, `doubleValue`,
// `arrayValue`) already live in the shared model — the editor only adds the
// template-level mutation helpers below.

extension TemplateEditorModel {
    /// The steps map (templates.md §2.1: a non-empty object).
    var steps: [(id: String, value: JSONValue)] {
        guard let map = body.objectValue?["steps"]?.objectValue else { return [] }
        return map.map { (id: $0.key, value: $0.value) }.sorted { $0.id < $1.id }
    }

    var entryStep: String? {
        body.objectValue?["entry"]?.stringValue
    }

    func templateField(_ key: String) -> String? {
        body.objectValue?[key]?.stringValue
    }

    func templateNumber(_ key: String) -> Double? {
        body.objectValue?[key]?.doubleValue
    }

    /// Replaces one top-level field (or removes it when the value is nil).
    func setTemplateField(_ key: String, to value: JSONValue?) {
        var map = body.objectValue ?? [:]
        if let value {
            map[key] = value
        } else {
            map.removeValue(forKey: key)
        }
        body = .object(map)
    }

    func setTemplateNumber(_ key: String, fromText text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        if trimmed.isEmpty {
            setTemplateField(key, to: nil)
            return
        }
        if let number = Double(trimmed) {
            setTemplateField(key, to: .number(number))
        }
        // A non-numeric edit keeps the previous value; the field shows it.
    }

    func step(_ stepID: String) -> JSONValue? {
        body.objectValue?["steps"]?.objectValue?[stepID]
    }

    func stepField(_ stepID: String, _ key: String) -> String? {
        step(stepID)?.objectValue?[key]?.stringValue
    }

    func stepNumber(_ stepID: String, _ key: String) -> Double? {
        step(stepID)?.objectValue?[key]?.doubleValue
    }

    /// Writes one field on one step. The step and the steps map must exist
    /// (the editor only writes onto loaded bodies).
    func setStepField(_ stepID: String, _ key: String, to value: JSONValue?) {
        guard var stepsMap = body.objectValue?["steps"]?.objectValue,
              var stepMap = stepsMap[stepID]?.objectValue else {
            return
        }
        if let value {
            stepMap[key] = value
        } else {
            stepMap.removeValue(forKey: key)
        }
        stepsMap[stepID] = .object(stepMap)
        setTemplateField("steps", to: .object(stepsMap))
    }

    func setStepNumber(_ stepID: String, _ key: String, fromText text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        if trimmed.isEmpty {
            setStepField(stepID, key, to: nil)
            return
        }
        if let number = Double(trimmed) {
            setStepField(stepID, key, to: .number(number))
        }
    }

    /// Adds an empty agent step with a unique id (`step`, `step2`, …).
    func addStep() {
        guard var stepsMap = body.objectValue?["steps"]?.objectValue else { return }
        var candidate = "step"
        var counter = 1
        while stepsMap[candidate] != nil {
            counter += 1
            candidate = "step\(counter)"
        }
        stepsMap[candidate] = .object([
            "type": .string("agent"),
            "provider": .string(""),
            "config": .string(""),
        ])
        setTemplateField("steps", to: .object(stepsMap))
    }

    /// Deletes a step. References (entry, routing targets, extra inputs)
    /// are left for the server validation to report — the client repeats no
    /// validation rule (design §二.4).
    func removeStep(_ stepID: String) {
        guard var stepsMap = body.objectValue?["steps"]?.objectValue else { return }
        stepsMap.removeValue(forKey: stepID)
        setTemplateField("steps", to: .object(stepsMap))
    }

    /// The routing rules of one step, in declared order.
    func routingRules(_ stepID: String) -> [JSONValue] {
        step(stepID)?.objectValue?["routing"]?.arrayValue ?? []
    }

    /// Replaces the whole routing list of one step.
    func setRoutingRules(_ stepID: String, rules: [JSONValue]) {
        setStepField(stepID, "routing", to: rules.isEmpty ? nil : .array(rules))
    }

    /// The ordered `extra_inputs` of one step.
    func extraInputs(_ stepID: String) -> [String] {
        step(stepID)?.objectValue?["extra_inputs"]?.arrayValue?.compactMap { $0.stringValue } ?? []
    }

    func setExtraInputs(_ stepID: String, inputs: [String]) {
        setStepField(
            stepID, "extra_inputs",
            to: inputs.isEmpty ? nil : .array(inputs.map { .string($0) })
        )
        // Titles for keys that disappeared must not linger; the wire rule
        // is "the key must appear in extra_inputs" (templates.md §2.2).
        guard var titles = step(stepID)?.objectValue?["extra_input_titles"]?.objectValue else { return }
        let keys = Set(inputs)
        let filtered = titles.filter { keys.hasPrefixOf($0.key) }
        setStepField(stepID, "extra_input_titles", to: filtered.isEmpty ? nil : .object(filtered))
    }

    /// The title of one extra input (extra_input_titles[key]).
    func extraInputTitle(_ stepID: String, key: String) -> String {
        step(stepID)?.objectValue?["extra_input_titles"]?.objectValue?[key]?.stringValue ?? ""
    }

    func setExtraInputTitle(_ stepID: String, key: String, title: String) {
        guard var titles = step(stepID)?.objectValue?["extra_input_titles"]?.objectValue else {
            guard !title.isEmpty else { return }
            setStepField(stepID, "extra_input_titles", to: .object([key: .string(title)]))
            return
        }
        titles[key] = title.isEmpty ? nil : .string(title)
        setStepField(
            stepID, "extra_input_titles",
            to: titles.isEmpty ? nil : .object(titles)
        )
    }

    /// Parses raw JSON text into a value; nil when the text is not valid
    /// JSON. The advanced editors use it, and a failed parse keeps the text
    /// in the field (input is never dropped).
    static func parseJSON(_ text: String) -> JSONValue? {
        guard let data = text.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) else {
            return nil
        }
        guard let data2 = try? JSONSerialization.data(withJSONObject: ["v": object]),
              let parsed = try? JSONDecoder().decode(DecodedPart.self, from: data2) else {
            return nil
        }
        return parsed.v
    }

    /// Formats a JSON value into pretty text for the raw editors.
    static func prettyText(_ value: JSONValue) -> String {
        guard let data = try? JSONEncoder().encode(value) else { return "" }
        guard let object = try? JSONSerialization.jsonObject(with: data),
              let pretty = try? JSONSerialization.data(
                withJSONObject: object, options: [.prettyPrinted, .sortedKeys]
              ) else {
            return String(decoding: data, as: UTF8.self)
        }
        return String(decoding: pretty, as: UTF8.self)
    }

    private typealias DecodedPart = TemplateDecodedPart
}

private struct TemplateDecodedPart: Decodable {
    let v: JSONValue
}

private extension Set where Element == String {
    /// Whether any declared extra input is a prefix of the title key —
    /// artifact keys are exact matches in practice; the check keeps titles
    /// for keys still present.
    func hasPrefixOf(_ key: String) -> Bool {
        contains(key)
    }
}
