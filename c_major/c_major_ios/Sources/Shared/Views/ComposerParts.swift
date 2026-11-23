import SwiftUI

/// Shared building blocks of the input area. The Phone and Pad composer
/// views compose these with their own layout; every rule stays in
/// `ComposerModel`, never in the views.

/// One picker menu in the selector row (TEMPLATE, PROVIDER, AGENT, THOUGHT,
/// MODEL — the design's fixed order).
struct ComposerSelectorMenu: View {
    let title: String
    let value: String?
    let placeholder: String
    let options: [String]
    let disabled: Bool
    let onSelect: (String?) -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Menu {
            Button("None") { onSelect(nil) }
            ForEach(options, id: \.self) { option in
                Button {
                    onSelect(option)
                } label: {
                    if option == value {
                        Label(option, systemImage: "checkmark")
                    } else {
                        Text(option)
                    }
                }
            }
        } label: {
            VStack(alignment: .leading, spacing: 1) {
                Text(title)
                    .font(.caption2)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(value ?? placeholder)
                    .font(.caption.weight(.medium))
                    .lineLimit(1)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            // Disabled selectors read as recessed (bgInset), enabled ones as
            // raised (bgElevated) — the old translucent gray washes had the
            // same intent.
            .background(palette.color(disabled ? .bgInset : .bgElevated), in: RoundedRectangle(cornerRadius: 8))
            .opacity(disabled ? 0.5 : 1)
        }
        .disabled(disabled)
    }
}

/// The five selectors in their fixed order, plus AUTO CHOOSE when a
/// template is selected.
struct ComposerSelectorRow: View {
    @ObservedObject var model: ComposerModel

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ComposerSelectorMenu(
                    title: "TEMPLATE",
                    value: model.draft.template,
                    placeholder: "None",
                    options: model.templates.map { $0.name },
                    disabled: model.isSelectorDisabled(.template)
                ) { model.draft.template = $0 }
                ComposerSelectorMenu(
                    title: "PROVIDER",
                    value: model.draft.provider,
                    placeholder: "None",
                    options: model.providers.filter { $0.ok }.map { $0.provider },
                    disabled: model.isSelectorDisabled(.provider)
                ) { provider in
                    model.draft.provider = provider
                    if provider == nil {
                        // The three dependent selections die with the provider.
                        model.draft.agent = nil
                        model.draft.thoughtLevel = nil
                        model.draft.model = nil
                    }
                }
                ComposerSelectorMenu(
                    title: "AGENT",
                    value: model.draft.agent,
                    placeholder: "Auto",
                    options: model.selectedProvider?.primaryAgents.map { $0.id } ?? [],
                    disabled: model.isSelectorDisabled(.agent)
                ) { model.draft.agent = $0 }
                ComposerSelectorMenu(
                    title: "THOUGHT",
                    value: model.draft.thoughtLevel,
                    placeholder: "Default",
                    options: model.selectedProvider?.thoughtLevels?.map { $0.value } ?? [],
                    disabled: model.isSelectorDisabled(.thought)
                ) { model.draft.thoughtLevel = $0 }
                ComposerSelectorMenu(
                    title: "MODEL",
                    value: model.draft.model,
                    placeholder: "Default",
                    options: model.selectedProvider?.models?.map { $0.id } ?? [],
                    disabled: model.isSelectorDisabled(.model)
                ) { model.draft.model = $0 }
                if model.draft.template != nil {
                    Toggle(isOn: Binding(
                        get: { model.draft.autoChooseEnabled },
                        set: { model.draft.autoChooseEnabled = $0 }
                    )) {
                        Text("AUTO CHOOSE")
                            .font(.caption2)
                    }
                    .toggleStyle(.button)
                }
            }
        }
        .task {
            await model.loadPickersIfNeeded()
        }
    }
}

/// The attachment chips: name, per-item upload progress, cancel or retry.
struct ComposerAttachmentRow: View {
    @ObservedObject var model: ComposerModel

    @Environment(\.skinPalette) private var palette

    var body: some View {
        ForEach(model.draft.attachments) { attachment in
            HStack(spacing: 6) {
                Image(systemName: "paperclip")
                    .font(.caption)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(attachment.name)
                    .font(.caption)
                    .lineLimit(1)
                if let fraction = model.progress(for: attachment) {
                    ProgressView(value: fraction)
                        .frame(width: 50)
                    Text("\(Int(fraction * 100))%")
                        .font(.caption2)
                        .foregroundStyle(palette.color(.textSecondary))
                    Button {
                        model.cancelAttachment(attachment)
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                    }
                    .accessibilityLabel("Cancel uploading \(attachment.name)")
                } else if attachment.isUploaded {
                    Image(systemName: "checkmark.circle.fill")
                        .foregroundStyle(palette.color(.ok))
                } else {
                    // Failed or never started: retry keeps the same item.
                    Button {
                        model.startUpload(attachment)
                    } label: {
                        Image(systemName: "arrow.clockwise.circle.fill")
                            .foregroundStyle(palette.color(.warn))
                    }
                    .accessibilityLabel("Retry uploading \(attachment.name)")
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 8))
        }
    }
}

/// The action slot: SEND / QUEUE / STOP / SUBMIT with the independent STOP
/// and INTERRUPT buttons (design §3.4 table). One slot, state-driven.
struct ComposerActionButtons: View {
    @ObservedObject var model: ComposerModel

    var body: some View {
        let state = model.inputState
        HStack(spacing: 8) {
            if state.showStop {
                Button(role: .destructive) {
                    Task { await model.interrupt() }
                } label: {
                    Label("STOP", systemImage: "stop.fill")
                        .font(.caption.weight(.bold))
                }
                .buttonStyle(.bordered)
                .disabled(model.consoleStopping)
            }
            switch state.primary {
            case .disabled:
                Button {} label: {
                    Text("SEND").font(.caption.weight(.bold))
                }
                .buttonStyle(.borderedProminent)
                .disabled(true)
            case .send:
                Button {
                    Task { await model.send() }
                } label: {
                    Label("SEND", systemImage: "arrow.up.circle.fill")
                        .font(.caption.weight(.bold))
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.isSending)
                // External keyboard: Command+Return sends; plain Return
                // keeps inserting a newline (design §3.4).
                .keyboardShortcut(.return, modifiers: .command)
            case .queue:
                Button {
                    Task { await model.send() }
                } label: {
                    Label("QUEUE", systemImage: "tray.and.arrow.down.fill")
                        .font(.caption.weight(.bold))
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.isSending)
                .keyboardShortcut(.return, modifiers: .command)
            case .stop:
                Button(role: .destructive) {
                    Task { await model.interrupt() }
                } label: {
                    Label("STOP", systemImage: "stop.fill")
                        .font(.caption.weight(.bold))
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.consoleStopping)
            case .submit:
                Button {
                    Task { await model.submitAnswer() }
                } label: {
                    Label("SUBMIT", systemImage: "checkmark.circle.fill")
                        .font(.caption.weight(.bold))
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.isSending)
                Button(role: .destructive) {
                    Task { await model.interrupt() }
                } label: {
                    Label("INTERRUPT", systemImage: "stop.circle")
                        .font(.caption.weight(.bold))
                }
                .buttonStyle(.bordered)
                .disabled(model.consoleStopping)
            }
        }
    }
}

/// The text field area shared by both composers: grows with content up to
/// the height cap, then scrolls internally; typed text and pastes survive
/// everything (the draft is persisted on change).
///
/// UITextView under the hood: SwiftUI's text fields on iOS 17 expose
/// neither the caret position nor the input method's composing state, and
/// both drive the `/` skill candidates. The editor reports the caret as a
/// UTF-16 offset and the composing flag through `onCursorChanged`.
struct ComposerTextView: UIViewRepresentable {
    @Binding var text: String
    var prompt: String
    @Binding var focused: Bool
    /// The caret position (UTF-16 offset) to apply after a programmatic
    /// text change — the draft's saved cursor.
    var restoreCursor: Int?
    var onCursorChanged: (Int?, Bool) -> Void

    /// Height where the editor stops growing and starts scrolling.
    private static let maxHeight: CGFloat = 160

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.font = .preferredFont(forTextStyle: .body)
        view.adjustsFontForContentSizeCategory = true
        view.backgroundColor = .clear
        view.textContainerInset = UIEdgeInsets(top: 10, left: 8, bottom: 10, right: 8)
        view.isScrollEnabled = false
        view.delegate = context.coordinator
        view.accessibilityLabel = prompt
        let placeholder = UILabel()
        placeholder.text = prompt
        placeholder.font = .preferredFont(forTextStyle: .body)
        placeholder.adjustsFontForContentSizeCategory = true
        placeholder.textColor = UIColor(context.environment.skinPalette.color(.textDim))
        placeholder.tag = ComposerTextView.placeholderTag
        placeholder.isUserInteractionEnabled = false
        placeholder.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(placeholder)
        NSLayoutConstraint.activate([
            placeholder.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 12),
            placeholder.topAnchor.constraint(equalTo: view.topAnchor, constant: 10),
        ])
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        context.coordinator.parent = self
        if view.text != text {
            // Programmatic text changes (draft restore, queue refill, a
            // picked skill, a cleared field): apply the text and move the
            // caret to the saved position, or the end. The delegate
            // callbacks fired by these changes are suppressed — they run
            // inside this view update and must not write state.
            let units = (text as NSString).length
            let location = min(max(restoreCursor ?? units, 0), units)
            context.coordinator.suppressDelegateReports = true
            view.text = text
            view.selectedRange = NSRange(location: location, length: 0)
            DispatchQueue.main.async { context.coordinator.suppressDelegateReports = false }
        }
        view.placeholder(tag: ComposerTextView.placeholderTag)?.isHidden = !text.isEmpty
        // Keep the placeholder on the active skin's dim text color across
        // appearance switches.
        view.placeholder(tag: ComposerTextView.placeholderTag)?.textColor =
            UIColor(context.environment.skinPalette.color(.textDim))
        let grows = view.contentSize.height > Self.maxHeight
        if view.isScrollEnabled != grows {
            view.isScrollEnabled = grows
        }
        if focused, !view.isFirstResponder {
            view.becomeFirstResponder()
        } else if !focused, view.isFirstResponder {
            view.resignFirstResponder()
        }
    }

    static let placeholderTag = 7_351

    func makeCoordinator() -> Coordinator {
        Coordinator(self)
    }

    final class Coordinator: NSObject, UITextViewDelegate {
        var parent: ComposerTextView
        /// True while the programmatic text change applies; delegate
        /// reports are dropped so no state is written mid view update.
        var suppressDelegateReports = false

        init(_ parent: ComposerTextView) {
            self.parent = parent
        }

        func textViewDidChange(_ view: UITextView) {
            guard !suppressDelegateReports else { return }
            parent.text = view.text
            reportCursor(view)
            let grows = view.contentSize.height > ComposerTextView.maxHeight
            if view.isScrollEnabled != grows {
                view.isScrollEnabled = grows
            }
        }

        func textViewDidChangeSelection(_ view: UITextView) {
            guard !suppressDelegateReports else { return }
            reportCursor(view)
        }

        func textViewDidEndEditing(_ view: UITextView) {
            if parent.focused {
                parent.focused = false
            }
        }

        private func reportCursor(_ view: UITextView) {
            parent.onCursorChanged(view.selectedRange.location, view.markedTextRange != nil)
        }
    }
}

private extension UITextView {
    /// The placeholder label this editor installs, by tag.
    func placeholder(tag: Int) -> UILabel? {
        viewWithTag(tag) as? UILabel
    }
}

/// The `/` skill candidate panel above the text field (design §6.2): the
/// candidates filtered by the token at the cursor, a no-match state, and
/// insertion on tap. Hidden in template mode and during IME composition.
struct ComposerSkillMenu: View {
    @ObservedObject var model: ComposerModel

    @Environment(\.skinPalette) private var palette

    var body: some View {
        if model.showsSkillMenu {
            ScrollView(.vertical, showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    if model.visibleSkillItems.isEmpty {
                        Text("No matching skills — the text stays as typed")
                            .font(.footnote)
                            .foregroundStyle(palette.color(.textSecondary))
                            .padding(10)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        ForEach(model.visibleSkillItems) { candidate in
                            Button {
                                model.pickSkill(candidate)
                            } label: {
                                VStack(alignment: .leading, spacing: 1) {
                                    Text("/\(candidate.name)")
                                        .font(.footnote.weight(.semibold))
                                        .foregroundStyle(palette.color(.textPrimary))
                                        .multilineTextAlignment(.leading)
                                    if !candidate.description.isEmpty {
                                        Text(candidate.description)
                                            .font(.caption2)
                                            .foregroundStyle(palette.color(.textSecondary))
                                            .lineLimit(1)
                                    }
                                    Text(model.draft.provider == nil
                                        ? "\(candidate.provider) · \(candidate.source)"
                                        : candidate.source)
                                        .font(.caption2)
                                        .foregroundStyle(palette.color(.textDim))
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 6)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            .frame(maxHeight: 190)
            .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 10))
            .padding(.bottom, 2)
        }
    }
}

extension ComposerModel {
    /// The stop button's lock: the cancel request is in flight.
    var consoleStopping: Bool {
        console?.busyActions.contains(.stopping) ?? false
    }
}
