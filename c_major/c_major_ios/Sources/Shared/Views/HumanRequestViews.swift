import SwiftUI

/// The waiting-request banner above the input area. Two forms:
/// - declared verdict waits: the options are buttons right in the banner;
/// - agent questions (and everything else): a tap opens the answer sheet
///   (iPhone) or expands the inline area (Phase 4 refines the Pad layout).
struct HumanRequestBanner: View {
    let turn: Turn
    let request: WaitingRequest
    let busy: Bool
    let onVerdict: (String) -> Void
    let onOpenSheet: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Image(systemName: "exclamationmark.bubble.fill")
                    .foregroundStyle(.orange)
                Text(request.title.isEmpty ? "Waiting for your answer" : request.title)
                    .font(.subheadline.weight(.semibold))
                Spacer()
            }
            if !request.description.isEmpty {
                Text(request.description)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            // Inputs snapshot of a declared wait: shown right here so the
            // user can answer without scrolling through the timeline.
            ForEach(request.inputs ?? []) { input in
                VStack(alignment: .leading, spacing: 2) {
                    Text(input.promptTitle ?? input.name)
                        .font(.caption.weight(.semibold))
                    Text(input.content)
                        .font(.footnote)
                        .textSelection(.enabled)
                }
                .padding(8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
            }
            if request.kind == "verdict" && request.isVerdictPhase {
                // Declared verdict wait: one button per option. Declared
                // text waits never reach this banner (the input area takes
                // over); agent questions open the answer sheet below.
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(request.options, id: \.self) { option in
                        Button {
                            onVerdict(option)
                        } label: {
                            Text(option)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.vertical, 10)
                                .padding(.horizontal, 12)
                        }
                        .buttonStyle(.bordered)
                        .disabled(busy)
                    }
                }
            } else {
                Button(action: onOpenSheet) {
                    Label("Answer", systemImage: "text.bubble")
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                }
                .buttonStyle(.borderedProminent)
            }
        }
        .padding(12)
        .background(Color.orange.opacity(0.10), in: RoundedRectangle(cornerRadius: 12))
        .overlay(
            RoundedRectangle(cornerRadius: 12)
                .stroke(Color.orange.opacity(0.35), lineWidth: 1)
        )
    }
}

/// The full answer page for agent questions: per-question entries (api.md
/// §4.2f), single or multi select with option descriptions, per-question
/// free text, decline, and the single-question free-text answer path.
///
/// Submit and decline wait for the request result: the page closes only on
/// success, so a failed submission keeps every selection and typed text for
/// a retry (design: errors never clear unsubmitted input).
struct HumanRequestSheet: View {
    let turn: Turn
    let request: WaitingRequest
    let onSubmit: (PublishModels.HumanInputBody) async -> Bool
    let onDecline: () async -> Bool
    @Environment(\.dismiss) private var dismiss

    /// Selected options per question index (single questions hold one).
    @State private var selections: [Set<String>] = []
    /// Free-text per question (and the single-question answer text).
    @State private var texts: [String] = []
    /// True while a submit or decline request is in flight; the buttons
    /// lock so one tap sends one request.
    @State private var isSubmitting = false
    /// Failure reason from the last submission, shown inline.
    @State private var submitError: String?

    var body: some View {
        NavigationStack {
            Form {
                if request.isMultiQuestion {
                    ForEach(Array(questions.enumerated()), id: \.offset) { index, question in
                        Section {
                            questionContent(question, index: index)
                        } header: {
                            Text(question.header.isEmpty ? "Question \(index + 1)" : question.header)
                        }
                    }
                } else {
                    Section {
                        questionContent(singleQuestion, index: 0)
                    } header: {
                        Text(request.title.isEmpty ? "Question" : request.title)
                    } footer: {
                        if !request.description.isEmpty {
                            Text(request.description)
                        }
                    }
                }
                if let submitError {
                    Section {
                        Label(submitError, systemImage: "exclamationmark.triangle.fill")
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }
                if request.kind == "question" {
                    Section {
                        Button(role: .destructive) {
                            Task { await decline() }
                        } label: {
                            Label("Decline — continue with the recommended answer", systemImage: "hand.raised")
                        }
                        .disabled(isSubmitting)
                    } footer: {
                        Text("Declining tells the agent to proceed with its recommended answer.")
                    }
                }
            }
            .navigationTitle("Human request")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Submit") {
                        Task { await submit() }
                    }
                    .disabled(isSubmitting || !isComplete)
                }
            }
            .onAppear {
                if selections.isEmpty {
                    selections = questions.map { question in
                        question.multiSelect == true ? [] : []
                    }
                    texts = questions.map { _ in "" }
                }
            }
        }
    }

    private func submit() async {
        guard !isSubmitting else { return }
        isSubmitting = true
        defer { isSubmitting = false }
        let success = await onSubmit(buildBody())
        if success {
            dismiss()
        } else {
            // Keep every selection and text; the console surfaces the
            // server's reason in its own bar as well.
            submitError = "The answer was not accepted. Your entries are kept — try again."
        }
    }

    private func decline() async {
        guard !isSubmitting else { return }
        isSubmitting = true
        defer { isSubmitting = false }
        let success = await onDecline()
        if success {
            dismiss()
        } else {
            submitError = "Declining did not go through. Try again."
        }
    }

    private var questions: [RequestQuestion] {
        request.questions ?? [RequestQuestion(
            header: request.title,
            question: request.description,
            options: request.options,
            multiSelect: nil,
            optionDetails: nil
        )]
    }

    private var singleQuestion: RequestQuestion {
        questions[0]
    }

    /// Every question needs a choice or a text entry before submit.
    private var isComplete: Bool {
        questions.enumerated().allSatisfy { index, question in
            !selections[index].isEmpty || !texts[index].trimmingCharacters(in: .whitespaces).isEmpty
        }
    }

    @ViewBuilder
    private func questionContent(_ question: RequestQuestion, index: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(question.question)
                .font(.subheadline)
            if question.multiSelect == true {
                ForEach(question.options, id: \.self) { option in
                    Button {
                        toggle(selections: &selections[index], option: option)
                    } label: {
                        optionLabel(question: question, option: option, selected: selections[index].contains(option))
                    }
                    .buttonStyle(.plain)
                }
            } else {
                ForEach(question.options, id: \.self) { option in
                    Button {
                        selections[index] = [option]
                    } label: {
                        optionLabel(question: question, option: option, selected: selections[index].contains(option))
                    }
                    .buttonStyle(.plain)
                }
            }
            // Free text: for option-less questions the answer itself, for
            // option questions an optional supplement.
            TextField(
                question.options.isEmpty ? "Your answer" : "Optional supplement",
                text: Binding(get: { texts[index] }, set: { texts[index] = $0 }),
                axis: .vertical
            )
            .textFieldStyle(.roundedBorder)
        }
        .padding(.vertical, 2)
    }

    private func optionLabel(question: RequestQuestion, option: String, selected: Bool) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: question.multiSelect == true
                ? (selected ? "checkmark.square.fill" : "square")
                : (selected ? "largecircle.fill.circle" : "circle"))
                .foregroundStyle(selected ? Color.accentColor : Color.secondary)
            VStack(alignment: .leading, spacing: 2) {
                Text(option)
                if let detail = question.detail(for: option) {
                    Text(detail)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            Spacer()
        }
        .contentShape(Rectangle())
        .padding(.vertical, 2)
    }

    private func toggle(selections: inout Set<String>, option: String) {
        if selections.contains(option) {
            selections.remove(option)
        } else {
            selections.insert(option)
        }
    }

    /// Builds the submit body per the waiting matrix (api.md §4.2d/§4.2f):
    /// declared verdicts go through the banner, so this sheet submits
    /// agent answers only — single choice (+ optional text), free text, or
    /// per-question answers.
    private func buildBody() -> PublishModels.HumanInputBody {
        if request.isMultiQuestion {
            let answers: [PublishModels.HumanInputBody.AgentAnswer] = questions.enumerated().map { index, question in
                let choice: PublishModels.HumanInputBody.AgentChoiceValue?
                if selections[index].isEmpty {
                    choice = nil
                } else if question.multiSelect == true {
                    choice = .multiple(Array(selections[index]))
                } else {
                    choice = .single(selections[index].first ?? "")
                }
                let text = texts[index].trimmingCharacters(in: .whitespaces)
                return PublishModels.HumanInputBody.AgentAnswer(
                    choice: choice, text: text.isEmpty && choice != nil ? nil : text
                )
            }
            return .agentAnswers(answers)
        }
        let question = singleQuestion
        let text = texts[0].trimmingCharacters(in: .whitespaces)
        if selections[0].isEmpty {
            return .agentText(text)
        }
        let choice: PublishModels.HumanInputBody.AgentChoiceValue =
            question.multiSelect == true ? .multiple(Array(selections[0])) : .single(selections[0].first ?? "")
        return .agentChoice(choice: choice, text: text.isEmpty ? nil : text)
    }
}
