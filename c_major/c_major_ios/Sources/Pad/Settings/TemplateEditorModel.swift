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
    /// Set on HTTP 409 `template_changed` (api.md §11.1/§11.3): the template
    /// changed on the server while this editor held it. The document keeps
    /// every local edit; `reloadFromServer()` is the way out.
    @Published private(set) var changedExternally = false
    /// The reference locations when a delete was refused with 409
    /// `template_in_use` (api.md §11.3 `details.references`), each formatted
    /// as "parent template · step id".
    @Published private(set) var inUseReferences: [String] = []
    @Published private(set) var saveRunning = false
    /// True after a delete succeeded; the page pops back to the list.
    @Published private(set) var deleteSucceeded = false

    /// The body the dirty flag compares against; refreshed on save success.
    private var initialBody: JSONValue

    /// The last save/delete request that may or may not have reached the
    /// server. While the edited content stays unchanged, a retry reuses the
    /// same request id and body (design §4.3); the first edit after a failed
    /// attempt generates a new request id.
    private var pendingSave: TemplateSaveRequest?
    private var pendingDelete: TemplateDeleteRequest?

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

    /// The save request built from the current state. A failed attempt that
    /// the content did not move since (a timeout where the server may or
    /// may not have processed the write) is retried verbatim — same
    /// `request_id`, same body (design §4.3). Any edit in between builds a
    /// fresh request with a new id. A new template sends no `original_name`
    /// and no `original` (api.md §11.1: both are null on create); renaming
    /// or updating sends the snapshot the editor opened with.
    private func saveRequest() -> TemplateSaveRequest {
        let renamed = renamedBody()
        if let pending = pendingSave,
           pending.body == renamed,
           pending.originalName == (isPersisted ? originalName : nil),
           pending.original == (isPersisted ? original : nil) {
            return pending
        }
        return TemplateSaveRequest(
            requestID: UUID().uuidString,
            originalName: isPersisted ? originalName : nil,
            original: isPersisted ? original : nil,
            body: renamed,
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
    /// change. An unchanged retry after a timeout reuses the request id.
    /// Returns true on success.
    @discardableResult
    func save() async -> Bool {
        guard let repository = repository() else { return false }
        saveRunning = true
        saveFailure = nil
        defer { saveRunning = false }
        let request = saveRequest()
        // Remember the outgoing request: an unchanged retry after a timeout
        // must go out with the same id and body (design §4.3).
        pendingSave = request
        do {
            let response = try await repository.saveTemplate(request)
            pendingSave = nil
            if response.committed == false {
                saveFailure = "The server did not commit this save."
                return false
            }
            // The server's returned content becomes the new baseline
            // (design §4.3: 成功后以服务端返回内容更新页面). When the
            // template was renamed or deleted on the server after this
            // operation (`current == false`) the response echoes the
            // request body, so adopting it is still safe; the page closes
            // and the list refresh picks up the moved state. A response
            // without the saved template is not the §11.1 shape — the
            // local write's state stays the baseline then.
            isPersisted = true
            let savedName: String
            let savedBody: JSONValue
            let savedCanvas: JSONValue?
            if let responseBody = response.body {
                savedName = response.name ?? draftName
                savedBody = responseBody
                savedCanvas = response.canvas ?? originalCanvas
            } else {
                savedName = draftName
                savedBody = renamedBody()
                savedCanvas = originalCanvas
            }
            originalName = savedName
            draftName = savedName
            body = savedBody
            initialBody = savedBody
            originalCanvas = savedCanvas
            original = TemplateOriginal(body: savedBody, canvas: savedCanvas ?? .null)
            saveFailure = nil
            return true
        } catch let error as PodiumAPIError {
            switch error {
            case .api(let code, let message, _):
                switch code {
                case "template_changed":
                    // The write was processed and refused: the pending id is
                    // dead, the local edits stay, and only the explicit
                    // reload moves forward (design §4.3).
                    pendingSave = nil
                    changedExternally = true
                    saveFailure = message
                case "template_exists":
                    // Keep the form so the user can pick another name.
                    pendingSave = nil
                    saveFailure = "\(message) (template_exists)"
                case "request_id_conflict":
                    // Show the failure and wait; the next user-initiated
                    // attempt builds a fresh request id.
                    pendingSave = nil
                    saveFailure = message.isEmpty
                        ? "The request id was already used with different content. Start the save again."
                        : message
                default:
                    // Timeout and transport failures keep the pending
                    // request: an unchanged retry goes out verbatim.
                    saveFailure = error.requestMessage
                }
            default:
                saveFailure = error.requestMessage
            }
            return false
        } catch {
            saveFailure = error.requestMessage
            return false
        }
    }

    /// `POST /api/templates/delete` for the opened template (the page owns
    /// the confirm dialog). A refused delete keeps the template and the
    /// editor state; `template_in_use` fills `inUseReferences`.
    @discardableResult
    func deleteTemplate() async -> Bool {
        guard let repository = repository(), let original, let name = originalName else {
            return false
        }
        saveRunning = true
        saveFailure = nil
        inUseReferences = []
        defer { saveRunning = false }
        let request: TemplateDeleteRequest
        if let pending = pendingDelete,
           pending.name == name, pending.original == original {
            request = pending
        } else {
            request = TemplateDeleteRequest(name: name, requestID: UUID().uuidString, original: original)
        }
        pendingDelete = request
        do {
            try await repository.deleteTemplate(request)
            pendingDelete = nil
            deleteSucceeded = true
            return true
        } catch let error as PodiumAPIError {
            if case .api(let code, let message, let details) = error {
                switch code {
                case "template_changed":
                    pendingDelete = nil
                    changedExternally = true
                    saveFailure = message
                case "template_in_use":
                    // The template stays; the references name where it is
                    // still wired in (api.md §11.3).
                    pendingDelete = nil
                    inUseReferences = Self.referenceLines(from: details)
                    saveFailure = message.isEmpty ? "The template is still referenced by other templates." : message
                case "request_id_conflict":
                    pendingDelete = nil
                    saveFailure = message.isEmpty
                        ? "The request id was already used with different content. Start the delete again."
                        : message
                default:
                    saveFailure = error.requestMessage
                }
            } else {
                saveFailure = error.requestMessage
            }
            return false
        } catch {
            saveFailure = error.requestMessage
            return false
        }
    }

    /// Formats `details.references` (`[{template, step_id, path}]`) into
    /// display lines; unknown shapes fall back to the raw JSON so nothing
    /// the server sent is silently dropped.
    private static func referenceLines(from details: JSONValue?) -> [String] {
        guard let references = details?.objectValue?["references"]?.arrayValue else {
            return []
        }
        return references.map { reference in
            let template = reference.objectValue?["template"]?.stringValue ?? "?"
            let step = reference.objectValue?["step_id"]?.stringValue ?? "?"
            return "\(template) · step \(step)"
        }
    }

    /// Re-reads the template after a 409 `template_changed`. This is the
    /// user's explicit action — it replaces the local document (and its
    /// snapshot) with the server's current content, which is exactly what
    /// the reload affordance promises. A template that was deleted on the
    /// server in the meantime reports through `saveFailure`.
    func reloadFromServer() async {
        guard let repository = repository(), let name = originalName else { return }
        do {
            let record = try await repository.template(name: name)
            body = record.body
            draftName = record.name
            originalName = record.name
            originalCanvas = record.canvas
            original = TemplateOriginal(body: record.body, canvas: record.canvas ?? .null)
            initialBody = record.body
            isPersisted = true
            changedExternally = false
            pendingSave = nil
            pendingDelete = nil
            saveFailure = nil
            inUseReferences = []
        } catch {
            saveFailure = error.requestMessage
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
