import SwiftUI

enum ComposerLayout {
    static let phoneWidthInset: CGFloat = 10
    static let padWidthInset: CGFloat = 20
    static let phoneHeight: CGFloat = 78
    static let padHeight: CGFloat = 73
    static let optionsHeight: CGFloat = 26
    static let optionsHitHeight: CGFloat = 44
    static let textMinimumHeight: CGFloat = 44
    static let textMaximumHeight: CGFloat = 160
    static let padActionSurfaceHeight: CGFloat = 32
    static let compactToggleWidth: CGFloat = 22
    static let compactToggleHeight: CGFloat = 12
    static let optionFieldHeight: CGFloat = 32
    static let trailingOptionsControlWidth: CGFloat = 14
    static let optionsRowTrailingInset: CGFloat = 18
    static let phoneDoneButtonOffset: CGFloat = 22
    /// The iPhone design starts the sheet content 18 pt from the screen edge.
    /// SwiftUI's phone sheet supplies 8 pt before laying out this content, so
    /// the view adds the remaining 10 pt.
    static let phoneOptionsScreenInset: CGFloat = 18
    static let phoneSheetContentInset: CGFloat = 8
    static let phoneOptionsHorizontalPadding = phoneOptionsScreenInset - phoneSheetContentInset
    /// The 640 pt detent plus the 16 pt sheet chrome produces the
    /// 656 pt sheet in the 402 × 874 iPhone design.
    static let phoneOptionsDetentHeight: CGFloat = 640
    /// The iPad design places a 520 × 560 panel in a 614 × 616 clear sheet.
    /// The leading clear area shifts the panel 47 pt right of screen center.
    static let padOptionsPanelWidth: CGFloat = 520
    static let padOptionsPanelHeight: CGFloat = 560
    static let padOptionsSheetWidth: CGFloat = 614
    static let padOptionsSheetHeight: CGFloat = 616
    static let padOptionsLeadingClearWidth: CGFloat = 94
}

struct ComposerOptionsHitShape: Shape {
    func path(in rect: CGRect) -> Path {
        Path(
            CGRect(
                x: rect.minX,
                y: rect.maxY - ComposerLayout.optionsHitHeight,
                width: rect.width,
                height: ComposerLayout.optionsHitHeight
            )
        )
    }
}

/// A 44 pt target around the compact 22 × 12 pt switch. The target grows
/// upward so it does not cover the message editor below the options row.
struct ComposerCompactToggleHitShape: Shape {
    func path(in rect: CGRect) -> Path {
        Path(
            CGRect(
                x: rect.midX - ComposerLayout.optionsHitHeight / 2,
                y: rect.maxY - ComposerLayout.optionsHitHeight,
                width: ComposerLayout.optionsHitHeight,
                height: ComposerLayout.optionsHitHeight
            )
        )
    }
}

/// The visible trailing icon stays 14 pt wide while its 44 pt target grows
/// toward the other controls, keeping the icon next to the composer's edge.
struct ComposerTrailingOptionsHitShape: Shape {
    func path(in rect: CGRect) -> Path {
        Path(
            CGRect(
                x: rect.maxX - ComposerLayout.optionsHitHeight,
                y: rect.maxY - ComposerLayout.optionsHitHeight,
                width: ComposerLayout.optionsHitHeight,
                height: ComposerLayout.optionsHitHeight
            )
        )
    }
}

private struct ComposerCompactToggleStyle: ToggleStyle {
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.skinPalette) private var palette

    func makeBody(configuration: Configuration) -> some View {
        Button {
            configuration.isOn.toggle()
        } label: {
            ZStack {
                Capsule()
                    .fill(
                        configuration.isOn
                            ? palette.color(.activeText)
                            : palette.color(.secondaryText).opacity(0.34)
                    )
                Circle()
                    .fill(Color.white)
                    .frame(width: 10, height: 10)
                    .offset(x: configuration.isOn ? 5 : -5)
            }
            .frame(
                width: ComposerLayout.compactToggleWidth,
                height: ComposerLayout.compactToggleHeight
            )
            .opacity(isEnabled ? 1 : 0.5)
        }
        .buttonStyle(.plain)
    }
}

/// The design's compact automatic-answer switch with a separate 44 pt
/// interaction target and explicit accessibility state.
struct ComposerAutoChooseToggle: View {
    @Binding var isOn: Bool

    var body: some View {
        Toggle("Auto choose", isOn: $isOn)
            .labelsHidden()
            .toggleStyle(ComposerCompactToggleStyle())
            .frame(
                width: ComposerLayout.compactToggleWidth,
                height: ComposerLayout.optionsHeight
            )
            .contentShape(.interaction, ComposerCompactToggleHitShape())
            .accessibilityLabel("Auto choose")
            .accessibilityValue(isOn ? "On" : "Off")
    }
}

/// A 44 pt-wide tap area around the 28 pt-wide paperclip: it reaches 8 pt
/// into the container's leading padding and 8 pt toward the text field, so
/// the touch target stays at 44 pt while the visible icon hugs the input.
struct ComposerLeadingHitShape: Shape {
    func path(in rect: CGRect) -> Path {
        Path(
            CGRect(
                x: rect.minX - 8,
                y: rect.minY,
                width: rect.width + 16,
                height: rect.height
            )
        )
    }
}

/// Shared building blocks of the input area. The Phone and Pad composer
/// views compose these with their own layout; every rule stays in
/// `ComposerModel`, never in the views.

/// The full message-options editor used by the new-session page and the
/// existing-session sheet. Manual provider values remain visible while a
/// template is selected, but only the template can be changed until it is
/// cleared. This mirrors what will be sent without discarding the manual
/// values the user chose earlier.
struct MessageOptionsView: View {
    @ObservedObject var model: ComposerModel
    var showsTitle = true
    var showsDoneButton = false
    var showsHelpText = true
    var titleFontSize: CGFloat = 20
    var usesFullWidthDoneButton = false
    var onDone: (() -> Void)?

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if showsTitle {
                HStack {
                    Text("Message options")
                        .font(.system(size: titleFontSize, weight: .semibold))
                        .foregroundStyle(palette.color(.primaryText))
                    Spacer()
                    if let onDone {
                        Button(action: onDone) {
                            Image(systemName: "xmark")
                                .frame(
                                    width: ComposerLayout.trailingOptionsControlWidth,
                                    height: 44
                                )
                        }
                        .buttonStyle(.plain)
                        .contentShape(.interaction, ComposerTrailingOptionsHitShape())
                        .accessibilityLabel("Close message options")
                    }
                }
            }

            optionMenu(
                title: "Template",
                value: model.draft.template,
                placeholder: "None",
                options: model.templates.map(\.name),
                disabled: false
            ) { model.selectTemplate($0) }

            if model.draft.template != nil {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Auto choose")
                            .font(.system(size: 14))
                            .foregroundStyle(palette.color(.primaryText))
                        Text("Use automatic answers for this turn.")
                            .font(.system(size: 11))
                            .foregroundStyle(palette.color(.secondaryText))
                    }
                    Spacer()
                    ComposerAutoChooseToggle(isOn: Binding(
                        get: { model.draft.autoChooseEnabled },
                        set: { model.draft.autoChooseEnabled = $0 }
                    ))
                }
                .frame(height: 42)
                .padding(.trailing, ComposerLayout.optionsRowTrailingInset)
            }

            if model.draft.template == nil {
                optionMenu(
                    title: "Provider",
                    value: model.draft.provider,
                    placeholder: "None",
                    options: model.providers.filter(\.ok).map(\.provider),
                    disabled: false
                ) { model.selectProvider($0) }
                optionMenu(
                    title: "Agent",
                    value: model.draft.agent,
                    placeholder: "None",
                    options: model.selectedProvider?.primaryAgents.map(\.id) ?? [],
                    disabled: model.isSelectorDisabled(.agent)
                ) { model.draft.agent = $0 }
                optionMenu(
                    title: "Thought",
                    value: model.draft.thoughtLevel,
                    placeholder: "Default",
                    options: model.selectedProvider?.thoughtLevels?.map(\.value) ?? [],
                    disabled: model.isSelectorDisabled(.thought)
                ) { model.draft.thoughtLevel = $0 }
                optionMenu(
                    title: "Model",
                    value: model.draft.model,
                    placeholder: "Default",
                    options: model.selectedProvider?.models?.map(\.id) ?? [],
                    disabled: model.isSelectorDisabled(.model)
                ) { model.draft.model = $0 }
            } else {
                templateValue(title: "Provider", value: model.draft.provider, placeholder: "None")
                templateValue(title: "Agent", value: model.draft.agent, placeholder: "None")
                templateValue(title: "Thought", value: model.draft.thoughtLevel, placeholder: "Default")
                templateValue(title: "Model", value: model.draft.model, placeholder: "Default")
            }

            if showsHelpText {
                if model.draft.template == nil {
                    Text("Choose a template to let its steps provide these values.")
                        .font(.system(size: 12))
                        .foregroundStyle(palette.color(.secondaryText))
                } else {
                    Text("Clear the template to choose a provider, agent, thought level or model.")
                        .font(.system(size: 12))
                        .foregroundStyle(palette.color(.secondaryText))
                }
            }

            if showsDoneButton, let onDone {
                Spacer(minLength: 8)
                HStack {
                    if !usesFullWidthDoneButton {
                        Spacer()
                    }
                    Button("Done", action: onDone)
                        .buttonStyle(.plain)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(palette.color(.primaryActionText))
                        .frame(
                            maxWidth: usesFullWidthDoneButton ? .infinity : nil,
                            minHeight: usesFullWidthDoneButton ? 44 : 34
                        )
                        .frame(width: usesFullWidthDoneButton ? nil : 132)
                        .background(
                            palette.color(.primaryActionBottom),
                            in: RoundedRectangle(cornerRadius: 8)
                        )
                        .offset(y: usesFullWidthDoneButton ? ComposerLayout.phoneDoneButtonOffset : 0)
                }
            }
        }
        .task {
            await model.loadPickersIfNeeded()
        }
    }

    private func optionMenu(
        title: String,
        value: String?,
        placeholder: String,
        options: [String],
        disabled: Bool,
        onSelect: @escaping (String?) -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title)
                .font(.system(size: 11))
                .foregroundStyle(palette.color(.secondaryText))
            Menu {
                Button {
                    onSelect(nil)
                } label: {
                    if value == nil {
                        Label("None", systemImage: "checkmark")
                    } else {
                        Text("None")
                    }
                }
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
                HStack(spacing: 8) {
                    Text(value ?? placeholder)
                        .font(.system(size: 13, design: .monospaced))
                        .foregroundStyle(palette.color(.fieldText))
                        .lineLimit(1)
                    Spacer()
                    Image(systemName: "chevron.down")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(palette.color(.secondaryText))
                }
                .padding(.horizontal, 12)
                .frame(height: ComposerLayout.optionFieldHeight)
                .background(
                    palette.color(.fieldBackground),
                    in: RoundedRectangle(cornerRadius: 7)
                )
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(disabled)
            .opacity(disabled ? 0.55 : 1)
        }
    }

    private func templateValue(title: String, value: String?, placeholder: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 14, weight: .medium))
                Text(value ?? placeholder)
                    .font(.system(size: 11))
            }
            .foregroundStyle(palette.color(.secondaryText))
            Spacer()
            Text("Template")
                .font(.system(size: 11))
                .foregroundStyle(palette.color(.secondaryText))
        }
        .padding(.horizontal, 6)
    }
}

/// The compact options row above the message field. It shows the current
/// template or provider and opens the full editor without placing five
/// menus inside the composer.
struct ComposerOptionsSummary: View {
    @ObservedObject var model: ComposerModel
    let onOpen: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: model.draft.template == nil ? "shippingbox" : "square.stack.3d.up")
                .font(.system(size: 11))
                .foregroundStyle(palette.color(.metadataText))
            HStack(spacing: 4) {
                Text(model.draft.template ?? model.draft.provider ?? "Message options")
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(palette.color(.secondaryText))
                    .lineLimit(1)
                if model.draft.template != nil {
                    Image(systemName: "chevron.down")
                        .font(.system(size: 7, weight: .medium))
                        .foregroundStyle(palette.color(.metadataText))
                }
            }
            if model.draft.template != nil {
                ComposerAutoChooseToggle(isOn: Binding(
                    get: { model.draft.autoChooseEnabled },
                    set: { model.draft.autoChooseEnabled = $0 }
                ))
                Text("Auto choose")
                    .font(.system(size: 11))
                    .foregroundStyle(palette.color(.secondaryText))
            }
            Spacer(minLength: 0)
            Button(action: onOpen) {
                Image(systemName: "slider.horizontal.3")
                    .font(.system(size: 12))
                    .frame(
                        width: ComposerLayout.trailingOptionsControlWidth,
                        height: ComposerLayout.optionsHeight
                    )
            }
            .buttonStyle(.plain)
            // Keep the visible button inside the 26 pt row. Its interaction
            // shape grows upward to 44 pt, away from the text editor below.
            .contentShape(.interaction, ComposerTrailingOptionsHitShape())
            .foregroundStyle(palette.color(.secondaryText))
            .accessibilityLabel("Open message options")
        }
        .frame(height: ComposerLayout.optionsHeight)
    }
}

/// The attachment list shown from the count in the composer. Uploading,
/// failed and ready items keep their individual cancel or retry action.
struct ComposerAttachmentList: View {
    @ObservedObject var model: ComposerModel
    let onAddFiles: () -> Void
    let onClose: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if isPhone {
                Capsule()
                    .fill(palette.color(.metadataText))
                    .frame(width: 36, height: 4)
                    .frame(maxWidth: .infinity)
            }
            HStack {
                Text("Attachments")
                    .font(.system(size: 18, weight: .semibold))
                Text("\(model.draft.attachments.count)")
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(palette.color(.secondaryText))
                Spacer()
                Button(action: onClose) {
                    Image(systemName: "xmark")
                        .frame(width: 44, height: 44)
                        .overlay {
                            if isPhone {
                                Circle().stroke(palette.color(.borderStrong), lineWidth: 1)
                            }
                        }
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Close attachments")
            }
            if model.draft.attachments.isEmpty {
                Text("No attachments selected.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.secondaryText))
                    .frame(maxWidth: .infinity, minHeight: 80)
            } else {
                ForEach(model.draft.attachments) { attachment in
                    attachmentRow(attachment)
                }
            }
            Button(action: onAddFiles) {
                Label("Add Files", systemImage: "plus")
                    .font(.system(size: 15, weight: .medium))
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(
                        palette.color(.fieldBackground),
                        in: RoundedRectangle(cornerRadius: isPhone ? 22 : 7)
                    )
            }
            .buttonStyle(.plain)
        }
        .padding(16)
        .foregroundStyle(palette.color(.primaryText))
        .background(palette.color(.navigationBackground))
    }

    private var isPhone: Bool {
        UIDevice.current.userInterfaceIdiom == .phone
    }

    private func attachmentRow(_ attachment: DraftAttachment) -> some View {
        HStack(spacing: 10) {
            Image(systemName: attachment.name.lowercased().hasSuffix(".png") ? "photo" : "doc.text")
                .foregroundStyle(palette.color(.secondaryText))
            VStack(alignment: .leading, spacing: 4) {
                Text(attachment.name)
                    .font(.system(size: 12, weight: .medium, design: .monospaced))
                    .lineLimit(1)
                if let progress = model.progress(for: attachment) {
                    Text("Uploading  \(Int(progress * 100))%")
                        .font(.system(size: 10))
                        .foregroundStyle(palette.color(.secondaryText))
                    ProgressView(value: progress)
                        .tint(palette.color(.activeText))
                } else if attachment.isUploaded {
                    Text(attachment.size > 0 ? ByteCountFormatter.string(fromByteCount: Int64(attachment.size), countStyle: .file) : "Ready")
                        .font(.system(size: 10))
                        .foregroundStyle(palette.color(.secondaryText))
                } else {
                    Text("Upload failed")
                        .font(.system(size: 10))
                        .foregroundStyle(palette.color(.failure))
                }
            }
            Spacer()
            Button {
                if attachment.isPendingUpload, model.progress(for: attachment) == nil {
                    model.startUpload(attachment)
                } else {
                    model.cancelAttachment(attachment)
                }
            } label: {
                Image(systemName: attachment.isPendingUpload && model.progress(for: attachment) == nil ? "arrow.clockwise" : "xmark")
                    .frame(width: 44, height: 44)
                    .overlay {
                        if isPhone {
                            Circle().stroke(palette.color(.borderStrong), lineWidth: 1)
                        }
                    }
            }
            .buttonStyle(.plain)
            .accessibilityLabel(
                attachment.isPendingUpload && model.progress(for: attachment) == nil
                    ? "Retry uploading \(attachment.name)"
                    : "Remove \(attachment.name)"
            )
        }
    }
}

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
                ) { model.selectTemplate($0) }
                ComposerSelectorMenu(
                    title: "PROVIDER",
                    value: model.draft.provider,
                    placeholder: "None",
                    options: model.providers.filter { $0.ok }.map { $0.provider },
                    disabled: model.isSelectorDisabled(.provider)
                ) { model.selectProvider($0) }
                ComposerSelectorMenu(
                    title: "AGENT",
                    value: model.draft.agent,
                    placeholder: "Auto",
                    options: model.selectedProvider?.primaryAgents.map { $0.id } ?? [],
                    disabled: model.isSelectorDisabled(.agent)
                ) { model.selectAgent($0) }
                ComposerSelectorMenu(
                    title: "THOUGHT",
                    value: model.draft.thoughtLevel,
                    placeholder: "Default",
                    options: model.selectedProvider?.thoughtLevels?.map { $0.value } ?? [],
                    disabled: model.isSelectorDisabled(.thought)
                ) { model.selectThoughtLevel($0) }
                ComposerSelectorMenu(
                    title: "MODEL",
                    value: model.draft.model,
                    placeholder: "Default",
                    options: model.selectedProvider?.models?.map { $0.id } ?? [],
                    disabled: model.isSelectorDisabled(.model)
                ) { model.selectModel($0) }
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
    @State private var confirmingStop = false

    @Environment(\.skinPalette) private var palette

    private var isPhone: Bool {
        UIDevice.current.userInterfaceIdiom == .phone
    }

    var body: some View {
        let state = model.inputState
        HStack(spacing: 8) {
            if state.showStop {
                Button(role: .destructive) {
                    confirmingStop = true
                } label: {
                    actionLabel(title: "Stop", image: "stop.fill")
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.failure))
                .disabled(model.consoleStopping)
            }
            switch state.primary {
            case .disabled:
                Button {} label: {
                    actionLabel(title: "Send", image: "paperplane.fill")
                }
                .buttonStyle(.plain)
                .disabled(true)
            case .send:
                Button {
                    Task { await model.send() }
                } label: {
                    actionLabel(title: "Send", image: "paperplane.fill")
                }
                .buttonStyle(.plain)
                .disabled(model.isSending || !state.primaryEnabled)
                // External keyboard: Command+Return sends; plain Return
                // keeps inserting a newline (design §3.4).
                .keyboardShortcut(.return, modifiers: .command)
            case .queue:
                Button {
                    Task { await model.send() }
                } label: {
                    actionLabel(title: "Queue", image: "paperplane.fill")
                }
                .buttonStyle(.plain)
                .disabled(model.isSending || !state.primaryEnabled)
                .keyboardShortcut(.return, modifiers: .command)
            case .stop:
                Button(role: .destructive) {
                    confirmingStop = true
                } label: {
                    actionLabel(title: "Stop", image: "stop.fill")
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.failure))
                .disabled(model.consoleStopping)
            case .submit:
                Button {
                    Task { await model.submitAnswer() }
                } label: {
                    actionLabel(title: "Submit", image: "checkmark")
                }
                .buttonStyle(.plain)
                .disabled(model.isSending || !state.primaryEnabled)
                Button(role: .destructive) {
                    Task { await model.interrupt() }
                } label: {
                    actionLabel(title: "Interrupt", image: "stop.fill")
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.failure))
                .disabled(model.consoleStopping)
            }
        }
        .confirmationDialog(
            "Stop the current turn?",
            isPresented: $confirmingStop,
            titleVisibility: .visible
        ) {
            Button("Stop turn", role: .destructive) {
                Task { await model.interrupt() }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("The current work will stop. Your draft and attachments will remain here.")
        }
    }

    private func actionLabel(title: String, image: String) -> some View {
        Group {
            if isPhone {
                Image(systemName: image)
                    .font(.system(size: 16, weight: .semibold))
                    .frame(width: 44, height: 44)
            } else {
                Text(title)
                    .font(.system(size: 13, weight: .medium))
                    .padding(.horizontal, 12)
                    .frame(minHeight: ComposerLayout.padActionSurfaceHeight)
                    .background(
                        palette.color(.primaryActionBottom),
                        in: RoundedRectangle(cornerRadius: 8)
                    )
                    .frame(minHeight: 44)
            }
        }
        .foregroundStyle(palette.color(.primaryActionText))
        .background {
            if isPhone {
                Circle().fill(palette.color(.primaryActionBottom))
            }
        }
        .contentShape(Rectangle())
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
        view.accessibilityLabel = prompt
        view.placeholder(tag: ComposerTextView.placeholderTag)?.text = prompt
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
        let grows = view.contentSize.height > ComposerLayout.textMaximumHeight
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

    func sizeThatFits(
        _ proposal: ProposedViewSize,
        uiView: UITextView,
        context: Context
    ) -> CGSize? {
        guard let width = proposal.width else { return nil }
        let measured = uiView.sizeThatFits(
            CGSize(width: width, height: .greatestFiniteMagnitude)
        )
        return CGSize(
            width: width,
            height: min(
                max(measured.height, ComposerLayout.textMinimumHeight),
                ComposerLayout.textMaximumHeight
            )
        )
    }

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
            let grows = view.contentSize.height > ComposerLayout.textMaximumHeight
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
                    HStack {
                        Text("Skills")
                            .font(.system(size: 12, weight: .semibold))
                        Spacer()
                        if let provider = model.draft.provider {
                            Text(provider)
                                .font(.system(size: 10, design: .monospaced))
                                .foregroundStyle(palette.color(.secondaryText))
                        }
                    }
                    .padding(.horizontal, 12)
                    .frame(minHeight: 34)
                    if model.visibleSkillItems.isEmpty {
                        Text("No matching skills")
                            .font(.footnote)
                            .foregroundStyle(palette.color(.textSecondary))
                            .padding(10)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        ForEach(Array(model.visibleSkillItems.enumerated()), id: \.element.id) { index, candidate in
                            Button {
                                model.pickSkill(candidate)
                            } label: {
                                HStack(alignment: .top, spacing: 9) {
                                    Image(systemName: "sparkles")
                                        .font(.system(size: 11))
                                        .foregroundStyle(index == 0
                                            ? palette.color(.activeText)
                                            : palette.color(.secondaryText))
                                        .frame(width: 16, height: 18)
                                    VStack(alignment: .leading, spacing: 2) {
                                        HStack {
                                            Text(candidate.name)
                                                .font(.system(size: 12, weight: .semibold, design: .monospaced))
                                                .foregroundStyle(palette.color(.textPrimary))
                                            Spacer()
                                            Text(candidate.source)
                                                .font(.system(size: 10))
                                                .foregroundStyle(palette.color(.secondaryText))
                                        }
                                        if !candidate.description.isEmpty {
                                            Text(candidate.description)
                                                .font(.system(size: 11))
                                                .foregroundStyle(palette.color(.textSecondary))
                                                .lineLimit(1)
                                        }
                                    }
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 7)
                                .background(
                                    index == 0 ? palette.color(.selectedBackground) : Color.clear,
                                    in: RoundedRectangle(cornerRadius: 6)
                                )
                                .padding(.horizontal, 5)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            .frame(maxHeight: 190)
            .background(palette.color(.navigationBackground), in: RoundedRectangle(cornerRadius: 10))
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
