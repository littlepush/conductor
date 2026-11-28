import SwiftUI

enum HumanRequestBannerLayout {
    static let compactPadHeight: CGFloat = 50
    static let compactPadButtonWidth: CGFloat = 88

    static func usesCompactPadSummary(
        isPad: Bool,
        totalWidth: CGFloat,
        horizontalSizeClassIsCompact: Bool,
        isVerdictPhase: Bool
    ) -> Bool {
        isPad
            && !isVerdictPhase
            && !PadShellMetrics.prefersThreeColumns(
                totalWidth: totalWidth,
                horizontalSizeClassIsCompact: horizontalSizeClassIsCompact
            )
    }

    static func usesInlineVerdictSummary(
        isPad: Bool,
        totalWidth: CGFloat,
        horizontalSizeClassIsCompact: Bool,
        isVerdictPhase: Bool
    ) -> Bool {
        isPad
            && isVerdictPhase
            && PadShellMetrics.prefersThreeColumns(
                totalWidth: totalWidth,
                horizontalSizeClassIsCompact: horizontalSizeClassIsCompact
            )
    }
}

enum HumanRequestAnswerLayout {
    static let optionMinimumTapHeight: CGFloat = 44
}

/// The waiting-request banner below the session header. Two forms:
/// - declared verdict waits: the options are buttons right in the banner;
/// - agent questions: a tap opens the answer sheet. A narrow iPad uses the
///   single-row summary from the compact Campus design.
struct HumanRequestBanner: View {
    let turn: Turn
    let request: WaitingRequest
    let busy: Bool
    let workspaceWidth: CGFloat
    let onVerdict: (String) -> Void
    let onOpenSheet: () -> Void

    @Environment(\.skinPalette) private var palette
    @Environment(\.horizontalSizeClass) private var horizontalSizeClass

    @ViewBuilder
    var body: some View {
        if usesInlineVerdictSummary {
            inlineVerdictSummary
                .padding(.horizontal, 24)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, minHeight: 75)
                .background(palette.color(.selectedBackground))
        } else {
            if usesCompactPadSummary {
                compactPadSummary
                    .padding(.horizontal, 12)
                    .frame(maxWidth: .infinity, minHeight: HumanRequestBannerLayout.compactPadHeight)
                    .background(
                        palette.color(.waiting).opacity(0.08),
                        in: RoundedRectangle(cornerRadius: 12)
                    )
            } else {
                detailedSummary
                    .padding(12)
                    // The palette has no soft warn token, so the wash and
                    // border keep their original opacity over the warn color.
                    .background(palette.color(.warn).opacity(0.10), in: RoundedRectangle(cornerRadius: 12))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12)
                            .stroke(palette.color(.warn).opacity(0.35), lineWidth: 1)
                    )
            }
        }
    }

    private var usesCompactPadSummary: Bool {
        HumanRequestBannerLayout.usesCompactPadSummary(
            isPad: UIDevice.current.userInterfaceIdiom == .pad,
            totalWidth: workspaceWidth,
            horizontalSizeClassIsCompact: horizontalSizeClass == .compact,
            isVerdictPhase: request.kind == "verdict" && request.isVerdictPhase
        )
    }

    private var usesInlineVerdictSummary: Bool {
        HumanRequestBannerLayout.usesInlineVerdictSummary(
            isPad: UIDevice.current.userInterfaceIdiom == .pad,
            totalWidth: workspaceWidth,
            horizontalSizeClassIsCompact: horizontalSizeClass == .compact,
            isVerdictPhase: request.kind == "verdict" && request.isVerdictPhase
        )
    }

    private var inlineVerdictSummary: some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 8) {
                    Image(systemName: "exclamationmark.bubble.fill")
                        .foregroundStyle(palette.color(.warn))
                    Text(request.title.isEmpty ? "Waiting for your answer" : request.title)
                        .font(.subheadline.weight(.semibold))
                    if let requestID = request.requestID, !requestID.isEmpty {
                        Text(requestID)
                            .font(.caption.monospaced())
                            .foregroundStyle(palette.color(.metadataText))
                    }
                }
                if !request.description.isEmpty {
                    Text(request.description)
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            verdictButtons(inline: true)
        }
    }

    private var compactPadSummary: some View {
        HStack(spacing: 10) {
            Image(systemName: "hand.raised.fill")
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.waiting))
            Text(request.title.isEmpty ? "Waiting for your answer" : request.title)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(palette.color(.textPrimary))
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            CampusButton(
                title: "Answer",
                systemImage: nil,
                style: .secondary,
                action: onOpenSheet
            )
            .frame(width: HumanRequestBannerLayout.compactPadButtonWidth)
            .disabled(busy)
        }
    }

    private var detailedSummary: some View {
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
                verdictButtons(inline: false)
            } else {
                Button(action: onOpenSheet) {
                    Label("Answer", systemImage: "text.bubble")
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 10)
                }
                .buttonStyle(.borderedProminent)
                .disabled(busy)
            }
        }
    }

    private func verdictButtons(inline: Bool) -> some View {
        LazyVGrid(
            columns: Array(
                repeating: GridItem(.flexible(), spacing: 8),
                count: min(request.options.count, 2)
            ),
            spacing: 8
        ) {
            ForEach(Array(request.options.enumerated()), id: \.element) { index, option in
                Button {
                    onVerdict(option)
                } label: {
                    Text(option)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(
                            index == 0
                                ? palette.color(.primaryActionText)
                                : palette.color(.primaryText)
                        )
                        .frame(maxWidth: .infinity, minHeight: inline ? 34 : 44)
                        .padding(.horizontal, 12)
                        .background(
                            index == 0
                                ? palette.color(.primaryActionTop)
                                : palette.color(.controlBackground),
                            in: RoundedRectangle(cornerRadius: 7)
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 7)
                                .stroke(palette.color(.borderSubtle), lineWidth: 1)
                        )
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(busy)
            }
        }
        // Campus iPad uses two 104 pt controls with an 8 pt gap.
        .frame(width: inline ? 216 : nil)
    }
}

/// Identifies one waiting job while its answer is still editable. Content
/// updates for that job keep the draft; a new job or phase starts a new one.
struct HumanRequestDraftKey: Hashable {
    let turnID: String
    let jobID: String?
    let waitKind: String
    let requestID: String?
    let phase: String?
    private let requestIdentity: String

    init(
        turnID: String,
        jobID: String? = nil,
        waitKind: String?,
        request: WaitingRequest
    ) {
        self.turnID = turnID
        self.jobID = jobID
        self.waitKind = waitKind ?? ""
        requestID = request.usableRequestID
        phase = request.phase
        requestIdentity = request.editableIdentityKey
    }

    static func == (lhs: HumanRequestDraftKey, rhs: HumanRequestDraftKey) -> Bool {
        guard lhs.turnID == rhs.turnID,
              lhs.jobID == rhs.jobID,
              lhs.waitKind == rhs.waitKind,
              lhs.requestID == rhs.requestID,
              lhs.phase == rhs.phase else { return false }
        if lhs.jobID == nil, lhs.requestID == nil {
            return lhs.requestIdentity == rhs.requestIdentity
        }
        return true
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(turnID)
        hasher.combine(jobID)
        hasher.combine(waitKind)
        hasher.combine(requestID)
        hasher.combine(phase)
        if jobID == nil, requestID == nil {
            hasher.combine(requestIdentity)
        }
    }

    /// The first turn frame can expose a wait before its job frame arrives.
    /// Adding that job id must not discard entries for the same request.
    func canPromote(to other: HumanRequestDraftKey) -> Bool {
        jobID == nil
            && other.jobID != nil
            && turnID == other.turnID
            && waitKind == other.waitKind
            && requestID == other.requestID
            && phase == other.phase
            && (requestID != nil || requestIdentity == other.requestIdentity)
    }
}

/// Unsubmitted entries for one waiting request. The console owns this value
/// so closing and reopening the answer page does not discard user input.
struct HumanRequestDraft: Equatable {
    let key: HumanRequestDraftKey
    var selections: [Set<String>]
    var texts: [String]
    var currentQuestionIndex: Int

    static func prepared(
        key: HumanRequestDraftKey,
        questions: [RequestQuestion],
        existing: HumanRequestDraft?
    ) -> HumanRequestDraft {
        if let existing,
           (existing.key == key || existing.key.canPromote(to: key)),
           existing.selections.count == questions.count,
           existing.texts.count == questions.count,
           questions.indices.contains(existing.currentQuestionIndex) {
            return HumanRequestDraft(
                key: key,
                selections: existing.selections,
                texts: existing.texts,
                currentQuestionIndex: existing.currentQuestionIndex
            )
        }
        let entries = HumanRequestAnswer.initialEntries(for: questions)
        return HumanRequestDraft(
            key: key,
            selections: entries.selections,
            texts: entries.texts,
            currentQuestionIndex: 0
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
    let onClose: () -> Void

    /// The console retains this value while the same request is waiting.
    @Binding private var draft: HumanRequestDraft
    /// True while a submit or decline request is in flight; the buttons
    /// lock so one tap sends one request.
    @State private var isSubmitting = false
    /// Failure reason from the last submission, shown inline.
    @State private var submitError: String?

    @Environment(\.skinPalette) private var palette

    init(
        turn: Turn,
        request: WaitingRequest,
        draft: Binding<HumanRequestDraft>,
        onSubmit: @escaping (PublishModels.HumanInputBody) async -> Bool,
        onDecline: @escaping () async -> Bool,
        onClose: @escaping () -> Void
    ) {
        self.turn = turn
        self.request = request
        _draft = draft
        self.onSubmit = onSubmit
        self.onDecline = onDecline
        self.onClose = onClose
    }

    var body: some View {
        GeometryReader { geometry in
            VStack(spacing: 0) {
                requestHeader
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        questionContent(currentQuestion, index: draft.currentQuestionIndex)

                        if let submitError {
                            Label(submitError, systemImage: "exclamationmark.triangle.fill")
                                .font(.footnote)
                                .foregroundStyle(palette.color(.err))
                        }
                    }
                    .frame(maxWidth: contentMaxWidth)
                    .padding(.horizontal, contentHorizontalPadding)
                    .padding(.vertical, 16)
                    .frame(maxWidth: .infinity)
                }
                answerActions
            }
            .frame(width: geometry.size.width, height: geometry.size.height)
            .background(palette.color(.contentBackground))
        }
    }

    private var requestHeader: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text("Human request")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                CampusButton(
                    title: "Close",
                    systemImage: "xmark",
                    style: .quiet,
                    action: onClose
                )
            }
            HStack(spacing: 12) {
                if request.isMultiQuestion {
                    Text("Question \(draft.currentQuestionIndex + 1) of \(questions.count)")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.color(.activeText))
                }
                if !requestMetadata.isEmpty {
                    Text(requestMetadata)
                        .font(.caption.monospaced())
                        .foregroundStyle(palette.color(.metadataText))
                }
            }
        }
        .padding(.horizontal, headerHorizontalPadding)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: 66, alignment: .leading)
        .background(palette.color(.selectedBackground))
    }

    private var requestMetadata: String {
        [request.requestID, turn.agent]
            .compactMap { value in
                guard let value, !value.isEmpty else { return nil }
                return value
            }
            .joined(separator: "  /  ")
    }

    private var isPad: Bool {
        UIDevice.current.userInterfaceIdiom == .pad
    }

    private var headerHorizontalPadding: CGFloat {
        isPad ? 28 : 16
    }

    private var contentHorizontalPadding: CGFloat {
        isPad ? 38 : 16
    }

    /// Campus uses a 632 pt answer column in the 756 pt iPad workspace.
    /// The 38 pt minimum inset gives the 600 pt layout its measured width.
    private var contentMaxWidth: CGFloat? {
        isPad ? 632 : nil
    }

    private var answerActions: some View {
        CampusWrappingActionGroup(horizontalSpacing: 12, verticalSpacing: 8) {
            if request.kind == "question" {
                CampusButton(
                    title: request.isMultiQuestion ? "Decline batch" : "Decline",
                    systemImage: "xmark",
                    role: .destructive,
                    style: .quiet
                ) {
                    Task { await decline() }
                }
                .disabled(isSubmitting)
            }

            if draft.currentQuestionIndex > 0 {
                CampusButton(
                    title: "Previous",
                    systemImage: "chevron.left",
                    style: .quiet
                ) {
                    draft.currentQuestionIndex -= 1
                }
                .disabled(isSubmitting)
            }

            if draft.currentQuestionIndex < questions.count - 1 {
                primaryAction(
                    "Next question",
                    disabled: isSubmitting || !isCurrentQuestionComplete
                ) {
                    draft.currentQuestionIndex += 1
                }
            } else {
                primaryAction(
                    request.isMultiQuestion ? "Submit answers" : "Submit answer",
                    disabled: isSubmitting || !isComplete
                ) {
                    Task { await submit() }
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .frame(maxWidth: 700)
        .frame(maxWidth: .infinity)
        .background(palette.color(.navigationBackground))
    }

    private func primaryAction(
        _ title: String,
        disabled: Bool,
        action: @escaping () -> Void
    ) -> some View {
        CampusButton(
            title: title,
            systemImage: "checkmark",
            style: .primary,
            action: action
        )
        .disabled(disabled)
    }

    private func submit() async {
        guard !isSubmitting else { return }
        isSubmitting = true
        defer { isSubmitting = false }
        let success = await onSubmit(buildBody())
        if success {
            onClose()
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
            onClose()
        } else {
            submitError = "Declining did not go through. Try again."
        }
    }

    private var questions: [RequestQuestion] {
        HumanRequestAnswer.questions(of: request)
    }

    private var currentQuestion: RequestQuestion {
        questions[draft.currentQuestionIndex]
    }

    /// Every question needs a choice or a text entry before submit. The
    /// count check guards the rendering order — the arrays are initialized
    /// filled, but this stays safe if a question list ever changed in place.
    private var isComplete: Bool {
        guard draft.selections.count == questions.count,
              draft.texts.count == questions.count else {
            return false
        }
        return questions.enumerated().allSatisfy { index, question in
            HumanRequestAnswer.isQuestionComplete(
                question: question,
                selection: draft.selections[index],
                text: draft.texts[index],
                allowsTextOnly: request.kind == "question"
            )
        }
    }

    private var isCurrentQuestionComplete: Bool {
        guard draft.selections.indices.contains(draft.currentQuestionIndex),
              draft.texts.indices.contains(draft.currentQuestionIndex) else {
            return false
        }
        return HumanRequestAnswer.isQuestionComplete(
            question: currentQuestion,
            selection: draft.selections[draft.currentQuestionIndex],
            text: draft.texts[draft.currentQuestionIndex],
            allowsTextOnly: request.kind == "question"
        )
    }

    @ViewBuilder
    private func questionContent(_ question: RequestQuestion, index: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if !questionTitle.isEmpty {
                Text(questionTitle)
                    .font(.title3.weight(.semibold))
            }
            Text(question.question)
                .font(.subheadline)
                .foregroundStyle(palette.color(.textSecondary))
            if !question.options.isEmpty {
                Text(selectionInstruction(for: question))
                    .font(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            ForEach(question.options, id: \.self) { option in
                Button {
                    draft.selections[index] = HumanRequestAnswer.selection(
                        afterTapping: option,
                        for: question,
                        current: draft.selections[index]
                    )
                } label: {
                    optionLabel(
                        question: question,
                        option: option,
                        selected: draft.selections[index].contains(option)
                    )
                }
                .buttonStyle(.plain)
            }

            CampusField(
                title: question.options.isEmpty
                    ? "Your answer" : "Additional context (optional)"
            ) {
                TextField(
                    answerPlaceholder(for: question),
                    text: Binding(
                        get: { draft.texts[index] },
                        set: { draft.texts[index] = $0 }
                    ),
                    axis: .vertical
                )
                .textFieldStyle(.plain)
                .lineLimit(1...6)
                .frame(minHeight: 66, alignment: .topLeading)
            }
            .padding(.top, 12)
        }
        .padding(.vertical, 2)
    }

    private var questionTitle: String {
        if !currentQuestion.header.isEmpty {
            return currentQuestion.header
        }
        return request.isMultiQuestion ? "" : request.title
    }

    private func selectionInstruction(for question: RequestQuestion) -> String {
        if question.multiSelect == true { return "Select all that apply" }
        return request.kind == "question" ? "Select one or write an answer" : "Select one"
    }

    private func answerPlaceholder(for question: RequestQuestion) -> String {
        if question.options.isEmpty { return "Write your answer" }
        return request.kind == "question"
            ? "Add context or write your own answer"
            : "Add context"
    }

    private func optionLabel(question: RequestQuestion, option: String, selected: Bool) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: selectionSymbol(for: question, selected: selected))
                .foregroundStyle(
                    selected ? palette.color(.activeText) : palette.color(.textSecondary)
                )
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
        .frame(minHeight: HumanRequestAnswerLayout.optionMinimumTapHeight)
        .background(
            selected ? palette.color(.selectedBackground) : Color.clear,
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
            questions: questions, selections: draft.selections, texts: draft.texts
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

    /// A selected option always completes a question. Text by itself is
    /// accepted only for question requests; permission requests must use
    /// one of their declared options.
    static func isQuestionComplete(
        question: RequestQuestion,
        selection: Set<String>,
        text: String,
        allowsTextOnly: Bool
    ) -> Bool {
        if !selection.isEmpty { return true }
        return allowsTextOnly
            && !text.trimmingCharacters(in: .whitespaces).isEmpty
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
