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

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Image(systemName: "exclamationmark.bubble.fill")
                    .foregroundStyle(palette.color(.warn))
                Text(request.title.isEmpty ? "Waiting for your answer" : request.title)
                    .font(.subheadline.weight(.semibold))
                Spacer()
            }
            if !request.description.isEmpty {
                Text(request.description)
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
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
                .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 8))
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
        // The palette has no soft warn token, so the wash and its border
        // keep their original opacity over the warn color.
        .background(palette.color(.warn).opacity(0.10), in: RoundedRectangle(cornerRadius: 12))
        .overlay(
            RoundedRectangle(cornerRadius: 12)
                .stroke(palette.color(.warn).opacity(0.35), lineWidth: 1)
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
    @State private var selections: [Set<String>]
    /// Free-text per question (and the single-question answer text).
    @State private var texts: [String]
    /// The answer page shows one question at a time. Moving backward and
    /// forward keeps the entries for every question in these state arrays.
    @State private var currentQuestionIndex = 0
    /// True while a submit or decline request is in flight; the buttons
    /// lock so one tap sends one request.
    @State private var isSubmitting = false
    /// Failure reason from the last submission, shown inline.
    @State private var submitError: String?

    @Environment(\.skinPalette) private var palette

    init(
        turn: Turn,
        request: WaitingRequest,
        onSubmit: @escaping (PublishModels.HumanInputBody) async -> Bool,
        onDecline: @escaping () async -> Bool
    ) {
        self.turn = turn
        self.request = request
        self.onSubmit = onSubmit
        self.onDecline = onDecline
        // The per-question arrays start filled: the first body evaluation
        // (the Submit button's state, the question rows) can run before
        // onAppear ever fires, and indexing into empty arrays would crash.
        let questions = HumanRequestAnswer.questions(of: request)
        let entries = HumanRequestAnswer.initialEntries(for: questions)
        _selections = State(initialValue: entries.selections)
        _texts = State(initialValue: entries.texts)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    if request.isMultiQuestion {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Question \(currentQuestionIndex + 1) of \(questions.count)")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(palette.color(.accent))
                            if !currentQuestion.header.isEmpty {
                                Text(currentQuestion.header)
                                    .font(.caption.monospaced())
                                    .foregroundStyle(palette.color(.textSecondary))
                            }
                        }
                    }

                    questionContent(currentQuestion, index: currentQuestionIndex)

                    if let submitError {
                        Label(submitError, systemImage: "exclamationmark.triangle.fill")
                            .font(.footnote)
                            .foregroundStyle(palette.color(.err))
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 20)
            }
            .navigationTitle("Human request")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") { dismiss() }
                }
            }
            .safeAreaInset(edge: .bottom) {
                answerActions
            }
        }
    }

    private var answerActions: some View {
        HStack(spacing: 12) {
            if request.kind == "question" {
                Button(request.isMultiQuestion ? "Decline batch" : "Decline", role: .destructive) {
                    Task { await decline() }
                }
                .disabled(isSubmitting)
            }

            Spacer(minLength: 8)

            if currentQuestionIndex > 0 {
                Button("Previous") {
                    currentQuestionIndex -= 1
                }
                .disabled(isSubmitting)
            }

            if currentQuestionIndex < questions.count - 1 {
                Button("Next question") {
                    currentQuestionIndex += 1
                }
                .buttonStyle(.borderedProminent)
                .disabled(isSubmitting || !isCurrentQuestionComplete)
            } else {
                Button(request.isMultiQuestion ? "Submit answers" : "Submit answer") {
                    Task { await submit() }
                }
                .buttonStyle(.borderedProminent)
                .disabled(isSubmitting || !isComplete)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(.ultraThinMaterial)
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
        HumanRequestAnswer.questions(of: request)
    }

    private var currentQuestion: RequestQuestion {
        questions[currentQuestionIndex]
    }

    /// Every question needs a choice or a text entry before submit. The
    /// count check guards the rendering order — the arrays are initialized
    /// filled, but this stays safe if a question list ever changed in place.
    private var isComplete: Bool {
        guard selections.count == questions.count, texts.count == questions.count else {
            return false
        }
        return questions.enumerated().allSatisfy { index, question in
            !selections[index].isEmpty || !texts[index].trimmingCharacters(in: .whitespaces).isEmpty
        }
    }

    private var isCurrentQuestionComplete: Bool {
        guard selections.indices.contains(currentQuestionIndex),
              texts.indices.contains(currentQuestionIndex) else {
            return false
        }
        return !selections[currentQuestionIndex].isEmpty
            || !texts[currentQuestionIndex].trimmingCharacters(in: .whitespaces).isEmpty
    }

    @ViewBuilder
    private func questionContent(_ question: RequestQuestion, index: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if !request.isMultiQuestion, !request.title.isEmpty {
                Text(request.title)
                    .font(.title3.weight(.semibold))
            }
            Text(question.question)
                .font(.subheadline)
                .foregroundStyle(palette.color(.textSecondary))
            if !question.options.isEmpty {
                Text(question.multiSelect == true ? "Select all that apply" : "Select one or write an answer")
                    .font(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            ForEach(question.options, id: \.self) { option in
                Button {
                    selections[index] = HumanRequestAnswer.selection(
                        afterTapping: option,
                        for: question,
                        current: selections[index]
                    )
                } label: {
                    optionLabel(question: question, option: option, selected: selections[index].contains(option))
                }
                .buttonStyle(.plain)
            }

            Text(question.options.isEmpty ? "Your answer" : "Additional context (optional)")
                .font(.subheadline.weight(.semibold))
                .padding(.top, 12)
            TextField(
                question.options.isEmpty ? "Write your answer" : "Add context or write your own answer",
                text: Binding(get: { texts[index] }, set: { texts[index] = $0 }),
                axis: .vertical
            )
            .textFieldStyle(.roundedBorder)
            .lineLimit(3...6)
        }
        .padding(.vertical, 2)
    }

    private func optionLabel(question: RequestQuestion, option: String, selected: Bool) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: selectionSymbol(for: question, selected: selected))
                .foregroundStyle(selected ? palette.color(.accent) : palette.color(.textSecondary))
            VStack(alignment: .leading, spacing: 2) {
                Text(option)
                if let detail = question.detail(for: option) {
                    Text(detail)
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
            }
            Spacer()
        }
        .contentShape(Rectangle())
        .padding(8)
        .background(
            selected ? palette.color(.accent).opacity(0.10) : Color.clear,
            in: RoundedRectangle(cornerRadius: 10)
        )
    }

    private func selectionSymbol(for question: RequestQuestion, selected: Bool) -> String {
        if question.multiSelect == true {
            return selected ? "checkmark.square.fill" : "square"
        }
        return selected ? "largecircle.fill.circle" : "circle"
    }

    private func buildBody() -> PublishModels.HumanInputBody {
        HumanRequestAnswer.buildBody(
            questions: questions, selections: selections, texts: texts
        )
    }
}

/// The wire body for an agent answer (api.md §4.2f), built from the sheet's
/// per-question entries. Declared verdicts never reach here (the banner
/// submits them directly): this covers the single-question forms — choice
/// with an optional supplement, or free text for option-less questions —
/// and the multi-question `answers` array in question order.
enum HumanRequestAnswer {
    /// The request's questions: the `questions` array when present, or the
    /// single question synthesized from the request's own fields (older
    /// servers and plain asks carry no questions array).
    static func questions(of request: WaitingRequest) -> [RequestQuestion] {
        request.questions ?? [RequestQuestion(
            header: request.title,
            question: request.description,
            options: request.options,
            multiSelect: nil,
            optionDetails: nil
        )]
    }

    /// The empty per-question entries, one per question. The sheet starts
    /// with these so its first rendering can index by question safely.
    static func initialEntries(
        for questions: [RequestQuestion]
    ) -> (selections: [Set<String>], texts: [String]) {
        (questions.map { _ in [] }, questions.map { _ in "" })
    }

    /// Applies one option tap according to the question declaration. A
    /// single-choice question replaces its earlier choice. A multi-select
    /// question adds an unselected option or removes a selected option.
    static func selection(
        afterTapping option: String,
        for question: RequestQuestion,
        current: Set<String>
    ) -> Set<String> {
        guard question.multiSelect == true else { return [option] }
        var updated = current
        if updated.contains(option) {
            updated.remove(option)
        } else {
            updated.insert(option)
        }
        return updated
    }

    /// `selections` and `texts` hold one entry per question. Multi-select
    /// choices are written in the question's declared option order so the
    /// same selection always produces the same request body.
    static func buildBody(
        questions: [RequestQuestion],
        selections: [Set<String>],
        texts: [String]
    ) -> PublishModels.HumanInputBody {
        func choiceValue(for question: RequestQuestion, _ picked: Set<String>) -> PublishModels.HumanInputBody.AgentChoiceValue? {
            let ordered = question.options.filter { picked.contains($0) }
            guard let option = ordered.first else { return nil }
            return question.multiSelect == true
                ? .multiple(ordered)
                : .single(option)
        }
        if questions.count >= 2 {
            let answers: [PublishModels.HumanInputBody.AgentAnswer] = questions.enumerated().map { index, question in
                let choice = choiceValue(for: question, selections[index])
                let text = texts[index].trimmingCharacters(in: .whitespaces)
                return PublishModels.HumanInputBody.AgentAnswer(
                    choice: choice,
                    text: text.isEmpty && choice != nil ? nil : text
                )
            }
            return .agentAnswers(answers)
        }
        let question = questions[0]
        let text = texts[0].trimmingCharacters(in: .whitespaces)
        guard let choice = choiceValue(for: question, selections[0]) else {
            return .agentText(text)
        }
        return .agentChoice(choice: choice, text: text.isEmpty ? nil : text)
    }
}
