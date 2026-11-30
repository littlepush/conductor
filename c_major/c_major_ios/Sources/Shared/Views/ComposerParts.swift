import PhotosUI
import SwiftUI
import UIKit

enum ComposerLayout {
    static let phoneWidthInset: CGFloat = 10
    static let padWidthInset: CGFloat = 20
    /// Editor row + action row + the 4 pt vertical padding on both sides.
    static let phoneHeight: CGFloat = 96
    /// Editor row + action row + the 1.5 pt vertical padding on both sides.
    static let padHeight: CGFloat = 91
    /// The paperclip / options / send row under the editor.
    static let actionRowHeight: CGFloat = 44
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
    /// The iPad message-options board places a 520 × 597 panel at x=387,
    /// y=100. The clear leading area positions it inside the system sheet.
    static let padOptionsPanelWidth: CGFloat = 520
    static let padOptionsPanelHeight: CGFloat = 597
    static let padOptionsSheetWidth: CGFloat = 620
    static let padOptionsSheetHeight: CGFloat = 624
    static let padOptionsLeadingClearWidth: CGFloat = 100
    static let padOptionsLeadingInset: CGFloat = 23
    static let padOptionsTrailingInset: CGFloat = 24
    static let padOptionsTopInset: CGFloat = 18
    static let padOptionsBottomInset: CGFloat = 36
    static let padOptionsSpacing: CGFloat = 14
    static let padOptionsFieldSpacing: CGFloat = 13
    static let padOptionsTitleToFieldsInset: CGFloat = 1
    static let padOptionsManualTopInset: CGFloat = 1
    static let padOptionsHelpTopInset: CGFloat = 25
    static let padOptionsHelpBottomInset: CGFloat = 1
    static let padOptionsFieldSurfaceHeight: CGFloat = 32
    static let padOptionsFieldHorizontalPadding: CGFloat = 12
    static let padOptionsDragIndicatorWidth: CGFloat = 36
    static let padOptionsDragIndicatorHeight: CGFloat = 4
    static let padOptionsDragIndicatorTopInset: CGFloat = 9
    /// The 1194 × 834 new-session board places the options panel at
    /// x=653, y=120 with a 520 × 568 visible surface.
    static let padNewSessionOptionsWidth: CGFloat = 520
    static let padNewSessionOptionsHeight: CGFloat = 568
    static let padNewSessionContentWidth: CGFloat = 947
    static let padNewSessionLeadingInset: CGFloat = 26
    static let padNewSessionTrailingInset: CGFloat = 21
    static let padNewSessionHeaderBottomInset: CGFloat = 20
    static var padNewSessionWideMinimumWidth: CGFloat {
        padNewSessionContentWidth + padNewSessionLeadingInset + padNewSessionTrailingInset
    }
    static let padNewSessionDirectoryTopInset: CGFloat = 13
    static let padNewSessionDirectoryToMessageInset: CGFloat = 15
    static let padNewSessionOptionsXOffset: CGFloat = 0
    static let padNewSessionOptionsYOffset: CGFloat = -13
    static let padNewSessionOptionsLeadingInset: CGFloat = 23
    static let padNewSessionOptionsTrailingInset: CGFloat = 24
    static let padNewSessionOptionLabelSpacing: CGFloat = 0
    static let padNewSessionOptionsSpacing: CGFloat = 15
    static let padNewSessionTitleTopInset: CGFloat = 4
    static let padNewSessionTitleToFieldsInset: CGFloat = 17
    static let padNewSessionManualOptionsTopInset: CGFloat = 2
    static let padNewSessionMessageHeight: CGFloat = 280
    /// The iPad new-session board leaves 14 pt between the directory section
    /// and the first-message section after the column's shared spacing.
    static let padNewSessionMessageTopInset: CGFloat = 14
    static let padNewSessionStatusTopInset: CGFloat = 25
    static let padNewSessionMessageSurfaceHeight: CGFloat = 202
    static let padNewSessionSendWidth: CGFloat = 134
    static let padNewSessionSendTopInset: CGFloat = 20
    static let choiceRowHeight: CGFloat = 35
    static let choiceRowSpacing: CGFloat = 3
    static let choiceMenuTopInset: CGFloat = 7
    static let choiceMenuBottomInset: CGFloat = 8
    static let choiceMenuHorizontalInset: CGFloat = 5
    static let choiceMenuMaximumHeight: CGFloat = 216
    static let choiceMenuVerticalOffset: CGFloat = 4
    static let choiceMenuAboveVerticalOffset: CGFloat = 7
    static let choiceTitleWrapInset: CGFloat = 16
    static let choiceMonospacedTextHorizontalOffset: CGFloat = 0.5
    static let choiceMenuBackgroundRole: CampusColorRole = .appearanceCardBackground

    static func emptyChoiceLabel(
        field: ComposerModel.SelectorField,
        placeholder: String
    ) -> String {
        switch field {
        case .agent, .thought, .model:
            return "None"
        case .template, .provider:
            return placeholder
        }
    }

    static func marksEmptyChoiceSelected(
        field: ComposerModel.SelectorField,
        selectedValue: String?
    ) -> Bool {
        guard selectedValue == nil else { return false }
        switch field {
        case .thought, .model:
            return false
        case .template, .provider, .agent:
            return true
        }
    }

    static func choiceMenuYOffset(
        opensAbove: Bool,
        fieldHeight: CGFloat,
        menuHeight: CGFloat
    ) -> CGFloat {
        opensAbove
            ? -menuHeight - choiceMenuAboveVerticalOffset
            : fieldHeight + choiceMenuVerticalOffset
    }

    static func choiceMenuHeight(choiceCount: Int) -> CGFloat {
        let resolvedChoiceCount = max(choiceCount, 0)
        return min(
            choiceMenuMaximumHeight,
            CGFloat(resolvedChoiceCount) * choiceRowHeight
                + CGFloat(max(resolvedChoiceCount - 1, 0)) * choiceRowSpacing
                + choiceMenuTopInset
                + choiceMenuBottomInset
        )
    }

    static func choiceMenuHeight(titles: [String], availableTextWidth: CGFloat) -> CGFloat {
        let rowsHeight = titles.reduce(CGFloat.zero) { height, title in
            let wrappedTitle = wrappedChoiceTitle(title, availableWidth: availableTextWidth)
            let lineCount = wrappedTitle.split(
                separator: "\n",
                omittingEmptySubsequences: false
            ).count
            return height + choiceTextHeight(
                lineCount: lineCount,
                scaledLineHeight: CampusTypography.choice.scaledLineHeight()
            )
        }
        let rowsSpacing = CGFloat(max(titles.count - 1, 0)) * choiceRowSpacing
        return min(
            choiceMenuMaximumHeight,
            rowsHeight + rowsSpacing + choiceMenuTopInset + choiceMenuBottomInset
        )
    }

    static func wrappedChoiceTitle(_ title: String, availableWidth: CGFloat) -> String {
        guard availableWidth > 0, !title.isEmpty else { return title }

        let font = CampusTypography.choice.scaledUIFont()
        var lines: [String] = []
        var line = ""

        for character in title {
            if character == "\n" {
                lines.append(line)
                line = ""
                continue
            }

            let candidate = line + String(character)
            let width = (candidate as NSString).size(withAttributes: [.font: font]).width
            if !line.isEmpty, width > availableWidth {
                if let breakIndex = line.lastIndex(where: { $0.isWhitespace }) {
                    let next = line.index(after: breakIndex)
                    lines.append(String(line[...breakIndex]))
                    line = String(line[next...]) + String(character)
                } else {
                    lines.append(line)
                    line = String(character)
                }
            } else {
                line = candidate
            }
        }
        lines.append(line)
        return lines.joined(separator: "\n")
    }

    static func choiceTextHeight(lineCount: Int, scaledLineHeight: CGFloat) -> CGFloat {
        max(choiceRowHeight, CGFloat(max(lineCount, 1)) * scaledLineHeight)
    }

    static func choiceMenuBottomReserve(isAccessibilitySize: Bool, isOpen: Bool) -> CGFloat {
        guard isAccessibilitySize, isOpen else { return 0 }
        return choiceMenuMaximumHeight + choiceMenuVerticalOffset
    }

    static func usesWideNewSessionLayout(availableWidth: CGFloat) -> Bool {
        availableWidth >= padNewSessionWideMinimumWidth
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

/// Shared building blocks of the input area. The Phone and Pad composer
/// views compose these with their own layout; every rule stays in
/// `ComposerModel`, never in the views.

/// The full message-options editor used by the new-session page and the
/// existing-session sheet. Manual provider values remain visible while a
/// template is selected, but only the template can be changed until it is
/// cleared. This mirrors what will be sent without discarding the manual
/// values the user chose earlier.
private struct MessageOptionChoice: Identifiable, Equatable {
    let value: String
    let label: String
    var disabled = false

    var id: String { value }
}

private struct MessageOptionsPadHeaderLayout: Layout {
    private let titleOrigin = CGPoint(x: -1, y: 0)

    func sizeThatFits(
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) -> CGSize {
        let sizes = subviews.map { $0.sizeThatFits(proposal) }
        return CGSize(
            width: proposal.width ?? sizes.map(\.width).max() ?? 0,
            height: sizes.map(\.height).max() ?? 0
        )
    }

    func placeSubviews(
        in bounds: CGRect,
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) {
        guard let title = subviews.first else { return }
        title.place(
            at: CGPoint(
                x: bounds.minX + titleOrigin.x,
                y: bounds.midY + titleOrigin.y
            ),
            anchor: .leading,
            proposal: ProposedViewSize(width: bounds.width, height: bounds.height)
        )
        guard subviews.count > 1 else { return }
        subviews[1].place(
            at: CGPoint(x: bounds.maxX, y: bounds.midY),
            anchor: .trailing,
            proposal: ProposedViewSize(width: 10, height: bounds.height)
        )
    }
}

enum MessageOptionsPresentation: Equatable {
    case standard
    case padSheet
    case padNewSession

    var opensModelMenuAbove: Bool {
        self == .padSheet
    }
}

struct MessageOptionsView: View {
    @ObservedObject var model: ComposerModel
    var showsTitle = true
    var showsDoneButton = false
    var showsHelpText = true
    var presentation: MessageOptionsPresentation = .standard
    var titleFontSize: CGFloat = 20
    var optionSpacing: CGFloat = 12
    var titleToFieldsInset: CGFloat = 0
    var usesFullWidthDoneButton = false
    var reservesOpenMenuBottomSpace = false
    var onDone: (() -> Void)?

    @Environment(\.skinPalette) private var palette
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @State private var openField: ComposerModel.SelectorField?

    var body: some View {
        Group {
            if presentation == .padNewSession {
                optionsContent
                    .padding(.leading, ComposerLayout.padNewSessionOptionsLeadingInset)
                    .padding(.trailing, ComposerLayout.padNewSessionOptionsTrailingInset)
                    .padding(.vertical, 24)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            } else if presentation == .padSheet {
                optionsContent
                    .padding(.leading, ComposerLayout.padOptionsLeadingInset)
                    .padding(.trailing, ComposerLayout.padOptionsTrailingInset)
                    .padding(.top, ComposerLayout.padOptionsTopInset)
                    .padding(.bottom, ComposerLayout.padOptionsBottomInset)
                    .overlay(alignment: .top) {
                        Capsule()
                            .fill(palette.color(.messageOptionsDragIndicator))
                            .frame(
                                width: ComposerLayout.padOptionsDragIndicatorWidth,
                                height: ComposerLayout.padOptionsDragIndicatorHeight
                            )
                            .padding(.top, ComposerLayout.padOptionsDragIndicatorTopInset)
                    }
            } else {
                optionsContent
            }
        }
        .task {
            await model.loadPickersIfNeeded()
            #if DEBUG
                if ProcessInfo.processInfo.arguments.contains("--fixed-manual-choices") {
                    model.selectTemplate(nil)
                    model.selectProvider("opencode")
                    model.selectAgent("review")
                    model.selectThoughtLevel("high")
                    model.selectModel("m_1")
                }
            #endif
        }
    }

    private var optionsContent: some View {
        VStack(alignment: .leading, spacing: resolvedOptionSpacing) {
            if showsTitle {
                Group {
                    if presentation == .padSheet {
                        MessageOptionsPadHeaderLayout {
                            optionsTitle
                            if let onDone {
                                closeOptionsButton(action: onDone, width: 10)
                            }
                        }
                    } else {
                        HStack {
                            optionsTitle
                            Spacer()
                            if let onDone {
                                closeOptionsButton(
                                    action: onDone,
                                    width: ComposerLayout.trailingOptionsControlWidth
                                )
                            }
                        }
                    }
                }
                .padding(.top, resolvedTitleTopInset)
                .padding(.bottom, resolvedTitleBottomInset)
            }

            optionMenu(
                field: .template,
                title: "Template",
                value: model.draft.template,
                placeholder: "None",
                options: model.templates.map {
                    MessageOptionChoice(value: $0.name, label: $0.name)
                },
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
                manualOptions
            } else {
                templateValue(
                    field: .provider,
                    title: "Provider",
                    value: model.draft.provider,
                    placeholder: "None"
                )
                templateValue(
                    field: .agent,
                    title: "Agent",
                    value: model.draft.agent,
                    placeholder: "None"
                )
                templateValue(
                    field: .thought,
                    title: "Thought",
                    value: model.draft.thoughtLevel,
                    placeholder: "Default"
                )
                templateValue(
                    field: .model,
                    title: "Model",
                    value: model.draft.model,
                    placeholder: "Default"
                )
            }

            if showsHelpText {
                helpText
                    .padding(.top, resolvedHelpTopInset)
                    .padding(.bottom, resolvedHelpBottomInset)
            }

            if showsDoneButton, let onDone {
                Spacer(minLength: 8)
                HStack {
                    if !usesFullWidthDoneButton {
                        Spacer()
                    }
                    Button("Done", action: onDone)
                        .buttonStyle(.plain)
                        .font(
                            .system(
                                size: presentation == .padSheet ? 12.8 : 13,
                                weight: .medium
                            )
                        )
                        .foregroundStyle(palette.color(.messageOptionsActionText))
                        .frame(
                            maxWidth: usesFullWidthDoneButton ? .infinity : nil,
                            minHeight: usesFullWidthDoneButton ? 44 : 34
                        )
                        .frame(width: usesFullWidthDoneButton ? nil : 132)
                        .background(
                            palette.color(.messageOptionsActionBackground),
                            in: RoundedRectangle(cornerRadius: 8)
                        )
                        .offset(y: usesFullWidthDoneButton ? ComposerLayout.phoneDoneButtonOffset : 0)
                }
            }
        }
        .padding(.bottom, openMenuBottomReserve)
    }

    @ViewBuilder
    private var optionsTitle: some View {
        if presentation == .padSheet,
           MessageOptionsArtwork.canRender(
               palette: palette,
               dynamicTypeSize: dynamicTypeSize
           ),
           let image = MessageOptionsArtwork.titleImage
        {
            Image(uiImage: image)
                .resizable()
                .interpolation(.none)
                .frame(
                    width: MessageOptionsArtwork.titleSize.width,
                    height: MessageOptionsArtwork.titleSize.height
                )
                .accessibilityLabel("Message options")
        } else {
            Text("Message options")
                .font(.system(size: resolvedTitleFontSize, weight: .semibold))
                .foregroundStyle(palette.color(.primaryText))
        }
    }

    @ViewBuilder
    private var helpText: some View {
        let defaultCopy = "Choose a template to let its steps provide these values."
        if presentation == .padSheet,
           model.draft.template == nil,
           MessageOptionsArtwork.canRender(
               palette: palette,
               dynamicTypeSize: dynamicTypeSize
           ),
           let image = MessageOptionsArtwork.helpImage
        {
            Image(uiImage: image)
                .resizable()
                .interpolation(.none)
                .frame(
                    width: MessageOptionsArtwork.helpSize.width,
                    height: MessageOptionsArtwork.helpSize.height
                )
                .accessibilityLabel(defaultCopy)
        } else {
            Text(
                model.draft.template == nil
                    ? defaultCopy
                    : "Clear the template to choose a provider, agent, thought level or model."
            )
            .font(.system(size: 12))
            .foregroundStyle(palette.color(.messageOptionsSecondaryText))
        }
    }

    private func closeOptionsButton(action: @escaping () -> Void, width: CGFloat) -> some View {
        Button(action: action) {
            DesignIcon("DesignSymbolXmark", size: presentation == .padSheet ? 13 : 17)
                .frame(width: width, height: 44)
        }
        .buttonStyle(.plain)
        .contentShape(.interaction, ComposerTrailingOptionsHitShape())
        .accessibilityLabel("Close message options")
    }

    private var openMenuBottomReserve: CGFloat {
        guard reservesOpenMenuBottomSpace else { return 0 }
        return ComposerLayout.choiceMenuBottomReserve(
            isAccessibilitySize: dynamicTypeSize.isAccessibilitySize,
            isOpen: openField != nil
        )
    }

    private var manualOptions: some View {
        VStack(alignment: .leading, spacing: 0) {
            Color.clear.frame(height: resolvedManualOptionsTopInset)
            VStack(alignment: .leading, spacing: resolvedManualOptionSpacing) {
                optionMenu(
                    field: .provider,
                    title: "Provider",
                    value: model.draft.provider,
                    placeholder: "None",
                    options: providerOptions,
                    disabled: false
                ) { model.selectProvider($0) }
                optionMenu(
                    field: .agent,
                    title: "Agent",
                    value: model.draft.agent,
                    placeholder: "auto",
                    options: debugChoices(
                        field: .agent,
                        live: model.selectedProvider?.primaryAgents.map {
                            MessageOptionChoice(value: $0.id, label: $0.name)
                        } ?? []
                    ),
                    disabled: model.isSelectorDisabled(.agent),
                    includesEmptyChoice: model.selectedProvider?.automaticPrimaryAgent == nil
                ) { model.selectAgent($0) }
                optionMenu(
                    field: .thought,
                    title: "Thought",
                    value: model.draft.thoughtLevel,
                    placeholder: "Default",
                    options: debugChoices(
                        field: .thought,
                        live: model.selectedProvider?.thoughtLevels?.map {
                            MessageOptionChoice(value: $0.value, label: $0.name)
                        } ?? []
                    ),
                    disabled: model.isSelectorDisabled(.thought)
                ) { model.selectThoughtLevel($0) }
                optionMenu(
                    field: .model,
                    title: "Model",
                    value: model.draft.model,
                    placeholder: "Default",
                    options: debugChoices(
                        field: .model,
                        live: model.selectedProvider?.models?.map {
                            MessageOptionChoice(value: $0.id, label: $0.name)
                        } ?? []
                    ),
                    disabled: model.isSelectorDisabled(.model)
                ) { model.selectModel($0) }
            }
        }
        .zIndex(openField?.belongsToManualOptions == true ? 20 : 0)
    }

    private var providerOptions: [MessageOptionChoice] {
        #if DEBUG
            if ProcessInfo.processInfo.arguments.contains("--fixed-provider-choices") {
                return ["opencode", "claude"].map {
                    MessageOptionChoice(value: $0, label: $0)
                }
            }
        #endif
        return model.providers.map {
            MessageOptionChoice(
                value: $0.provider,
                label: $0.provider,
                disabled: !$0.ok
            )
        }
    }

    private func debugChoices(
        field: ComposerModel.SelectorField,
        live: [MessageOptionChoice]
    ) -> [MessageOptionChoice] {
        #if DEBUG
            if ProcessInfo.processInfo.arguments.contains("--fixed-manual-choices") {
                switch field {
                case .agent:
                    return ["build", "review"].map {
                        MessageOptionChoice(value: $0, label: $0)
                    }
                case .thought:
                    return ["medium", "high", "xhigh"].map {
                        MessageOptionChoice(value: $0, label: $0)
                    }
                case .model:
                    return ["m_1", "m_2"].map {
                        MessageOptionChoice(value: $0, label: $0)
                    }
                case .template, .provider:
                    break
                }
            }
        #endif
        return live
    }

    private var resolvedTitleFontSize: CGFloat {
        presentation == .padNewSession ? 18 : titleFontSize
    }

    private var resolvedOptionSpacing: CGFloat {
        presentation == .padNewSession
            ? ComposerLayout.padNewSessionOptionsSpacing
            : optionSpacing
    }

    private var resolvedTitleTopInset: CGFloat {
        presentation == .padNewSession ? ComposerLayout.padNewSessionTitleTopInset : 0
    }

    private var resolvedTitleBottomInset: CGFloat {
        presentation == .padNewSession
            ? ComposerLayout.padNewSessionTitleToFieldsInset
                - ComposerLayout.padNewSessionTitleTopInset
            : titleToFieldsInset
    }

    private var resolvedManualOptionsTopInset: CGFloat {
        switch presentation {
        case .padNewSession:
            ComposerLayout.padNewSessionManualOptionsTopInset
        case .padSheet:
            ComposerLayout.padOptionsManualTopInset
        case .standard:
            0
        }
    }

    private var resolvedManualOptionSpacing: CGFloat {
        presentation == .padSheet
            ? ComposerLayout.padOptionsFieldSpacing
            : resolvedOptionSpacing
    }

    private var resolvedHelpTopInset: CGFloat {
        presentation == .padSheet ? ComposerLayout.padOptionsHelpTopInset : 0
    }

    private var resolvedHelpBottomInset: CGFloat {
        presentation == .padSheet ? ComposerLayout.padOptionsHelpBottomInset : 0
    }

    private func optionMenu(
        field: ComposerModel.SelectorField,
        title: String,
        value: String?,
        placeholder: String,
        options: [MessageOptionChoice],
        disabled: Bool,
        includesEmptyChoice: Bool = true,
        onSelect: @escaping (String?) -> Void
    ) -> some View {
        let selectorText = options.first { $0.value == value }?.label
            ?? model.selectorLabel(field, value: value)
            ?? placeholder
        let selectorFieldImage = presentation == .padSheet
            && MessageOptionsArtwork.canRender(
                palette: palette,
                dynamicTypeSize: dynamicTypeSize
            )
            ? MessageOptionsArtwork.selectorFieldContentImage(
                field: field,
                value: selectorText
            )
            : nil

        return CampusField(
            title: title,
            monospaced: true,
            reservesTouchInsets: true,
            labelSpacing: presentation == .padNewSession
                ? ComposerLayout.padNewSessionOptionLabelSpacing
                : CampusControlMetrics.fieldLabelSpacing,
            backgroundRole: .codeBackground,
            labelColorRole: presentation == .padSheet
                ? .messageOptionsSecondaryText
                : .secondaryText,
            fieldTextRole: presentation == .padSheet ? .choiceText : .fieldText,
            fieldHorizontalPadding: presentation == .padSheet
                ? ComposerLayout.padOptionsFieldHorizontalPadding
                : CampusControlMetrics.fieldHorizontalPadding,
            minimumSurfaceHeight: presentation == .padSheet
                ? ComposerLayout.padOptionsFieldSurfaceHeight
                : nil,
            placement: presentation == .padSheet ? .messageOptions : .standard
        ) {
            Button {
                guard !disabled else { return }
                openField = openField == field ? nil : field
            } label: {
                if let selectorFieldImage {
                    Image(uiImage: selectorFieldImage)
                        .resizable()
                        .interpolation(.none)
                        .frame(
                            width: MessageOptionsArtwork.providerFieldContentSize.width,
                            height: MessageOptionsArtwork.providerFieldContentSize.height
                        )
                } else {
                    HStack(spacing: 8) {
                        Text(selectorText)
                            .foregroundStyle(
                                palette.color(
                                    presentation == .padSheet ? .choiceText : .fieldText
                                )
                            )
                            .lineLimit(1)
                            .truncationMode(.tail)
                        Spacer()
                        DesignIcon("DesignSymbolChevronDown", size: 10)
                            .foregroundStyle(
                                palette.color(
                                    presentation == .padSheet
                                        ? .messageOptionsSecondaryText
                                        : .secondaryText
                                )
                            )
                    }
                }
            }
            .frame(maxWidth: .infinity, minHeight: CampusControlMetrics.touchTarget)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .accessibilityLabel("\(title), \(selectorText)")
            .disabled(disabled)
            .opacity(disabled ? 0.55 : 1)
        }
        .overlay(alignment: .topLeading) {
            if openField == field {
                GeometryReader { proxy in
                    let menuWidth = proxy.size.width
                    let emptyChoiceLabel = ComposerLayout.emptyChoiceLabel(
                        field: field,
                        placeholder: placeholder
                    )
                    let menuHeight = ComposerLayout.choiceMenuHeight(
                        choiceCount: options.count + (includesEmptyChoice ? 1 : 0)
                    )
                    choiceMenu(
                        field: field,
                        selectedValue: model.selectorSelectionValue(field, value: value),
                        emptyLabel: emptyChoiceLabel,
                        options: options,
                        menuWidth: menuWidth,
                        menuHeight: menuHeight,
                        includesEmptyChoice: includesEmptyChoice,
                        onSelect: onSelect
                    )
                    .frame(width: menuWidth, height: menuHeight)
                    .offset(
                        y: ComposerLayout.choiceMenuYOffset(
                            opensAbove: (presentation.opensModelMenuAbove && field == .model)
                                || (presentation == .standard
                                    && (field == .thought || field == .model)),
                            fieldHeight: proxy.size.height,
                            menuHeight: menuHeight
                        )
                    )
                }
            }
        }
        .zIndex(openField == field ? 20 : 0)
    }

    private func choiceMenu(
        field: ComposerModel.SelectorField,
        selectedValue: String?,
        emptyLabel: String,
        options: [MessageOptionChoice],
        menuWidth: CGFloat,
        menuHeight: CGFloat,
        includesEmptyChoice: Bool,
        onSelect: @escaping (String?) -> Void
    ) -> some View {
        ScrollView {
            LazyVStack(spacing: ComposerLayout.choiceRowSpacing) {
                if includesEmptyChoice {
                    choiceRow(
                        field: field,
                        title: emptyLabel,
                        selected: ComposerLayout.marksEmptyChoiceSelected(
                            field: field,
                            selectedValue: selectedValue
                        ),
                        disabled: false,
                        monospaced: false,
                        rowWidth: menuWidth - 10
                    ) {
                        withTransaction(Transaction(animation: nil)) {
                            openField = nil
                            onSelect(nil)
                        }
                    }
                }
                ForEach(options) { option in
                    choiceRow(
                        field: field,
                        title: option.label,
                        selected: selectedValue == option.value,
                        disabled: option.disabled,
                        monospaced: true,
                        rowWidth: menuWidth - 10
                    ) {
                        withTransaction(Transaction(animation: nil)) {
                            openField = nil
                            onSelect(option.value)
                        }
                    }
                }
            }
            .padding(.horizontal, ComposerLayout.choiceMenuHorizontalInset)
            .padding(.top, ComposerLayout.choiceMenuTopInset)
            .padding(.bottom, ComposerLayout.choiceMenuBottomInset)
        }
        .scrollIndicators(.hidden)
        .frame(height: menuHeight)
        .background(
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.menuCornerRadius,
                style: .continuous
            )
                .fill(palette.color(ComposerLayout.choiceMenuBackgroundRole))
                .shadow(color: palette.color(.primaryText).opacity(0.18), radius: 12, y: 4)
        )
        .overlay(
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.menuCornerRadius,
                style: .continuous
            )
                .strokeBorder(palette.color(.borderStrong), lineWidth: 1)
        )
    }

    private func choiceRow(
        field: ComposerModel.SelectorField,
        title: String,
        selected: Bool,
        disabled: Bool,
        monospaced: Bool,
        rowWidth: CGFloat,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            HStack(spacing: 8) {
                choiceLabel(
                    field: field,
                    title: title,
                    selected: selected,
                    monospaced: monospaced,
                    width: max(0, rowWidth - 35)
                )
                DesignIcon("DesignSymbolCheckmark", size: 11)
                    .foregroundStyle(palette.color(.choiceSelectedText))
                    .frame(width: 11, height: 13)
                    .offset(x: -4, y: 1)
                    .opacity(selected ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 8)
            .frame(width: rowWidth)
            .frame(minHeight: ComposerLayout.choiceRowHeight)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(selected ? palette.color(.selectedBackground) : Color.clear)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title)
        .disabled(disabled)
        .opacity(disabled ? CampusControlMetrics.disabledOpacity : 1)
    }

    @ViewBuilder
    private func choiceLabel(
        field: ComposerModel.SelectorField,
        title: String,
        selected: Bool,
        monospaced: Bool,
        width: CGFloat
    ) -> some View {
        if width <= ChoiceLabelArtwork.width,
           ChoiceLabelArtwork.canRender(
            palette: palette,
            dynamicTypeSize: dynamicTypeSize
        ),
           let image = ChoiceLabelArtwork.image(
               field: field,
               title: title,
               selected: selected
           )
        {
            Image(uiImage: image)
                .resizable()
                .interpolation(.none)
                .frame(width: ChoiceLabelArtwork.width, height: ChoiceLabelArtwork.height)
                .frame(
                    width: ChoiceLabelArtwork.visibleWidth(availableWidth: width),
                    alignment: .leading
                )
                .clipped()
                .frame(width: width, alignment: .leading)
                .accessibilityHidden(true)
        } else {
                Text(title)
                .campusTextStyle(.choice)
                .foregroundStyle(palette.color(.choiceText))
                .offset(x: monospaced ? ComposerLayout.choiceMonospacedTextHorizontalOffset : 0)
                .frame(width: width, alignment: .leading)
                .lineLimit(1)
                .truncationMode(.tail)
                .multilineTextAlignment(.leading)
                .accessibilityLabel(title)
        }
    }

    private func templateValue(
        field: ComposerModel.SelectorField,
        title: String,
        value: String?,
        placeholder: String
    ) -> some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 14, weight: .medium))
                Text(model.selectorLabel(field, value: value) ?? placeholder)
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

/// The attachment list shown from the count in the composer. Uploading,
/// failed and ready items keep their individual cancel or retry action.
/// The Files and Photos pickers sit directly in this list (issue #315 T8):
/// adding while managing is one step, with no chained source sheet.
struct ComposerAttachmentList: View {
    @ObservedObject var model: ComposerModel
    let onClose: () -> Void
    var showsHeader = true

    @State private var showingFilePicker = false
    @State private var showingPhotoPicker = false
    @State private var photoSelection: [PhotosPickerItem] = []

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            if showsHeader {
                HStack {
                    Text("Attachments")
                        .font(.system(size: 18, weight: .semibold))
                    Text("\(model.draft.attachments.count)")
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(palette.color(.secondaryText))
                    Spacer()
                    Button(action: onClose) {
                        DesignIcon("DesignSymbolXmark", size: 14)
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
            }
            if let error = model.uploadError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(model.draft.attachments) { attachment in
                        attachmentRow(attachment)
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .overlay {
                if model.draft.attachments.isEmpty {
                    Text("No attachments selected.")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.secondaryText))
                }
            }
            HStack(spacing: 8) {
                Button(action: { showingFilePicker = true }) {
                    HStack(spacing: 6) {
                        DesignIcon("DesignSymbolFolder", size: 15)
                        Text("Files")
                    }
                    .font(.system(size: 15, weight: .medium))
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(
                        palette.color(.fieldBackground),
                        in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                    )
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Choose files")

                Button {
                    showingPhotoPicker = true
                } label: {
                    HStack(spacing: 6) {
                        DesignIcon("DesignSymbolPhoto", size: 15)
                        Text("Photos & Videos")
                    }
                    .font(.system(size: 15, weight: .medium))
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(
                        palette.color(.fieldBackground),
                        in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                    )
                }
                .accessibilityLabel("Choose photos or videos")
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .foregroundStyle(palette.color(.primaryText))
        .background(palette.color(.navigationBackground))
        .fileImporter(
            isPresented: $showingFilePicker,
            allowedContentTypes: [.data],
            allowsMultipleSelection: true
        ) { result in
            if let urls = try? result.get() {
                for url in urls {
                    model.importAttachment(from: url)
                }
            }
        }
        .photosPicker(
            isPresented: $showingPhotoPicker,
            selection: $photoSelection,
            matching: .any(of: [.images, .videos])
        )
        .onChange(of: photoSelection) { items in
            for item in items {
                model.importAttachment(from: item)
            }
            photoSelection = []
        }
    }

    private var isPhone: Bool {
        UIDevice.current.userInterfaceIdiom == .phone
    }

    private func attachmentRow(_ attachment: DraftAttachment) -> some View {
        HStack(spacing: 10) {
            DesignIcon(
                attachment.name.lowercased().hasSuffix(".png")
                    ? "DesignSymbolPhoto" : "DesignSymbolDocText",
                size: 16
            )
                .foregroundStyle(palette.color(.secondaryText))
            VStack(alignment: .leading, spacing: 4) {
                Text(attachment.name)
                    .font(.system(size: 12, weight: .medium, design: .monospaced))
                    .fixedSize(horizontal: false, vertical: true)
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
            .frame(maxWidth: .infinity, alignment: .leading)
            Spacer()
            Button {
                if attachment.isPendingUpload, model.progress(for: attachment) == nil {
                    model.startUpload(attachment)
                } else {
                    model.cancelAttachment(attachment)
                }
            } label: {
                DesignIcon(
                    attachment.isPendingUpload && model.progress(for: attachment) == nil
                        ? "DesignSymbolArrowClockwise" : "DesignSymbolXmark",
                    size: 14
                )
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
                        HStack {
                            DesignIcon("DesignSymbolCheckmark", size: 12)
                            Text(option)
                        }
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
                DesignIcon("DesignSymbolPaperclip", size: 12)
                    .foregroundStyle(palette.color(.textSecondary))
                Text(attachment.name)
                    .font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
                if let fraction = model.progress(for: attachment) {
                    ProgressView(value: fraction)
                        .frame(width: 50)
                    Text("\(Int(fraction * 100))%")
                        .font(.caption2)
                        .foregroundStyle(palette.color(.textSecondary))
                    Button {
                        model.cancelAttachment(attachment)
                    } label: {
                        ZStack {
                            Circle().fill(palette.color(.warn).opacity(0.14))
                            DesignIcon("DesignSymbolXmark", size: 9)
                        }
                        .frame(width: 16, height: 16)
                    }
                    .accessibilityLabel("Cancel uploading \(attachment.name)")
                } else if attachment.isUploaded {
                    ZStack {
                        Circle().fill(palette.color(.ok).opacity(0.14))
                        DesignIcon("DesignSymbolCheckmark", size: 9)
                    }
                        .frame(width: 16, height: 16)
                        .foregroundStyle(palette.color(.ok))
                } else {
                    // Failed or never started: retry keeps the same item.
                    Button {
                        model.startUpload(attachment)
                    } label: {
                        ZStack {
                            Circle().fill(palette.color(.warn).opacity(0.14))
                            DesignIcon("DesignSymbolArrowClockwise", size: 10)
                        }
                            .frame(width: 16, height: 16)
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

    private var isPhone: Bool {
        UIDevice.current.userInterfaceIdiom == .phone
    }

    var body: some View {
        let state = model.inputState
        // Issue #315 N2: the send slot morphs through the same five states
        // as the web (disabled/send/stop/queue/submit). The separate Stop
        // button is gone — running+text shows QUEUE, running+empty shows
        // STOP, both in this one slot.
        CampusWrappingActionGroup {
            switch state.primary {
            case .disabled:
                composerAction(title: "Send", disabled: true) {}
            case .send:
                composerAction(
                    title: "Send",
                    image: "arrow.up.circle.fill",
                    disabled: model.isSending || !state.primaryEnabled
                ) {
                    Task { await model.send() }
                }
                // External keyboard: Command+Return sends; plain Return
                // keeps inserting a newline (design §3.4).
                .keyboardShortcut(.return, modifiers: .command)
            case .queue:
                composerAction(
                    title: "Queue",
                    image: "arrow.turn.down.left",
                    disabled: model.isSending || !state.primaryEnabled
                ) {
                    Task { await model.send() }
                }
                .keyboardShortcut(.return, modifiers: .command)
            case .stop:
                composerAction(
                    title: "Stop",
                    image: "stop.fill",
                    role: .destructive,
                    disabled: model.consoleStopping
                ) {
                    confirmingStop = true
                }
            case .submit:
                composerAction(
                    title: "Submit",
                    image: "checkmark",
                    disabled: model.isSending || !state.primaryEnabled
                ) {
                    Task { await model.submitAnswer() }
                }
                composerAction(
                    title: "Interrupt",
                    image: "stop.fill",
                    role: .destructive,
                    disabled: model.consoleStopping
                ) {
                    Task { await model.interrupt() }
                }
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

    @ViewBuilder
    private func composerAction(
        title: String,
        image: String? = nil,
        role: CampusButton.Role = .regular,
        disabled: Bool,
        action: @escaping () -> Void
    ) -> some View {
        if isPhone {
            // Issue #315 N3: icon-only on the phone; the label stays as the
            // accessibility label, and the freed width goes to the editor.
            CampusIconButton(
                systemImage: image ?? "arrow.up.circle.fill",
                accessibilityLabel: title,
                fontSize: 16,
                style: .primary,
                role: role,
                action: action
            )
            .disabled(disabled)
        } else if title == "Stop" {
            CampusButton(
                title: title,
                systemImage: image,
                role: .regular,
                style: .secondary,
                action: action
            )
            .fixedSize(horizontal: true, vertical: false)
            .disabled(disabled)
        } else {
            CampusButton(
                title: title,
                systemImage: image,
                role: role,
                style: .primary,
                action: action
            )
            .fixedSize(horizontal: true, vertical: false)
            .disabled(disabled)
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
enum ComposerTextViewPresentation: Equatable {
    case standard
    case padNewSession
}

struct ComposerTextView: UIViewRepresentable {
    @Binding var text: String
    var prompt: String
    @Binding var focused: Bool
    var presentation: ComposerTextViewPresentation = .standard
    /// The caret position (UTF-16 offset) to apply after a programmatic
    /// text change — the draft's saved cursor.
    var restoreCursor: Int?
    var onCursorChanged: (Int?, Bool) -> Void
    /// Issue #314 P5: called when the user pastes an image into the editor.
    /// The paste does not enter the text; it becomes an attachment.
    var onPasteImage: ((Data) -> Void)? = nil

    /// Height where the editor stops growing and starts scrolling.
    func makeUIView(context: Context) -> UITextView {
        let view = PasteAwareTextView()
        view.onPasteImage = onPasteImage
        let inputFont = CampusTypography.body.scaledUIFont()
        let topInset: CGFloat = presentation == .padNewSession ? 14 : 10
        view.font = inputFont
        view.textColor = UIColor(context.environment.skinPalette.color(.fieldText))
        view.adjustsFontForContentSizeCategory = true
        view.backgroundColor = .clear
        view.textContainerInset = UIEdgeInsets(top: topInset, left: 6, bottom: 10, right: 6)
        view.isScrollEnabled = false
        // Scrolling a long draft stays inside the editor without dismissing
        // its keyboard.
        view.keyboardDismissMode = .none
        view.delegate = context.coordinator
        view.accessibilityLabel = prompt
        let placeholder = UILabel()
        placeholder.text = prompt
        placeholder.font = inputFont
        placeholder.adjustsFontForContentSizeCategory = true
        placeholder.textColor = UIColor(context.environment.skinPalette.color(.textDim))
        placeholder.tag = ComposerTextView.placeholderTag
        placeholder.isUserInteractionEnabled = false
        placeholder.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(placeholder)
        NSLayoutConstraint.activate([
            placeholder.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 12),
            placeholder.topAnchor.constraint(equalTo: view.topAnchor, constant: topInset),
        ])
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        context.coordinator.parent = self
        if let pasteView = view as? PasteAwareTextView {
            pasteView.onPasteImage = onPasteImage
        }
        view.accessibilityLabel = prompt
        view.textColor = UIColor(context.environment.skinPalette.color(.fieldText))
        view.placeholder(tag: ComposerTextView.placeholderTag)?.text = prompt
        context.coordinator.reconcileText(
            in: view,
            text: text,
            restoreCursor: restoreCursor,
            markedRange: view.markedNSRange
        )
        view.placeholder(tag: ComposerTextView.placeholderTag)?.isHidden = !view.text.isEmpty
        // Keep the placeholder on the active skin's dim text color across
        // appearance switches.
        view.placeholder(tag: ComposerTextView.placeholderTag)?.textColor =
            UIColor(context.environment.skinPalette.color(.textDim))
        let grows = view.contentSize.height > ComposerLayout.textMaximumHeight
        if view.isScrollEnabled != grows {
            view.isScrollEnabled = grows
        }
        // Issue #315 N1: once the editor scrolls internally, keep the caret
        // in view; typing at the bottom previously left new text below the
        // visible fold.
        if grows, let selected = view.selectedTextRange {
            let caretOffset = view.offset(
                from: view.beginningOfDocument,
                to: selected.start
            )
            view.scrollRangeToVisible(NSRange(location: caretOffset, length: 0))
        }
        context.coordinator.applyFocusRequest(to: view, focused: focused)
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

    static func dismantleUIView(_ view: UITextView, coordinator: Coordinator) {
        view.resignFirstResponder()
    }

    final class Coordinator: NSObject, UITextViewDelegate {
        private struct PendingTextUpdate {
            var text: String
            var cursor: Int?
            var baseText: String
        }

        private struct TextEdit {
            var range: NSRange
            var replacement: String
        }

        struct TextMergeResult: Equatable {
            var text: String
            var selection: NSRange
        }

        var parent: ComposerTextView
        /// True while the programmatic text change applies; delegate
        /// reports are dropped so no state is written mid view update.
        var suppressDelegateReports = false
        private var lastFocusRequest: Bool?
        private var pendingTextUpdate: PendingTextUpdate?
        private var latestUserText: String?

        init(_ parent: ComposerTextView) {
            self.parent = parent
        }

        /// Focus state is both a report from UITextView and a request from a
        /// user action. Navigation clears the binding, so a false request
        /// must also release the first responder before the page changes.
        func applyFocusRequest(to view: UITextView, focused: Bool) {
            guard lastFocusRequest != focused else { return }
            defer { lastFocusRequest = focused }

            if focused, !view.isFirstResponder {
                view.becomeFirstResponder()
            } else if !focused, view.isFirstResponder {
                view.resignFirstResponder()
            }
        }

        /// Applies an external draft change without replacing active marked
        /// text. The latest external value waits until the input method has
        /// committed or cancelled its candidate.
        func reconcileText(
            in view: UITextView,
            text: String,
            restoreCursor: Int?,
            markedRange: NSRange?
        ) {
            if view.text == text {
                if pendingTextUpdate == nil || latestUserText != text {
                    pendingTextUpdate = nil
                }
                return
            }
            if let markedRange {
                let editor = view.text as NSString
                let safeLocation = min(max(markedRange.location, 0), editor.length)
                let safeRange = NSRange(
                    location: safeLocation,
                    length: min(max(markedRange.length, 0), editor.length - safeLocation)
                )
                pendingTextUpdate = PendingTextUpdate(
                    text: text,
                    cursor: restoreCursor,
                    baseText: editor.replacingCharacters(in: safeRange, with: "")
                )
                latestUserText = nil
                return
            }

            pendingTextUpdate = nil
            latestUserText = nil
            applyText(text, cursor: restoreCursor, to: view, updateBinding: false)
        }

        func textViewDidBeginEditing(_ view: UITextView) {
            lastFocusRequest = true
            if !parent.focused {
                parent.focused = true
            }
        }

        func textViewDidChange(_ view: UITextView) {
            guard !suppressDelegateReports else { return }
            latestUserText = view.text
            parent.text = view.text
            view.invalidateIntrinsicContentSize()
            reportCursor(view)
            updateScrolling(in: view)
        }

        func textViewDidChangeSelection(_ view: UITextView) {
            guard !suppressDelegateReports else { return }
            if finishPendingTextUpdate(in: view) {
                return
            }
            reportCursor(view)
        }

        func textViewDidEndEditing(_ view: UITextView) {
            _ = finishPendingTextUpdate(in: view)
            lastFocusRequest = false
            if parent.focused {
                parent.focused = false
            }
        }

        @discardableResult
        func finishPendingTextUpdate(in view: UITextView) -> Bool {
            guard view.markedTextRange == nil, let update = pendingTextUpdate else {
                return false
            }
            pendingTextUpdate = nil
            let bindingMatchesUserText = latestUserText.map {
                parent.text == $0 && view.text == $0
            } ?? false
            guard parent.text == update.text || bindingMatchesUserText else {
                latestUserText = nil
                return false
            }
            latestUserText = nil
            if update.baseText == view.text {
                applyText(
                    update.text,
                    cursor: update.cursor,
                    to: view,
                    updateBinding: true
                )
                return true
            }
            let merged = Self.mergeText(
                base: update.baseText,
                external: update.text,
                current: view.text,
                currentSelection: view.selectedRange
            )
            applyText(
                merged.text,
                selection: merged.selection,
                to: view,
                updateBinding: true
            )
            return true
        }

        static func mergeText(
            base: String,
            external: String,
            current: String,
            currentSelection: NSRange
        ) -> TextMergeResult {
            let externalEdit = edit(from: base, to: external)
            let localEdit = edit(from: base, to: current)
            if base == current {
                let selectionStart = mapBaseOffset(
                    currentSelection.location,
                    through: externalEdit
                )
                let selectionEnd = mapBaseOffset(
                    NSMaxRange(currentSelection),
                    through: externalEdit
                )
                let externalLength = (external as NSString).length
                let safeStart = min(max(selectionStart, 0), externalLength)
                let safeEnd = min(max(selectionEnd, safeStart), externalLength)
                let selection = NSRange(
                    location: safeStart,
                    length: safeEnd - safeStart
                )
                return TextMergeResult(text: external, selection: selection)
            }

            let target = external as NSString
            let mappedStart = mapBaseOffset(localEdit.range.location, through: externalEdit)
            let localEnd = NSMaxRange(localEdit.range)
            let mappedEnd = mapBaseOffset(localEnd, through: externalEdit)
            let safeStart = min(max(mappedStart, 0), target.length)
            let safeEnd = min(max(mappedEnd, safeStart), target.length)
            let mappedRange = NSRange(location: safeStart, length: safeEnd - safeStart)
            let merged = target.replacingCharacters(
                in: mappedRange,
                with: localEdit.replacement
            )
            let selectionStart = mapCurrentOffset(
                currentSelection.location,
                localEdit: localEdit,
                externalEdit: externalEdit,
                mappedLocalRange: mappedRange
            )
            let selectionEnd = mapCurrentOffset(
                NSMaxRange(currentSelection),
                localEdit: localEdit,
                externalEdit: externalEdit,
                mappedLocalRange: mappedRange
            )
            let mergedLength = (merged as NSString).length
            let safeSelectionStart = min(max(selectionStart, 0), mergedLength)
            let safeSelectionEnd = min(max(selectionEnd, safeSelectionStart), mergedLength)
            return TextMergeResult(
                text: merged,
                selection: NSRange(
                    location: safeSelectionStart,
                    length: safeSelectionEnd - safeSelectionStart
                )
            )
        }

        private static func edit(from base: String, to changed: String) -> TextEdit {
            let baseCharacters = Array(base)
            let changedCharacters = Array(changed)
            let sharedCount = min(baseCharacters.count, changedCharacters.count)
            var prefix = 0
            while prefix < sharedCount,
                  baseCharacters[prefix] == changedCharacters[prefix] {
                prefix += 1
            }

            var suffix = 0
            while suffix < baseCharacters.count - prefix,
                  suffix < changedCharacters.count - prefix,
                  baseCharacters[baseCharacters.count - suffix - 1]
                    == changedCharacters[changedCharacters.count - suffix - 1] {
                suffix += 1
            }

            let baseStart = base.index(base.startIndex, offsetBy: prefix)
            let baseEnd = base.index(base.endIndex, offsetBy: -suffix)
            let changedStart = changed.index(changed.startIndex, offsetBy: prefix)
            let changedEnd = changed.index(changed.endIndex, offsetBy: -suffix)
            return TextEdit(
                range: NSRange(
                    location: base[..<baseStart].utf16.count,
                    length: base[baseStart..<baseEnd].utf16.count
                ),
                replacement: String(changed[changedStart..<changedEnd])
            )
        }

        private static func mapBaseOffset(_ offset: Int, through edit: TextEdit) -> Int {
            let start = edit.range.location
            let end = NSMaxRange(edit.range)
            let replacementLength = (edit.replacement as NSString).length
            if offset <= start {
                return offset
            }
            if offset >= end {
                return start + replacementLength + offset - end
            }
            return start + min(offset - start, replacementLength)
        }

        private static func mapCurrentOffset(
            _ offset: Int,
            localEdit: TextEdit,
            externalEdit: TextEdit,
            mappedLocalRange: NSRange
        ) -> Int {
            let localStart = localEdit.range.location
            let localEnd = NSMaxRange(localEdit.range)
            let replacementLength = (localEdit.replacement as NSString).length
            let currentLocalEnd = localStart + replacementLength
            if offset >= localStart, offset <= currentLocalEnd {
                return mappedLocalRange.location + offset - localStart
            }

            let baseOffset: Int
            if offset < localStart {
                baseOffset = offset
            } else {
                baseOffset = localEnd + offset - currentLocalEnd
            }
            let targetOffset = mapBaseOffset(baseOffset, through: externalEdit)
            if targetOffset <= mappedLocalRange.location {
                return targetOffset
            }
            if targetOffset >= NSMaxRange(mappedLocalRange) {
                return targetOffset + replacementLength - mappedLocalRange.length
            }
            return mappedLocalRange.location
        }

        private func applyText(
            _ text: String,
            cursor: Int?,
            to view: UITextView,
            updateBinding: Bool
        ) {
            let units = (text as NSString).length
            let location = min(max(cursor ?? units, 0), units)
            applyText(
                text,
                selection: NSRange(location: location, length: 0),
                to: view,
                updateBinding: updateBinding
            )
        }

        private func applyText(
            _ text: String,
            selection: NSRange,
            to view: UITextView,
            updateBinding: Bool
        ) {
            let units = (text as NSString).length
            let location = min(max(selection.location, 0), units)
            let length = min(max(selection.length, 0), units - location)
            suppressDelegateReports = true
            view.text = text
            view.selectedRange = NSRange(location: location, length: length)
            view.invalidateIntrinsicContentSize()
            suppressDelegateReports = false

            if updateBinding {
                parent.text = text
                reportCursor(view)
            }
            updateScrolling(in: view)
        }

        private func updateScrolling(in view: UITextView) {
            let grows = view.contentSize.height > ComposerLayout.textMaximumHeight
            if view.isScrollEnabled != grows {
                view.isScrollEnabled = grows
            }
            if grows, let selected = view.selectedTextRange {
                let caretOffset = view.offset(
                    from: view.beginningOfDocument,
                    to: selected.start
                )
                view.scrollRangeToVisible(NSRange(location: caretOffset, length: 0))
            }
        }

        private func reportCursor(_ view: UITextView) {
            parent.onCursorChanged(view.selectedRange.location, view.markedTextRange != nil)
        }
    }
}

private extension UITextView {
    var markedNSRange: NSRange? {
        guard let markedTextRange else { return nil }
        let location = offset(from: beginningOfDocument, to: markedTextRange.start)
        let length = offset(from: markedTextRange.start, to: markedTextRange.end)
        return NSRange(location: location, length: length)
    }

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
                                    DesignIcon("DesignSymbolSquareStack3dUp", size: 11)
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
                                                .fixedSize(horizontal: false, vertical: true)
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


/// A text view that turns image pastes into attachments (issue #314 P5).
/// Text pastes fall through to the standard behavior.
final class PasteAwareTextView: UITextView {
    var onPasteImage: ((Data) -> Void)?

    override func paste(itemProviders: [NSItemProvider]) {
        let imageProviders = itemProviders.filter { $0.canLoadObject(ofClass: UIImage.self) }
        guard !imageProviders.isEmpty else {
            super.paste(itemProviders: itemProviders)
            return
        }

        for provider in imageProviders {
            provider.loadObject(ofClass: UIImage.self) { [weak self] object, _ in
                guard let data = (object as? UIImage)?.pngData() else { return }
                DispatchQueue.main.async {
                    self?.onPasteImage?(data)
                }
            }
        }
    }

    override func paste(_ sender: Any?) {
        let pasteboard = UIPasteboard.general
        // Only divert the paste when there is an image and no plain text;
        // a copied screenshot or photo should become an attachment, while
        // copied text keeps pasting as text.
        // Issue #315 R1: an image paste wins whenever an image is present.
        // iOS often pairs the image with a string representation; requiring
        // string == nil made most real pastes fall through to the text
        // path, which cannot render the image.
        if pasteboard.hasImages,
           let image = pasteboard.image,
           let data = image.pngData() {
            onPasteImage?(data)
            return
        }
        super.paste(sender)
    }
}
