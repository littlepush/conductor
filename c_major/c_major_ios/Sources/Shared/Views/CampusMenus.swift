import SwiftUI

// Phase-2 controls plan §4.2: one panel primitive serves the dropdown
// select, the "⋯" menu and the slash skill menu, so panel metrics, item
// states and scrolling behavior stay identical everywhere.

/// The shared floating panel: panel background, hairline border, radius 10,
/// soft shadow, 8 pt padding, at most 10 rows before the content scrolls.
struct CampusMenuPanel<Content: View>: View {
    @ViewBuilder let content: Content

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: CampusControlMetrics.menuRowSpacing) {
            ScrollView {
                VStack(alignment: .leading, spacing: CampusControlMetrics.menuRowSpacing) {
                    content
                }
                .padding(CampusControlMetrics.menuPadding)
            }
            .frame(maxHeight: maxHeight)
        }
        .background(
            RoundedRectangle(cornerRadius: CampusControlMetrics.menuCornerRadius, style: .continuous)
                .fill(palette.color(.optionsPanelBackground))
                .shadow(color: palette.color(.primaryText).opacity(0.18), radius: 12, y: 4)
        )
        .overlay(
            RoundedRectangle(cornerRadius: CampusControlMetrics.menuCornerRadius, style: .continuous)
                .strokeBorder(palette.color(.metadataText).opacity(0.18), lineWidth: 1)
        )
        .accessibilityElement(children: .contain)
    }

    private var maxHeight: CGFloat {
        CGFloat(CampusControlMetrics.menuMaxVisibleRows)
            * CampusControlMetrics.menuRowHeight
            + CampusControlMetrics.menuRowSpacing
            * CGFloat(CampusControlMetrics.menuMaxVisibleRows - 1)
            + CampusControlMetrics.menuPadding * 2
    }
}

/// One menu row: 28 pt visible height inside a 44 pt touch area, radius 7,
/// optional leading icon, optional trailing value or checkmark.
struct CampusMenuItem: View {
    let title: String
    var detail: String? = nil
    var isSelected: Bool = false
    var showsCheckmark: Bool = false
    var isDestructive: Bool = false
    var isDisabled: Bool = false
    let action: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Text(title)
                    .campusTextStyle(.control)
                    .foregroundStyle(titleColor)
                Spacer(minLength: 8)
                if let detail {
                    Text(detail)
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.secondaryText))
                        .lineLimit(1)
                }
                if showsCheckmark {
                    DesignIcon("DesignSymbolCheckmark", size: 14)
                        .foregroundStyle(palette.color(.activeText))
                }
            }
            // 28 pt visible row (tinted when selected) inside the 44 pt
            // touch area the plan requires.
            .padding(.horizontal, CampusControlMetrics.fieldHorizontalPadding)
            .frame(height: CampusControlMetrics.menuRowHeight)
            .frame(maxWidth: .infinity)
            .background(
                RoundedRectangle(cornerRadius: CampusControlMetrics.controlCornerRadius, style: .continuous)
                    .fill(isSelected ? palette.color(.selectedBackground) : Color.clear)
            )
            .frame(minHeight: CampusControlMetrics.touchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(isDisabled)
        .opacity(isDisabled ? CampusControlMetrics.disabledOpacity : 1)
        .accessibilityLabel(title + (detail.map { ", " + $0 } ?? ""))
        .accessibilityAddTraits(isSelected ? [.isSelected] : [])
    }

    private var titleColor: Color {
        if isDestructive { return palette.color(.failure) }
        if isSelected { return palette.color(.activeText) }
        return palette.color(.primaryText)
    }
}

/// Non-interactive group header inside a menu panel.
struct CampusMenuGroupHeader: View {
    let title: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Text(title)
            .campusTextStyle(.caption)
            .foregroundStyle(palette.color(.secondaryText))
            .padding(.horizontal, CampusControlMetrics.fieldHorizontalPadding)
            .frame(minHeight: CampusControlMetrics.menuRowHeight + 8, alignment: .leading)
    }
}

/// A form dropdown: the trigger reuses the field anatomy (32 pt visible
/// surface, 44 pt touch, radius 7, 12 pt inset) with the current value and
/// a trailing chevron; opening reveals the shared menu panel below.
struct CampusSelect<Option: Identifiable & Hashable>: View {
    let title: String
    let options: [Option]
    let optionTitle: (Option) -> String
    @Binding var selection: Option
    var hasError: Bool = false

    @State private var isOpen = false
    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: CampusControlMetrics.fieldLabelSpacing + 3) {
            Text(title)
                .campusTextStyle(.control)
                .foregroundStyle(hasError ? palette.color(.failure) : palette.color(.primaryText))

            Button {
                isOpen.toggle()
            } label: {
                HStack(spacing: CampusControlMetrics.fieldAccessorySpacing + 4) {
                    Text(optionTitle(selection))
                        .campusTextStyle(.control)
                        .foregroundStyle(palette.color(.fieldText))
                        .lineLimit(1)
                    Spacer(minLength: 0)
                    if let icon = DesignIcon(symbolName: "chevron.down", size: 14) {
                        icon
                            .foregroundStyle(palette.color(.secondaryText))
                            .rotationEffect(.degrees(isOpen ? 180 : 0))
                    }
                }
                .padding(.horizontal, CampusControlMetrics.fieldHorizontalPadding)
                .frame(minHeight: CampusControlMetrics.touchTarget)
                .background(
                    RoundedRectangle(cornerRadius: CampusControlMetrics.controlCornerRadius, style: .continuous)
                        .fill(palette.color(.fieldBackground))
                        .frame(height: CampusControlMetrics.fieldSurfaceHeight)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: CampusControlMetrics.controlCornerRadius, style: .continuous)
                        .strokeBorder(borderColor, lineWidth: 1)
                        .frame(height: CampusControlMetrics.fieldSurfaceHeight)
                )
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(title): \(optionTitle(selection))")
            .accessibilityHint("Double tap to choose")

            if isOpen {
                CampusMenuPanel {
                    ForEach(options) { option in
                        CampusMenuItem(
                            title: optionTitle(option),
                            isSelected: option == selection,
                            showsCheckmark: option == selection
                        ) {
                            selection = option
                            isOpen = false
                        }
                    }
                }
                .frame(maxWidth: .infinity)
                .transition(.opacity)
                .accessibilityIdentifier("select-panel-\(title.lowercased())")
            }
        }
    }

    private var borderColor: Color {
        if hasError { return palette.color(.failure) }
        if isOpen { return palette.color(.brandAccent) }
        return .clear
    }
}

/// One skill offered by the slash menu.
struct CampusSkillMenuItem: Identifiable, Hashable {
    let id: String
    let name: String
    let description: String
    let source: String

    init(id: String = UUID().uuidString, name: String, description: String, source: String) {
        self.id = id
        self.name = name
        self.description = description
        self.source = source
    }
}

/// The slash-command suggestion panel (phase-2 controls plan §4.2). It is a
/// pure presentation component: the owner computes the visible items, the
/// empty-state copy and runs `onPick`; text insertion stays with the model
/// (`ComposerModel.pickSkill`), which writes `/name ` and moves the caret.
struct CampusSkillMenuPanel: View {
    let items: [CampusSkillMenuItem]
    /// Which empty-state copy applies: no data at all vs nothing matched.
    var noData: Bool = false
    let onPick: (CampusSkillMenuItem) -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        CampusMenuPanel {
            if items.isEmpty {
                Text(noData
                     ? "No skills available from the current provider"
                     : "No matching skills")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .frame(maxWidth: .infinity, minHeight: CampusControlMetrics.touchTarget)
                    .accessibilityIdentifier("skill-menu-empty")
            } else {
                ForEach(items) { item in
                    skillRow(item)
                }
            }
            footer
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("skill-menu-panel")
    }

    private func skillRow(_ item: CampusSkillMenuItem) -> some View {
        Button {
            onPick(item)
        } label: {
            HStack(spacing: 8) {
                // Icon comes from the Penpot-exported asset only; there is
                // no code-drawn fallback by design (icon rule, task #312).
                DesignIcon("DesignSymbolSparkles", size: 14)
                    .foregroundStyle(palette.color(.activeText))
                Text(item.name)
                    .campusTextStyle(.control)
                    .foregroundStyle(palette.color(.primaryText))
                Text(item.source)
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .lineLimit(1)
                Spacer(minLength: 8)
                Text(item.description)
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .lineLimit(1)
                    .truncationMode(.tail)
            }
            .padding(.horizontal, CampusControlMetrics.fieldHorizontalPadding)
            .frame(height: CampusControlMetrics.menuRowHeight)
            .frame(maxWidth: .infinity)
            .frame(minHeight: CampusControlMetrics.touchTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(item.name), \(item.source), \(item.description)")
        .accessibilityIdentifier("skill-row-\(item.name)")
    }

    private var footer: some View {
        Text("\(items.count) skills · tap to insert")
            .campusTextStyle(.caption)
            .foregroundStyle(palette.color(.secondaryText))
            .padding(.horizontal, CampusControlMetrics.fieldHorizontalPadding)
            .frame(minHeight: CampusControlMetrics.menuRowHeight, alignment: .leading)
            .accessibilityIdentifier("skill-menu-footer")
    }
}
