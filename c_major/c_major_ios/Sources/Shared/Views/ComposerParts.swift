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
                    .foregroundStyle(.secondary)
                Text(value ?? placeholder)
                    .font(.caption.weight(.medium))
                    .lineLimit(1)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(Color.secondary.opacity(disabled ? 0.04 : 0.10), in: RoundedRectangle(cornerRadius: 8))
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

    var body: some View {
        ForEach(model.draft.attachments) { attachment in
            HStack(spacing: 6) {
                Image(systemName: "paperclip")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Text(attachment.name)
                    .font(.caption)
                    .lineLimit(1)
                if let fraction = model.progress(for: attachment) {
                    ProgressView(value: fraction)
                        .frame(width: 50)
                    Text("\(Int(fraction * 100))%")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    Button {
                        model.cancelAttachment(attachment)
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                    }
                    .accessibilityLabel("Cancel uploading \(attachment.name)")
                } else if attachment.isUploaded {
                    Image(systemName: "checkmark.circle.fill")
                        .foregroundStyle(.green)
                } else {
                    // Failed or never started: retry keeps the same item.
                    Button {
                        model.startUpload(attachment)
                    } label: {
                        Image(systemName: "arrow.clockwise.circle.fill")
                            .foregroundStyle(.orange)
                    }
                    .accessibilityLabel("Retry uploading \(attachment.name)")
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))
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
/// a third of the screen, then scrolls internally; typed text and pastes
/// survive everything (the draft is persisted on change).
struct ComposerTextEditor: View {
    @Binding var text: String
    var prompt: String
    @FocusState.Binding var focused: Bool

    var body: some View {
        TextField(prompt, text: $text, axis: .vertical)
            .focused($focused)
            .lineLimit(1...10)
            .textFieldStyle(.plain)
            .padding(10)
            .background(Color.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 10))
            .submitLabel(.return)
            .keyboardType(.default)
            .autocorrectionDisabled(false)
    }
}

extension ComposerModel {
    /// The stop button's lock: the cancel request is in flight.
    var consoleStopping: Bool {
        console?.busyActions.contains(.stopping) ?? false
    }
}
