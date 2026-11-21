import SwiftUI

/// The template editor (web S3.3 in native form): a full-screen page with
/// its own top bar (back, name, VALIDATE, SAVE), the outline pane on the
/// left (template level, steps, END/FAILED targets) and the inspector pane
/// on the right. Selecting an object on the left edits it on the right —
/// the same operational relationship as the web canvas and inspector.
struct TemplateEditorView: View {
    @ObservedObject var manager: ConnectionManager
    @StateObject private var model: TemplateEditorModel
    let onDone: () -> Void

    /// The inspector's selection: the template level or one step.
    enum Selection: Equatable {
        case template
        case step(String)
    }

    @State private var selection: Selection = .template
    /// Raised from Back when the template has unsaved edits (design: a
    /// close with unsaved input asks first).
    @State private var confirmingDiscard = false

    init(
        manager: ConnectionManager,
        record: TemplateRecord?,
        newTemplateName: String = "template",
        onDone: @escaping () -> Void
    ) {
        self.manager = manager
        self.onDone = onDone
        if let record {
            _model = StateObject(wrappedValue: TemplateEditorModel(manager: manager, record: record))
        } else {
            _model = StateObject(wrappedValue: TemplateEditorModel(
                manager: manager, newNamed: newTemplateName
            ))
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            topBar
            Divider()
            HStack(spacing: 0) {
                outline
                Divider()
                inspector
            }
            statusBar
        }
        .background(Color(.systemBackground))
        // Unsaved edits must leave only through the confirmed paths: while
        // the template is dirty the sheet's swipe-down dismissal is off, so
        // the gesture cannot skip the discard confirmation.
        .interactiveDismissDisabled(model.isDirty)
        .confirmationDialog(
            "Discard changes to “\(model.draftName)”?",
            isPresented: $confirmingDiscard,
            titleVisibility: .visible
        ) {
            Button("Discard changes", role: .destructive) {
                onDone()
            }
            Button("Keep editing", role: .cancel) {}
        } message: {
            Text("The template has not been saved. Closing now loses the edits.")
        }
    }

    /// The editor's own close path: unsaved edits ask for confirmation
    /// first; a clean editor (or a saved one) closes directly.
    private func closeEditor() {
        if model.isDirty {
            confirmingDiscard = true
        } else {
            onDone()
        }
    }

    private var topBar: some View {
        HStack(spacing: 12) {
            Button {
                closeEditor()
            } label: {
                Label("Back", systemImage: "chevron.left")
                    .font(.footnote)
            }
            .buttonStyle(.plain)
            Text("TEMPLATES / \(model.draftName)")
                .font(.system(size: 10.5, design: .monospaced))
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 4))
                .lineLimit(1)
            if model.isDirty {
                Text("edited")
                    .font(.caption2)
                    .foregroundStyle(.orange)
            }
            Spacer()
            Button {
                Task { await model.validate() }
            } label: {
                Label(model.validationRunning ? "VALIDATING…" : "VALIDATE", systemImage: "checkmark.shield")
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
            }
            .buttonStyle(.bordered)
            .disabled(model.validationRunning)
            Button {
                Task {
                    let saved = await model.save()
                    if saved {
                        onDone()
                    }
                }
            } label: {
                Label(model.saveRunning ? "SAVING…" : "SAVE", systemImage: "square.and.arrow.down")
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
            }
            .buttonStyle(.borderedProminent)
            .disabled(model.saveRunning)
            .keyboardShortcut(.return, modifiers: .command)
        }
        .padding(.horizontal, 12)
        .frame(height: PadShellMetrics.topBarHeight)
    }

    // MARK: - Outline (left pane)

    private var outline: some View {
        List {
            Section("Template") {
                outlineRow(.template) {
                    Text(model.draftName.isEmpty ? "(unnamed)" : model.draftName)
                        .font(.subheadline.weight(.medium))
                    Text("entry: \(model.entryStep ?? "—")")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
            }
            Section {
                ForEach(model.steps, id: \.id) { step in
                    outlineRow(.step(step.id)) {
                        Text(step.id)
                            .font(.subheadline.weight(.medium))
                        Text(stepSummary(step.value))
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
                Button {
                    model.addStep()
                } label: {
                    Label("Add step", systemImage: "plus")
                        .font(.footnote)
                }
                .buttonStyle(.plain)
            } header: {
                Text("Steps")
            }
        }
        .listStyle(.sidebar)
        .frame(width: 260)
    }

    private func outlineRow(_ candidate: Selection, @ViewBuilder label: () -> some View) -> some View {
        Button {
            selection = candidate
        } label: {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    label()
                }
                Spacer()
                if selection == candidate {
                    Image(systemName: "chevron.right")
                        .font(.caption2)
                        .foregroundStyle(Color.accentColor)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func stepSummary(_ step: JSONValue) -> String {
        let type = step.objectValue?["type"]?.stringValue ?? "agent"
        let provider = step.objectValue?["provider"]?.stringValue
            ?? step.objectValue?["providers"]?.arrayValue?.compactMap { $0.objectValue?["provider"]?.stringValue }
                .joined(separator: " → ")
        let rules = step.objectValue?["routing"]?.arrayValue?.count ?? 0
        return "\(type)\(provider.map { " · \($0)" } ?? "") · \(rules) rule\(rules == 1 ? "" : "s")"
    }

    // MARK: - Inspector (right pane)

    @ViewBuilder
    private var inspector: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                switch selection {
                case .template:
                    TemplateInspector(model: model)
                case .step(let stepID):
                    if model.step(stepID) != nil {
                        StepInspector(model: model, stepID: stepID)
                    } else {
                        Text("This step was removed.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    // MARK: - Status bar

    private var statusBar: some View {
        VStack(alignment: .leading, spacing: 6) {
            Divider()
            if model.changedExternally {
                Label(
                    "The template changed on the server. Keep editing, or close and reopen it from the list.",
                    systemImage: "exclamationmark.triangle"
                )
                .font(.footnote)
                .foregroundStyle(.orange)
            } else if let failure = model.saveFailure {
                Label(failure, systemImage: "xmark.circle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
            if let validation = model.validation {
                if !validation.errors.isEmpty {
                    ForEach(validation.errors, id: \.self) { message in
                        Label(message, systemImage: "xmark.circle")
                            .font(.caption)
                            .foregroundStyle(.red)
                    }
                } else {
                    Label("Validation passed — the body can be saved.", systemImage: "checkmark.circle")
                        .font(.caption)
                        .foregroundStyle(.green)
                }
                ForEach(validation.warnings, id: \.self) { warning in
                    Label(warning, systemImage: "exclamationmark.triangle")
                        .font(.caption)
                        .foregroundStyle(.orange)
                }
            }
            HStack {
                Text("\(model.steps.count) steps · \(ruleCount) rules")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                Spacer()
                if let originalName = model.originalName {
                    Text("editing \(originalName)")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                } else {
                    Text("new template")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(.secondarySystemBackground))
    }

    private var ruleCount: Int {
        model.steps.reduce(0) { count, step in
            count + (step.value.objectValue?["routing"]?.arrayValue?.count ?? 0)
        }
    }
}

/// The template-level inspector: name, entry, the turn limits and the
/// abnormal-exit policy (templates.md §2.1).
struct TemplateInspector: View {
    @ObservedObject var model: TemplateEditorModel

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Template level")
                .font(.subheadline.weight(.semibold))
            LabeledField("Name") {
                TextField("Template name", text: $model.draftName)
                    .textFieldStyle(.roundedBorder)
            }
            LabeledField("Entry step") {
                Picker("Entry", selection: Binding(
                    get: { model.entryStep ?? "" },
                    set: { model.setTemplateField("entry", to: .string($0)) }
                )) {
                    ForEach(model.steps, id: \.id) { step in
                        Text(step.id).tag(step.id)
                    }
                }
                .frame(width: 220, alignment: .leading)
            }
            LabeledField("Final reply artifact") {
                TextField("artifact key (optional)", text: Binding(
                    get: {
                        model.body.objectValue?["final_response"]?.objectValue?["artifact"]?.stringValue ?? ""
                    },
                    set: { text in
                        if text.isEmpty {
                            model.setTemplateField("final_response", to: nil)
                        } else {
                            model.setTemplateField("final_response", to: .object(["artifact": .string(text)]))
                        }
                    }
                ))
                .textFieldStyle(.roundedBorder)
                .frame(width: 260)
            }
            LabeledField("Timeout seconds") {
                NumberField(
                    text: model.templateNumber("timeout_seconds").map { String(format: "%g", $0) } ?? "",
                    onCommit: { model.setTemplateNumber("timeout_seconds", fromText: $0) }
                )
            }
            LabeledField("Max parallel jobs") {
                NumberField(
                    text: model.templateNumber("max_parallel").map { String(format: "%g", $0) } ?? "",
                    onCommit: { model.setTemplateNumber("max_parallel", fromText: $0) }
                )
            }
            LabeledField("On abnormal exit") {
                Picker("Policy", selection: Binding(
                    get: { model.templateField("on_abnormal_exit") ?? "restart" },
                    set: { model.setTemplateField("on_abnormal_exit", to: .string($0)) }
                )) {
                    Text("restart").tag("restart")
                    Text("resume").tag("resume")
                }
                .frame(width: 220, alignment: .leading)
            }
            LabeledField("Max resume depth") {
                NumberField(
                    text: model.templateNumber("max_resume_depth").map { String(format: "%g", $0) } ?? "",
                    onCommit: { model.setTemplateNumber("max_resume_depth", fromText: $0) }
                )
            }
            declaredInputs
        }
    }

    /// Template-declared input names for sub_template callers.
    private var declaredInputs: some View {
        let names = model.body.objectValue?["inputs"]?.arrayValue?.compactMap { $0.stringValue } ?? []
        return VStack(alignment: .leading, spacing: 6) {
            Text("Declared inputs (for sub_template callers)")
                .font(.caption.weight(.semibold))
            ForEach(names, id: \.self) { name in
                HStack {
                    Text(name).font(.caption.monospaced())
                    Spacer()
                    Button(role: .destructive) {
                        model.setTemplateField(
                            "inputs",
                            to: names.filter { $0 != name }.isEmpty
                                ? nil
                                : .array(names.filter { $0 != name }.map { .string($0) })
                        )
                    } label: {
                        Image(systemName: "minus.circle")
                    }
                    .buttonStyle(.borderless)
                }
            }
            AddDeclaredInput(model: model, existing: names)
        }
    }
}

private struct AddDeclaredInput: View {
    @ObservedObject var model: TemplateEditorModel
    let existing: [String]
    @State private var typed = ""

    var body: some View {
        HStack {
            TextField("new input name", text: $typed)
                .textFieldStyle(.roundedBorder)
                .font(.caption.monospaced())
                .frame(width: 180)
            Button("Add") {
                let name = typed.trimmingCharacters(in: .whitespaces)
                guard !name.isEmpty else { return }
                model.setTemplateField("inputs", to: .array((existing + [name]).map { .string($0) }))
                typed = ""
            }
            .buttonStyle(.borderless)
            .disabled(typed.trimmingCharacters(in: .whitespaces).isEmpty)
        }
    }
}

/// One labeled inspector row: caption left, editor right.
struct LabeledField<Content: View>: View {
    let title: String
    @ViewBuilder let content: () -> Content

    init(_ title: String, @ViewBuilder content: @escaping () -> Content) {
        self.title = title
        self.content = content
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(title)
                .font(.caption.weight(.semibold))
                .frame(width: 170, alignment: .leading)
            content()
        }
    }
}

/// A numeric field that commits on submit or focus loss; a non-numeric edit
/// never changes the document (the model keeps the previous value).
struct NumberField: View {
    @State var text: String
    let onCommit: (String) -> Void

    var body: some View {
        TextField("—", text: $text)
            .textFieldStyle(.roundedBorder)
            .frame(width: 120)
            .font(.system(.footnote, design: .monospaced))
            .onSubmit { onCommit(text) }
    }
}

/// The step inspector: BASIC / I/O / TRANSITION / ADVANCED tabs (web's
/// BASIC / I/O / ADVANCED plus the transition panel).
struct StepInspector: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String

    enum Tab: String, CaseIterable {
        case basic = "BASIC"
        case io = "I/O"
        case transition = "TRANSITION"
        case advanced = "ADVANCED"
    }

    @State private var tab: Tab = .basic

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                Text("Step “\(stepID)”")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                Button(role: .destructive) {
                    model.removeStep(stepID)
                } label: {
                    Label("Delete step", systemImage: "trash")
                        .font(.footnote)
                }
                .buttonStyle(.bordered)
            }
            Picker("Section", selection: $tab) {
                ForEach(Tab.allCases, id: \.self) { candidate in
                    Text(candidate.rawValue).tag(candidate)
                }
            }
            .pickerStyle(.segmented)
            .frame(width: 480, alignment: .leading)
            switch tab {
            case .basic: basic
            case .io: io
            case .transition: transition
            case .advanced: advanced
            }
        }
    }

    // MARK: BASIC

    private var basic: some View {
        VStack(alignment: .leading, spacing: 14) {
            LabeledField("Type") {
                Picker("Type", selection: Binding(
                    get: { model.stepField(stepID, "type") ?? "agent" },
                    set: { model.setStepField(stepID, "type", to: .string($0)) }
                )) {
                    ForEach(["agent", "human", "loop_count_detector", "for_each", "sub_template", "auto_reply"], id: \.self) {
                        Text($0).tag($0)
                    }
                }
                .frame(width: 220, alignment: .leading)
            }
            LabeledField("Instruction (config)") {
                TextEditor(text: Binding(
                    get: { model.stepField(stepID, "config") ?? "" },
                    set: { model.setStepField(stepID, "config", to: $0.isEmpty ? nil : .string($0)) }
                ))
                .font(.system(.footnote, design: .monospaced))
                .frame(minHeight: 100)
                .scrollContentBackground(.hidden)
                .padding(8)
                .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
                .frame(maxWidth: 520)
            }
            LabeledField("Provider") {
                TextField("provider", text: Binding(
                    get: { model.stepField(stepID, "provider") ?? "" },
                    set: { model.setStepField(stepID, "provider", to: $0.isEmpty ? nil : .string($0)) }
                ))
                .textFieldStyle(.roundedBorder)
                .frame(width: 220)
            }
            LabeledField("Agent") {
                TextField("agent id (optional)", text: Binding(
                    get: { model.stepField(stepID, "agent") ?? "" },
                    set: { model.setStepField(stepID, "agent", to: $0.isEmpty ? nil : .string($0)) }
                ))
                .textFieldStyle(.roundedBorder)
                .frame(width: 220)
            }
            LabeledField("Model") {
                TextField("model (optional)", text: Binding(
                    get: { model.stepField(stepID, "model") ?? "" },
                    set: { model.setStepField(stepID, "model", to: $0.isEmpty ? nil : .string($0)) }
                ))
                .textFieldStyle(.roundedBorder)
                .frame(width: 220)
            }
            LabeledField("Thought level") {
                TextField("thought level (optional)", text: Binding(
                    get: { model.stepField(stepID, "thought_level") ?? "" },
                    set: { model.setStepField(stepID, "thought_level", to: $0.isEmpty ? nil : .string($0)) }
                ))
                .textFieldStyle(.roundedBorder)
                .frame(width: 220)
            }
            LabeledField("Workdir") {
                TextField("workdir (optional)", text: Binding(
                    get: { model.stepField(stepID, "workdir") ?? "" },
                    set: { model.setStepField(stepID, "workdir", to: $0.isEmpty ? nil : .string($0)) }
                ))
                .textFieldStyle(.roundedBorder)
                .frame(width: 360)
            }
            LabeledField("Timeout seconds") {
                NumberField(
                    text: model.stepNumber(stepID, "timeout_seconds").map { String(format: "%g", $0) } ?? "",
                    onCommit: { model.setStepNumber(stepID, "timeout_seconds", fromText: $0) }
                )
            }
            LabeledField("On human request") {
                Picker("Policy", selection: Binding(
                    get: { model.stepField(stepID, "on_human_request") ?? "pause" },
                    set: { model.setStepField(stepID, "on_human_request", to: .string($0)) }
                )) {
                    Text("pause").tag("pause")
                    Text("terminate").tag("terminate")
                }
                .frame(width: 220, alignment: .leading)
            }
        }
    }

    // MARK: I/O

    private var io: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Additional inputs (read artifacts in this order)")
                .font(.caption.weight(.semibold))
            let inputs = model.extraInputs(stepID)
            ForEach(inputs, id: \.self) { key in
                HStack(spacing: 10) {
                    Text(key)
                        .font(.caption.monospaced())
                        .frame(width: 220, alignment: .leading)
                    TextField("title (optional)", text: Binding(
                        get: { model.extraInputTitle(stepID, key: key) },
                        set: { model.setExtraInputTitle(stepID, key: key, title: $0) }
                    ))
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 240)
                    Button {
                        var updated = inputs
                        updated.removeAll { $0 == key }
                        model.setExtraInputs(stepID, inputs: updated)
                    } label: {
                        Image(systemName: "minus.circle")
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel("Remove input \(key)")
                }
            }
            AddExtraInput(model: model, stepID: stepID, existing: inputs)
            LabeledField("step_response consume") {
                Picker("Consume", selection: Binding(
                    get: {
                        model.step(stepID)?.objectValue?["step_response"]?.objectValue?["consume"]?.stringValue ?? "always"
                    },
                    set: { newValue in
                        if newValue == "always" {
                            model.setStepField(stepID, "step_response", to: nil)
                        } else {
                            model.setStepField(stepID, "step_response", to: .object(["consume": .string(newValue)]))
                        }
                    }
                )) {
                    Text("always").tag("always")
                    Text("once").tag("once")
                }
                .frame(width: 220, alignment: .leading)
            }
            OutputsEditor(model: model, stepID: stepID)
        }
    }

    // MARK: TRANSITION

    private var transition: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Routing rules (evaluated top to bottom)")
                .font(.caption.weight(.semibold))
            let rules = model.routingRules(stepID)
            let targets = model.steps.map { $0.id } + ["end", "failed"]
            ForEach(rules.indices, id: \.self) { index in
                RuleRow(
                    model: model,
                    stepID: stepID,
                    index: index,
                    targets: targets
                )
            }
            Button {
                var updated = rules
                updated.append(.object(["when": .bool(true), "to": targets.first.map { .string($0) } ?? .string("end")]))
                model.setRoutingRules(stepID, rules: updated)
            } label: {
                Label("Add rule", systemImage: "plus")
                    .font(.footnote)
            }
            .buttonStyle(.bordered)
            if rules.isEmpty {
                Text("No routing table — this step is terminal (web: no outgoing edges).")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    // MARK: ADVANCED

    private var advanced: some View {
        RawJSONStepEditor(model: model, stepID: stepID)
    }
}

/// One routing rule row: TO picker, WHEN raw JSON, CONTINUE toggle, delete.
struct RuleRow: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    let index: Int
    let targets: [String]

    @State private var whenText: String = ""
    @State private var loadedIndex: Int?
    @State private var parseFailed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                Text("#\(index + 1)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.secondary)
                Picker("To", selection: Binding(
                    get: { model.routingRules(stepID)[safe: index]?.objectValue?["to"]?.stringValue ?? "end" },
                    set: { newValue in
                        updateRule { rule in
                            var map = rule.objectValue ?? [:]
                            map["to"] = .string(newValue)
                            return .object(map)
                        }
                    }
                )) {
                    ForEach(targets, id: \.self) { target in
                        Text(target).tag(target)
                    }
                }
                .frame(width: 160, alignment: .leading)
                Toggle("continue", isOn: Binding(
                    get: {
                        model.routingRules(stepID)[safe: index]?.objectValue?["continue"]?.stringValue == nil
                            ? false
                            : (model.routingRules(stepID)[safe: index]?.objectValue?["continue"]?.stringValue == "true")
                    },
                    set: { enabled in
                        updateRule { rule in
                            var map = rule.objectValue ?? [:]
                            // `continue` is a Swift keyword — the wire key
                            // is written directly through the map.
                            map["continue"] = enabled ? .bool(true) : nil
                            if map["continue"] == nil {
                                map.removeValue(forKey: "continue")
                            }
                            return .object(map)
                        }
                    }
                ))
                .toggleStyle(.switch)
                .font(.caption)
                Spacer()
                Button(role: .destructive) {
                    var rules = model.routingRules(stepID)
                    guard index < rules.count else { return }
                    rules.remove(at: index)
                    model.setRoutingRules(stepID, rules: rules)
                } label: {
                    Image(systemName: "trash")
                }
                .buttonStyle(.borderless)
                .accessibilityLabel("Delete rule \(index + 1)")
            }
            HStack(spacing: 8) {
                Text("WHEN")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.secondary)
                TextField("true | otherwise | [condition, …] (JSON)", text: $whenText)
                    .font(.system(.caption, design: .monospaced))
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { applyWhen() }
                Button("Apply") {
                    applyWhen()
                }
                .buttonStyle(.borderless)
                .disabled(parseFailed && whenText.isEmpty == false)
            }
            if parseFailed {
                Text("This is not valid JSON — the rule keeps its previous value.")
                    .font(.caption2)
                    .foregroundStyle(.red)
            }
        }
        .padding(10)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 8))
        .onAppear {
            loadRule()
        }
        .onChange(of: index) { _ in
            loadRule()
        }
    }

    private func loadRule() {
        let rule = model.routingRules(stepID)[safe: index]
        let when = rule?.objectValue?["when"]
        whenText = when == nil ? "" : TemplateEditorModel.prettyText(when!)
        loadedIndex = index
        parseFailed = false
    }

    private func applyWhen() {
        let trimmed = whenText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            // "otherwise" semantics: empty text clears an explicit when.
            updateRule { rule in
                var map = rule.objectValue ?? [:]
                map.removeValue(forKey: "when")
                return .object(map)
            }
            parseFailed = false
            return
        }
        // Bare keywords pass through; anything else must parse as JSON.
        if trimmed == "otherwise" || trimmed == "true" || trimmed == "false" {
            updateRule { rule in
                var map = rule.objectValue ?? [:]
                map["when"] = trimmed == "otherwise"
                    ? .string("otherwise")
                    : .bool(trimmed == "true")
                return .object(map)
            }
            parseFailed = false
            return
        }
        if let parsed = TemplateEditorModel.parseJSON(trimmed) {
            updateRule { rule in
                var map = rule.objectValue ?? [:]
                map["when"] = parsed
                return .object(map)
            }
            parseFailed = false
        } else {
            parseFailed = true
        }
    }

    private func updateRule(_ transform: @escaping (JSONValue) -> JSONValue) {
        var rules = model.routingRules(stepID)
        guard index < rules.count else { return }
        rules[index] = transform(rules[index])
        model.setRoutingRules(stepID, rules: rules)
    }
}

extension Array {
    subscript(safe index: Int) -> Element? {
        indices.contains(index) ? self[index] : nil
    }
}

/// The ordered extra-inputs add row.
struct AddExtraInput: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    let existing: [String]
    @State private var typed = ""

    var body: some View {
        HStack {
            TextField("artifact key (e.g. prepare.step_response)", text: $typed)
                .textFieldStyle(.roundedBorder)
                .font(.caption.monospaced())
                .frame(width: 280)
            Button("Add input") {
                let key = typed.trimmingCharacters(in: .whitespaces)
                guard !key.isEmpty else { return }
                model.setExtraInputs(stepID, inputs: existing + [key])
                typed = ""
            }
            .buttonStyle(.bordered)
            .disabled(typed.trimmingCharacters(in: .whitespaces).isEmpty)
        }
    }
}

/// The outputs list as a raw JSON editor with Apply — the entry shape
/// (name / format / update_mode / consume) is the server's DSL, so the
/// client edits the JSON and the server validates it.
struct OutputsEditor: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    @State private var text = ""
    @State private var loaded = false
    @State private var parseFailed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            LabeledField("Outputs (JSON list)") {
                TextEditor(text: $text)
                    .font(.system(.caption, design: .monospaced))
                    .frame(minHeight: 90)
                    .scrollContentBackground(.hidden)
                    .padding(8)
                    .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
                    .frame(width: 420, alignment: .leading)
            }
            HStack {
                Button("Apply outputs") {
                    apply()
                }
                .buttonStyle(.bordered)
                .disabled(!loaded)
                if parseFailed {
                    Text("Not a valid JSON list — the previous outputs stay.")
                        .font(.caption2)
                        .foregroundStyle(.red)
                }
            }
        }
        .onAppear {
            load()
        }
    }

    private func load() {
        let outputs = model.step(stepID)?.objectValue?["outputs"] ?? .array([])
        text = TemplateEditorModel.prettyText(outputs)
        loaded = true
        parseFailed = false
    }

    private func apply() {
        guard let parsed = TemplateEditorModel.parseJSON(text) else {
            parseFailed = true
            return
        }
        if case .array = parsed {
            model.setStepField(stepID, "outputs", to: parsed)
            parseFailed = false
            load()
        } else {
            parseFailed = true
        }
    }
}

/// The whole-step raw JSON editor (web ADVANCED tab's full expressiveness):
/// parse failures keep the text; a successful apply refreshes the
/// structured tabs.
struct RawJSONStepEditor: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    @State private var text = ""
    @State private var loaded = false
    @State private var parseFailed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Whole step as JSON")
                .font(.caption.weight(.semibold))
            TextEditor(text: $text)
                .font(.system(.caption, design: .monospaced))
                .frame(minHeight: 240)
                .scrollContentBackground(.hidden)
                .padding(8)
                .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
            HStack {
                Button("Apply") {
                    apply()
                }
                .buttonStyle(.borderedProminent)
                .disabled(!loaded)
                if parseFailed {
                    Text("Not valid JSON — the step keeps its previous value.")
                        .font(.caption2)
                        .foregroundStyle(.red)
                }
            }
        }
        .onAppear {
            load()
        }
    }

    private func load() {
        guard let step = model.step(stepID) else { return }
        text = TemplateEditorModel.prettyText(step)
        loaded = true
        parseFailed = false
    }

    private func apply() {
        guard let parsed = TemplateEditorModel.parseJSON(text),
              case .object(let map) = parsed else {
            parseFailed = true
            return
        }
        guard var stepsMap = model.body.objectValue?["steps"]?.objectValue else { return }
        stepsMap[stepID] = .object(map)
        model.setTemplateField("steps", to: .object(stepsMap))
        parseFailed = false
        load()
    }
}
