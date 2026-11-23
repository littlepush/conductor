import SwiftUI

/// The template editor (settings/07–15 of the 2026-11 boards): the outline
/// pane on the left (template level, then the steps), the inspector on the
/// right, the footer bar with Delete / Validate / Save, and the conflict
/// banners. Validate and save call the server's own endpoints — the client
/// repeats no validation rule; a failed call keeps the whole document
/// (design §4.3).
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
    /// The in-editor delete confirmation page (settings/15); it replaces
    /// the content until closed.
    @State private var showingDeleteConfirmation = false
    /// Raised from Close when the template has unsaved edits (design: a
    /// close with unsaved input asks first).
    @State private var confirmingDiscard = false
    /// The JSON editors (rule conditions, outputs, whole-step JSON) report
    /// here while their text cannot be written to the document. While any
    /// entry exists, Save is blocked with the reason shown and Close asks
    /// for confirmation — typed input can never be silently lost.
    @State private var invalidPendingEditors: Set<String> = []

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
        ZStack {
            editorContent
            if showingDeleteConfirmation {
                deleteConfirmation
                    .background(palette.color(.bgBase).ignoresSafeArea())
                    .zIndex(2)
            }
        }
        .background(palette.color(.bgBase))
        // Unsaved edits must leave only through the confirmed paths: while
        // the template is dirty — or an editor still holds unwritable
        // text — the sheet's swipe-down dismissal is off, so the gesture
        // cannot skip the discard confirmation.
        .interactiveDismissDisabled(model.isDirty || !invalidPendingEditors.isEmpty || showingDeleteConfirmation)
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
            Text(invalidPendingEditors.isEmpty
                ? "The template has not been saved. Closing now loses the edits."
                : "The template has unsaved edits and an editor holds text that is not valid JSON. Closing now loses both.")
        }
        .onDisappear {
            // The editor dismisses without deallocating instantly in some
            // flows; cancel nothing here — all editor calls are short and
            // idempotent by request id.
        }
    }

    @Environment(\.skinPalette) private var palette

    private var editorContent: some View {
        VStack(spacing: 0) {
            header
            Rectangle().fill(palette.color(.borderSubtle)).frame(height: 1)
            HStack(spacing: 0) {
                outline
                Rectangle().fill(palette.color(.borderSubtle)).frame(width: 1)
                inspector
            }
            banners
            footer
        }
    }

    /// The editor's close path: unsaved edits — including an editor still
    /// holding unwritable text — ask for confirmation first; a clean editor
    /// (or a saved one) closes directly.
    private func closeEditor() {
        if model.isDirty || !invalidPendingEditors.isEmpty {
            confirmingDiscard = true
        } else {
            onDone()
        }
    }

    // MARK: - Header (settings/07 top)

    private var header: some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Settings / Templates")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
                HStack(spacing: 8) {
                    Text(model.draftName.isEmpty ? "(unnamed)" : model.draftName)
                        .font(.system(size: 26, weight: .bold))
                        .foregroundStyle(palette.color(.textPrimary))
                        .lineLimit(1)
                    if model.isDirty {
                        Circle()
                            .fill(palette.color(.accent))
                            .frame(width: 8, height: 8)
                            .accessibilityLabel("Unsaved changes")
                    }
                }
            }
            Spacer()
            GlassIconButton(systemImage: "xmark", accessibilityLabel: "Close editor") {
                closeEditor()
            }
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 16)
    }

    // MARK: - Outline pane (left)

    private var outline: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Outline")
                        .font(.system(size: 15, weight: .bold))
                        .foregroundStyle(palette.color(.textPrimary))
                        .padding(.horizontal, 14)
                        .padding(.top, 14)
                        .padding(.bottom, 8)
                    outlineRow(.template, label: "Template")
                    ForEach(model.steps, id: \.id) { step in
                        outlineRow(.step(step.id), label: step.id)
                    }
                }
            }
            GlassPillButton(title: "Add step", systemImage: "plus") {
                model.addStep()
            }
            .frame(maxWidth: .infinity)
            .padding(14)
        }
        .frame(width: 250)
        .background(palette.color(.bgPanel))
    }

    private func outlineRow(_ candidate: Selection, label: String) -> some View {
        let selected = selection == candidate
        return Button {
            selection = candidate
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "doc.text")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
                    .frame(width: 18)
                Text(label)
                    .font(.system(size: 13.5, weight: selected ? .semibold : .regular, design: .monospaced))
                    .foregroundStyle(palette.color(.textPrimary))
                    .lineLimit(1)
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(palette.color(.textDim))
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 9)
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(selected ? palette.color(.bgElevated) : Color.clear)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 8)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityLabel(candidate == .template ? "Template level" : "Step \(label)")
    }

    // MARK: - Inspector (right)

    private var inspector: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                switch selection {
                case .template:
                    TemplateInspector(model: model)
                case .step(let stepID):
                    if model.step(stepID) != nil {
                        StepInspector(
                            model: model,
                            stepID: stepID,
                            onPendingValidityChange: { key, invalid in
                                if invalid {
                                    invalidPendingEditors.insert(key)
                                } else {
                                    invalidPendingEditors.remove(key)
                                }
                            }
                        )
                    } else {
                        Text("This step was removed.")
                            .font(.system(size: 13))
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    // MARK: - Banners (settings/14 + conflicts)

    @ViewBuilder
    private var banners: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !invalidPendingEditors.isEmpty {
                GlassErrorBanner(
                    title: "An editor holds text that is not valid JSON.",
                    detail: "Fix or clear the highlighted editor before saving. Your text is kept until then."
                )
            }
            if model.changedExternally {
                VStack(alignment: .leading, spacing: 8) {
                    GlassErrorBanner(
                        title: "This template changed on the server while you were editing.",
                        detail: "Your edits are kept. Reload to replace them with the server's current content, or close without saving."
                    )
                    HStack {
                        GlassPillButton(title: "Reload from server", systemImage: "arrow.clockwise") {
                            Task { await model.reloadFromServer() }
                        }
                        Spacer()
                    }
                }
            } else if let failure = model.saveFailure {
                GlassErrorBanner(title: failure)
            }
            if !model.inUseReferences.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Referenced by")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(palette.color(.textPrimary))
                    ForEach(model.inUseReferences, id: \.self) { line in
                        Text(line)
                            .font(.system(size: 12.5, design: .monospaced))
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(GlassCardBackground(palette: palette))
            }
            if let validation = model.validation {
                if !validation.errors.isEmpty {
                    GlassErrorBanner(
                        title: "Validation found \(validation.errors.count) problem\(validation.errors.count == 1 ? "" : "s")",
                        detail: validation.errors.joined(separator: " · ")
                    )
                } else if !model.validationRunning {
                    HStack(spacing: 8) {
                        Image(systemName: "checkmark")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(palette.color(.ok))
                        Text("Validation passed — the template can be saved.")
                            .font(.system(size: 13))
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
                ForEach(validation.warnings, id: \.self) { warning in
                    GlassErrorBanner(title: warning)
                }
            }
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 8)
    }

    // MARK: - Footer bar (settings/07 bottom)

    private var footer: some View {
        HStack {
            GlassPillButton(title: "Delete template", systemImage: "trash", role: .destructive) {
                showingDeleteConfirmation = true
            }
            .disabled(!model.isPersisted)
            Spacer()
            HStack(spacing: 10) {
                GlassPillButton(
                    title: model.validationRunning ? "Validating…" : "Validate",
                    systemImage: "checkmark",
                    isLoading: model.validationRunning
                ) {
                    Task { await model.validate() }
                }
                GlassPillButton(
                    title: "Save template",
                    systemImage: "square.and.arrow.down",
                    isLoading: model.saveRunning
                ) {
                    Task {
                        let saved = await model.save()
                        if saved {
                            onDone()
                        }
                    }
                }
                .disabled(model.saveRunning || !invalidPendingEditors.isEmpty)
                .keyboardShortcut(.return, modifiers: .command)
            }
        }
        .padding(.horizontal, 24)
        .padding(.vertical, 12)
        .background(palette.color(.bgPanel))
    }

    // MARK: - Delete confirmation (settings/15)

    private var deleteConfirmation: some View {
        VStack(alignment: .leading, spacing: 18) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Settings / Templates")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
                Text("Delete template")
                    .font(.system(size: 26, weight: .bold))
                    .foregroundStyle(palette.color(.textPrimary))
            }
            Text("Delete \(model.draftName)?")
                .font(.system(size: 17, weight: .bold))
                .foregroundStyle(palette.color(.textPrimary))
                .padding(.top, 16)
            Text("Deleting this template removes it from the server. Existing session history stays available.")
                .font(.system(size: 14))
                .foregroundStyle(palette.color(.textSecondary))
            if model.changedExternally {
                GlassErrorBanner(
                    title: "The template changed on the server.",
                    detail: "Reload from the editor before deleting, so the delete compares against the current content."
                )
            }
            if let failure = model.saveFailure {
                GlassErrorBanner(title: failure)
            }
            if !model.inUseReferences.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text("The template is still referenced:")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(palette.color(.textPrimary))
                    ForEach(model.inUseReferences, id: \.self) { line in
                        Text(line)
                            .font(.system(size: 12.5, design: .monospaced))
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
            }
            HStack {
                Spacer()
                GlassIconButton(systemImage: "xmark", accessibilityLabel: "Cancel delete") {
                    showingDeleteConfirmation = false
                }
                GlassPillButton(
                    title: "Delete template",
                    systemImage: "trash",
                    role: .destructive,
                    isLoading: model.saveRunning
                ) {
                    Task {
                        let deleted = await model.deleteTemplate()
                        if deleted {
                            onDone()
                        }
                    }
                }
            }
            .padding(.top, 8)
            Spacer()
        }
        .padding(24)
    }
}

/// The template-level inspector: name, entry step, restart policy and the
/// remaining turn-level limits (templates.md §2.1). The boards' template
/// form shows the name, entry and policy fields; the limit fields follow
/// the protocol, which has no description or iteration field.
struct TemplateInspector: View {
    @ObservedObject var model: TemplateEditorModel

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            GlassTextField(title: "Template name", text: $model.draftName)
            HStack(alignment: .top, spacing: 16) {
                GlassField(title: "Entry step") {
                    Picker("Entry", selection: Binding(
                        get: { model.entryStep ?? "" },
                        set: { model.setTemplateField("entry", to: .string($0)) }
                    )) {
                        ForEach(model.steps, id: \.id) { step in
                            Text(step.id).tag(step.id)
                        }
                    }
                    .labelsHidden()
                }
                GlassField(title: "Restart policy") {
                    Picker("Policy", selection: Binding(
                        get: { model.templateField("on_abnormal_exit") ?? "restart" },
                        set: { model.setTemplateField("on_abnormal_exit", to: .string($0)) }
                    )) {
                        Text("Restart").tag("restart")
                        Text("Resume").tag("resume")
                    }
                    .labelsHidden()
                }
            }
            HStack(alignment: .top, spacing: 16) {
                GlassNumberField(
                    title: "Timeout seconds",
                    text: model.templateNumber("timeout_seconds").map { String(format: "%g", $0) } ?? ""
                ) {
                    model.setTemplateNumber("timeout_seconds", fromText: $0)
                }
                GlassNumberField(
                    title: "Max parallel jobs",
                    text: model.templateNumber("max_parallel").map { String(format: "%g", $0) } ?? ""
                ) {
                    model.setTemplateNumber("max_parallel", fromText: $0)
                }
            }
            HStack(alignment: .top, spacing: 16) {
                GlassNumberField(
                    title: "Max resume depth",
                    text: model.templateNumber("max_resume_depth").map { String(format: "%g", $0) } ?? ""
                ) {
                    model.setTemplateNumber("max_resume_depth", fromText: $0)
                }
                GlassField(title: "Final reply artifact") {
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
                    .textFieldStyle(.plain)
                }
            }
            declaredInputs
        }
    }

    /// Template-declared input names for sub_template callers
    /// (templates.md §2.1 `inputs`).
    private var declaredInputs: some View {
        let names = model.body.objectValue?["inputs"]?.arrayValue?.compactMap { $0.stringValue } ?? []
        return VStack(alignment: .leading, spacing: 10) {
            GlassSectionHeader(title: "Declared inputs")
            ForEach(names, id: \.self) { name in
                HStack(spacing: 10) {
                    Image(systemName: "doc.text")
                        .font(.system(size: 12))
                        .foregroundStyle(palette.color(.textSecondary))
                    Text(name)
                        .font(.system(size: 13.5, weight: .medium, design: .monospaced))
                        .foregroundStyle(palette.color(.textPrimary))
                    Spacer()
                    Button {
                        model.setTemplateField(
                            "inputs",
                            to: names.filter { $0 != name }.isEmpty
                                ? nil
                                : .array(names.filter { $0 != name }.map { .string($0) })
                        )
                    } label: {
                        Image(systemName: "minus.circle")
                            .foregroundStyle(palette.color(.err))
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Remove input \(name)")
                }
                .padding(.vertical, 4)
            }
            AddDeclaredInput(model: model, existing: names)
        }
        .padding(.top, 12)
    }
}

private struct AddDeclaredInput: View {
    @ObservedObject var model: TemplateEditorModel
    let existing: [String]
    @State private var typed = ""

    var body: some View {
        HStack(spacing: 10) {
            TextField("new input name", text: $typed)
                .font(.system(size: 13.5, design: .monospaced))
                .textFieldStyle(.plain)
                .padding(.horizontal, 12)
                .frame(minHeight: 38)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .fill(palette.color(.bgInset))
                )
                .frame(width: 240)
            GlassPillButton(title: "Add input", systemImage: "plus") {
                let name = typed.trimmingCharacters(in: .whitespaces)
                guard !name.isEmpty else { return }
                model.setTemplateField("inputs", to: .array((existing + [name]).map { .string($0) }))
                typed = ""
            }
            .disabled(typed.trimmingCharacters(in: .whitespaces).isEmpty)
        }
    }

    @Environment(\.skinPalette) private var palette
}

/// A numeric field in the Glass container. Every change writes through to
/// the model (the setters keep the previous value for non-numeric text),
/// so a save or a close can never lose a number the user typed without
/// pressing return.
struct GlassNumberField: View {
    let title: String
    @State var text: String
    let onCommit: (String) -> Void

    init(title: String, text: String, onCommit: @escaping (String) -> Void) {
        self.title = title
        _text = State(initialValue: text)
        self.onCommit = onCommit
    }

    var body: some View {
        GlassField(title: title) {
            TextField("—", text: $text)
                .font(.system(size: 14, design: .monospaced))
                .textFieldStyle(.plain)
                .onSubmit { onCommit(text) }
                .onChange(of: text) { onCommit($0) }
        }
    }
}

/// The step inspector: Basic / I/O / Transition / Advanced tabs
/// (settings/09–13). Every tab edits the same wire fields the protocol
/// defines; the server owns all validation.
struct StepInspector: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    /// Forwards the JSON editors' pending-validity reports to the shell.
    let onPendingValidityChange: (_ key: String, _ invalid: Bool) -> Void

    enum Tab: String, CaseIterable, Identifiable {
        case basic = "Basic"
        case io = "I/O"
        case transition = "Transition"
        case advanced = "Advanced"

        var id: String { rawValue }
    }

    @State private var tab: Tab = .basic

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(stepID)
                .font(.system(size: 17, weight: .semibold, design: .monospaced))
                .foregroundStyle(palette.color(.textPrimary))
            GlassSegmentedControl(
                options: Tab.allCases,
                title: { $0.rawValue },
                selection: $tab
            )
            .frame(maxWidth: 560)
            switch tab {
            case .basic: basic
            case .io: io
            case .transition: transition
            case .advanced: advanced
            }
        }
    }

    // MARK: Basic (settings/09)

    private var basic: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .top, spacing: 16) {
                GlassField(title: "Step type") {
                    Picker("Type", selection: Binding(
                        get: { model.stepField(stepID, "type") ?? "agent" },
                        set: { model.setStepField(stepID, "type", to: .string($0)) }
                    )) {
                        ForEach(["agent", "human", "loop_count_detector", "for_each", "sub_template", "auto_reply"], id: \.self) {
                            Text($0).tag($0)
                        }
                    }
                    .labelsHidden()
                }
                GlassField(title: "Provider", monospaced: true) {
                    TextField("provider", text: Binding(
                        get: { model.stepField(stepID, "provider") ?? "" },
                        set: { model.setStepField(stepID, "provider", to: $0.isEmpty ? nil : .string($0)) }
                    ))
                    .textFieldStyle(.plain)
                }
            }
            HStack(alignment: .top, spacing: 16) {
                GlassField(title: "Agent") {
                    TextField("agent id (optional)", text: Binding(
                        get: { model.stepField(stepID, "agent") ?? "" },
                        set: { model.setStepField(stepID, "agent", to: $0.isEmpty ? nil : .string($0)) }
                    ))
                    .textFieldStyle(.plain)
                }
                GlassField(title: "Model") {
                    TextField("Provider default", text: Binding(
                        get: { model.stepField(stepID, "model") ?? "" },
                        set: { model.setStepField(stepID, "model", to: $0.isEmpty ? nil : .string($0)) }
                    ))
                    .textFieldStyle(.plain)
                }
            }
            HStack(alignment: .top, spacing: 16) {
                GlassField(title: "Thought level") {
                    Picker("Thought level", selection: Binding(
                        get: { model.stepField(stepID, "thought_level") ?? "" },
                        set: { model.setStepField(stepID, "thought_level", to: $0.isEmpty ? nil : .string($0)) }
                    )) {
                        Text("Default").tag("")
                        Text("low").tag("low")
                        Text("medium").tag("medium")
                        Text("High").tag("high")
                    }
                    .labelsHidden()
                }
                GlassField(title: "Workdir", monospaced: true) {
                    TextField("workdir (optional)", text: Binding(
                        get: { model.stepField(stepID, "workdir") ?? "" },
                        set: { model.setStepField(stepID, "workdir", to: $0.isEmpty ? nil : .string($0)) }
                    ))
                    .textFieldStyle(.plain)
                }
            }
            HStack(alignment: .top, spacing: 16) {
                GlassNumberField(
                    title: "Timeout seconds",
                    text: model.stepNumber(stepID, "timeout_seconds").map { String(format: "%g", $0) } ?? ""
                ) {
                    model.setStepNumber(stepID, "timeout_seconds", fromText: $0)
                }
                GlassField(title: "On human request") {
                    Picker("Policy", selection: Binding(
                        get: { model.stepField(stepID, "on_human_request") ?? "pause" },
                        set: { model.setStepField(stepID, "on_human_request", to: .string($0)) }
                    )) {
                        Text("Pause").tag("pause")
                        Text("Terminate").tag("terminate")
                    }
                    .labelsHidden()
                }
            }
            GlassField(title: "Configuration") {
                TextField("Step instruction", text: Binding(
                    get: { model.stepField(stepID, "config") ?? "" },
                    set: { model.setStepField(stepID, "config", to: $0.isEmpty ? nil : .string($0)) }
                ), axis: .vertical)
                .textFieldStyle(.plain)
                .lineLimit(3...8)
            }
        }
    }

    // MARK: I/O (settings/10)

    private var io: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 10) {
                GlassSectionHeader(title: "Additional inputs")
                let inputs = model.extraInputs(stepID)
                ForEach(inputs, id: \.self) { key in
                    HStack(spacing: 10) {
                        Image(systemName: "doc.text")
                            .font(.system(size: 12))
                            .foregroundStyle(palette.color(.textSecondary))
                        Text(key)
                            .font(.system(size: 13.5, weight: .medium, design: .monospaced))
                            .foregroundStyle(palette.color(.textPrimary))
                        TextField("title (optional)", text: Binding(
                            get: { model.extraInputTitle(stepID, key: key) },
                            set: { model.setExtraInputTitle(stepID, key: key, title: $0) }
                        ))
                        .font(.system(size: 13))
                        .textFieldStyle(.plain)
                        .foregroundStyle(palette.color(.textSecondary))
                        Button {
                            var updated = inputs
                            updated.removeAll { $0 == key }
                            model.setExtraInputs(stepID, inputs: updated)
                        } label: {
                            Image(systemName: "minus.circle")
                                .foregroundStyle(palette.color(.err))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Remove input \(key)")
                    }
                    .padding(.vertical, 4)
                }
                AddExtraInput(model: model, stepID: stepID, existing: inputs)
            }
            GlassField(title: "Consume") {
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
                    Text("Always").tag("always")
                    Text("Once").tag("once")
                }
                .labelsHidden()
            }
            OutputsEditor(model: model, stepID: stepID, onPendingValidityChange: onPendingValidityChange)
        }
    }

    // MARK: Transition (settings/11)

    private var transition: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 6) {
                GlassSectionHeader(title: "Routing rules")
                Text("Rules are evaluated in order.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
            let rules = model.routingRules(stepID)
            let targets = model.steps.map { $0.id } + ["end", "failed"]
            ForEach(rules.indices, id: \.self) { index in
                RuleRow(
                    model: model,
                    stepID: stepID,
                    index: index,
                    targets: targets,
                    onPendingValidityChange: onPendingValidityChange
                )
            }
            GlassPillButton(title: "Add rule", systemImage: "plus") {
                var updated = rules
                updated.append(.object(["when": .bool(true), "to": targets.first.map { .string($0) } ?? .string("end")]))
                model.setRoutingRules(stepID, rules: updated)
            }
            if rules.isEmpty {
                Text("No routing table — this step is terminal.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
    }

    // MARK: Advanced (settings/12)

    private var advanced: some View {
        RawJSONStepEditor(model: model, stepID: stepID, onPendingValidityChange: onPendingValidityChange)
    }
}

/// One routing rule row (settings/11): the destination picker and the
/// condition line, plus the continue flag and delete. A failed condition
/// parse keeps the previous value.
struct RuleRow: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    let index: Int
    let targets: [String]
    /// Reports this row's pending-editor state to the editor shell: true
    /// while the condition box holds text that cannot be written to the
    /// rule (the shell then guards Save and Close), false once the text is
    /// committed or gone.
    let onPendingValidityChange: (_ key: String, _ invalid: Bool) -> Void

    @State private var whenText: String = ""
    @State private var parseFailed = false

    /// The identity this row reports its pending state under.
    private var validityKey: String { "rule-\(stepID)-\(index)" }

    /// The rule's `continue` flag. The wire shape is a boolean
    /// (templates.md §4.1); a string "true" from an older editor reads as
    /// set too, so a saved rule never displays as off.
    static func continueEnabled(_ rule: JSONValue?) -> Bool {
        guard let flag = rule?.objectValue?["continue"] else { return false }
        if case .bool(let value) = flag {
            return value
        }
        return flag.stringValue == "true"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                Text("Rule \(index + 1) · Destination")
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(palette.color(.textSecondary))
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
                Spacer()
                Toggle("Continue", isOn: Binding(
                    get: { Self.continueEnabled(model.routingRules(stepID)[safe: index]) },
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
                .font(.system(size: 12.5))
                Button {
                    var rules = model.routingRules(stepID)
                    guard index < rules.count else { return }
                    rules.remove(at: index)
                    model.setRoutingRules(stepID, rules: rules)
                } label: {
                    Image(systemName: "trash")
                        .foregroundStyle(palette.color(.err))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Delete rule \(index + 1)")
            }
            GlassField(title: "Condition", monospaced: true) {
                TextField("true | otherwise | [condition, …] (JSON)", text: $whenText)
                    .textFieldStyle(.plain)
                    .onSubmit { applyWhen(silent: false) }
            }
            if parseFailed {
                Text("This is not valid JSON — the rule keeps its previous value.")
                    .font(.system(size: 12))
                    .foregroundStyle(palette.color(.err))
            }
        }
        .padding(12)
        .background(GlassCardBackground(palette: palette))
        .onAppear {
            loadRule()
        }
        .onChange(of: index) { _ in
            loadRule()
        }
        .onChange(of: whenText) { _ in
            // Live commit: a valid condition reaches the rule as it is
            // typed, so saving or leaving the editor never drops it. An
            // invalid draft stays in the box and is reported to the shell.
            applyWhen(silent: true)
        }
        .onDisappear {
            // The row is gone (step switch, rule removal): its pending
            // state no longer exists.
            onPendingValidityChange(validityKey, false)
        }
    }

    private func loadRule() {
        let rule = model.routingRules(stepID)[safe: index]
        let when = rule?.objectValue?["when"]
        whenText = when == nil ? "" : TemplateEditorModel.prettyText(when!)
        parseFailed = false
        onPendingValidityChange(validityKey, false)
    }

    /// Writes the condition box into the rule. `silent` runs from live
    /// typing: a failure only reports the pending state upward, without
    /// flashing the error line at every keystroke.
    private func applyWhen(silent: Bool) {
        let trimmed = whenText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            // "otherwise" semantics: empty text clears an explicit when.
            updateRule { rule in
                var map = rule.objectValue ?? [:]
                map.removeValue(forKey: "when")
                return .object(map)
            }
            parseFailed = false
            onPendingValidityChange(validityKey, false)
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
            onPendingValidityChange(validityKey, false)
            return
        }
        if let parsed = TemplateEditorModel.parseJSON(trimmed) {
            updateRule { rule in
                var map = rule.objectValue ?? [:]
                map["when"] = parsed
                return .object(map)
            }
            parseFailed = false
            onPendingValidityChange(validityKey, false)
        } else {
            if !silent {
                parseFailed = true
            }
            onPendingValidityChange(validityKey, true)
        }
    }

    @Environment(\.skinPalette) private var palette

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

    @Environment(\.skinPalette) private var palette

    var body: some View {
        HStack(spacing: 10) {
            TextField("artifact key (e.g. prepare.step_response)", text: $typed)
                .font(.system(size: 13.5, design: .monospaced))
                .textFieldStyle(.plain)
                .padding(.horizontal, 12)
                .frame(minHeight: 38)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .fill(palette.color(.bgInset))
                )
                .frame(width: 300)
            GlassPillButton(title: "Add input", systemImage: "plus") {
                let key = typed.trimmingCharacters(in: .whitespaces)
                guard !key.isEmpty else { return }
                model.setExtraInputs(stepID, inputs: existing + [key])
                typed = ""
            }
            .disabled(typed.trimmingCharacters(in: .whitespaces).isEmpty)
        }
    }
}

/// The outputs list as a raw JSON editor with Apply — the entry shape
/// (name / format / update_mode / consume) is the server's DSL, so the
/// client edits the JSON and the server validates it. Unapplied but valid
/// text commits when the editor goes away; invalid text is reported to the
/// shell, which guards Save and Close while it exists.
struct OutputsEditor: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    let onPendingValidityChange: (_ key: String, _ invalid: Bool) -> Void

    private let validityKey: String

    init(
        model: TemplateEditorModel,
        stepID: String,
        onPendingValidityChange: @escaping (_ key: String, _ invalid: Bool) -> Void
    ) {
        self.model = model
        self.stepID = stepID
        self.onPendingValidityChange = onPendingValidityChange
        self.validityKey = "outputs-\(stepID)"
    }

    @State private var text = ""
    @State private var loaded = false
    @State private var parseFailed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            GlassSectionHeader(title: "Outputs")
            TextEditor(text: $text)
                .font(.system(size: 12.5, design: .monospaced))
                .frame(minHeight: 90)
                .scrollContentBackground(.hidden)
                .padding(8)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .fill(palette.color(.bgInset))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .strokeBorder(palette.color(.borderSubtle), lineWidth: 1)
                )
            HStack(spacing: 10) {
                GlassPillButton(title: "Add output", systemImage: "plus") {
                    // Appends one empty string entry; the author fills the
                    // shape in the editor above and the server validates it.
                    let outputs = model.step(stepID)?.objectValue?["outputs"]?.arrayValue ?? []
                    model.setStepField(
                        stepID, "outputs",
                        to: .array(outputs + [.object(["name": .string("output\(outputs.count + 1)")])])
                    )
                    load()
                }
                GlassPillButton(title: "Apply", systemImage: "checkmark") {
                    apply()
                }
                .disabled(!loaded)
                if parseFailed {
                    Text("Not a valid JSON list — the previous outputs stay.")
                        .font(.system(size: 12))
                        .foregroundStyle(palette.color(.err))
                }
            }
        }
        .onAppear {
            load()
        }
        .onChange(of: text) { _ in
            reportValidity()
        }
        .onDisappear {
            // Commit whatever is commitable before this editor goes away
            // (tab switch, step switch) so unapplied but valid JSON is not
            // dropped; then the pending state no longer exists.
            commitIfValid()
            onPendingValidityChange(validityKey, false)
        }
    }

    private func load() {
        let outputs = model.step(stepID)?.objectValue?["outputs"] ?? .array([])
        text = TemplateEditorModel.prettyText(outputs)
        loaded = true
        parseFailed = false
        onPendingValidityChange(validityKey, false)
    }

    /// Whether the box currently holds text the model can take.
    private var parseableAsList: Bool {
        guard let parsed = TemplateEditorModel.parseJSON(text),
              case .array = parsed else {
            return false
        }
        return true
    }

    private func reportValidity() {
        let hasText = !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        onPendingValidityChange(validityKey, hasText && !parseableAsList)
    }

    private func commitIfValid() {
        guard parseableAsList else { return }
        if let parsed = TemplateEditorModel.parseJSON(text) {
            model.setStepField(stepID, "outputs", to: parsed)
        }
    }

    private func apply() {
        guard let parsed = TemplateEditorModel.parseJSON(text) else {
            parseFailed = true
            onPendingValidityChange(validityKey, true)
            return
        }
        if case .array = parsed {
            model.setStepField(stepID, "outputs", to: parsed)
            parseFailed = false
            load()
        } else {
            parseFailed = true
            onPendingValidityChange(validityKey, true)
        }
    }

    @Environment(\.skinPalette) private var palette
}

/// The whole-step raw JSON editor with the line-number gutter
/// (settings/12): parse failures keep the text; a successful apply
/// refreshes the structured tabs. Valid unapplied text commits when the
/// editor goes away; invalid text is reported to the shell's Save/Close
/// guard.
struct RawJSONStepEditor: View {
    @ObservedObject var model: TemplateEditorModel
    let stepID: String
    let onPendingValidityChange: (_ key: String, _ invalid: Bool) -> Void

    private let validityKey: String

    init(
        model: TemplateEditorModel,
        stepID: String,
        onPendingValidityChange: @escaping (_ key: String, _ invalid: Bool) -> Void
    ) {
        self.model = model
        self.stepID = stepID
        self.onPendingValidityChange = onPendingValidityChange
        self.validityKey = "raw-\(stepID)"
    }

    @State private var text = ""
    @State private var loaded = false
    @State private var parseFailed = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 0) {
                // The static gutter: one number per line of the text.
                VStack(alignment: .trailing, spacing: 2) {
                    ForEach(0..<max(1, text.lineCount), id: \.self) { line in
                        Text(String(line + 1))
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(palette.color(.textDim))
                    }
                    Spacer(minLength: 0)
                }
                .padding(.top, 10)
                .padding(.horizontal, 10)
                .frame(width: 40)
                .background(palette.color(.bgInset))
                TextEditor(text: $text)
                    .font(.system(size: 12.5, design: .monospaced))
                    .frame(minHeight: 240)
                    .scrollContentBackground(.hidden)
                    .padding(8)
            }
            .frame(maxWidth: 640, alignment: .leading)
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .strokeBorder(palette.color(.borderSubtle), lineWidth: 1)
            )
            HStack(spacing: 10) {
                GlassPillButton(title: "Apply", systemImage: "checkmark") {
                    apply()
                }
                .disabled(!loaded)
                if parseFailed {
                    Text("Not valid JSON — the step keeps its previous value.")
                        .font(.system(size: 12))
                        .foregroundStyle(palette.color(.err))
                }
            }
        }
        .onAppear {
            load()
        }
        .onChange(of: text) { _ in
            reportValidity()
        }
        .onDisappear {
            commitIfValid()
            onPendingValidityChange(validityKey, false)
        }
    }

    private func load() {
        guard let step = model.step(stepID) else { return }
        text = TemplateEditorModel.prettyText(step)
        loaded = true
        parseFailed = false
        onPendingValidityChange(validityKey, false)
    }

    /// Whether the box currently holds an object the step can take.
    private var parseableAsObject: Bool {
        guard let parsed = TemplateEditorModel.parseJSON(text),
              case .object = parsed else {
            return false
        }
        return true
    }

    private func reportValidity() {
        let hasText = !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        onPendingValidityChange(validityKey, hasText && !parseableAsObject)
    }

    private func commitIfValid() {
        guard parseableAsObject, let parsed = TemplateEditorModel.parseJSON(text),
              case .object(let map) = parsed else {
            return
        }
        guard var stepsMap = model.body.objectValue?["steps"]?.objectValue else { return }
        stepsMap[stepID] = .object(map)
        model.setTemplateField("steps", to: .object(stepsMap))
    }

    private func apply() {
        guard let parsed = TemplateEditorModel.parseJSON(text),
              case .object(let map) = parsed else {
            parseFailed = true
            onPendingValidityChange(validityKey, true)
            return
        }
        guard var stepsMap = model.body.objectValue?["steps"]?.objectValue else { return }
        stepsMap[stepID] = .object(map)
        model.setTemplateField("steps", to: .object(stepsMap))
        parseFailed = false
        load()
    }
}

private extension String {
    /// The number of lines for the gutter (a trailing newline still opens
    /// one line).
    var lineCount: Int {
        components(separatedBy: "\n").count
    }
}
