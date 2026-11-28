import SwiftUI

/// Switch control (phase-2 controls plan §4.3). Visible track 40 × 24 with
/// a 20 pt knob; the touch target is 44 × 44. `leadingLabel`/`trailingLabel`
/// place the caption on one side; with neither the switch stands alone.
struct CampusToggle: View {
    enum LabelSide { case none, leading, trailing }

    @Binding var isOn: Bool
    var labelSide: LabelSide = .none
    var label: String = "Enabled"

    @Environment(\.skinPalette) private var palette
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: CampusControlMetrics.fieldAccessorySpacing + 4) {
            if labelSide == .leading { labelView }
            track
            if labelSide == .trailing { labelView }
        }
        .frame(minWidth: CampusControlMetrics.touchTarget,
               minHeight: CampusControlMetrics.touchTarget)
        .contentShape(Rectangle())
        .onTapGesture { setOn(!isOn) }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(labelSide == .none ? "Toggle" : label)
        .accessibilityValue(isOn ? "On" : "Off")
        .accessibilityHint("Double tap to toggle")
        .accessibilityAddTraits(.isButton)
    }

    private var labelView: some View {
        Text(label)
            .campusTextStyle(.control)
            .foregroundStyle(palette.color(.primaryText))
    }

    private var track: some View {
        ZStack {
            Capsule(style: .continuous)
                .fill(isOn
                      ? palette.color(.brandAccent)
                      : palette.color(.fieldBackground))
            Capsule(style: .continuous)
                .strokeBorder(
                    isOn ? Color.clear : palette.color(.secondaryText).opacity(0.5),
                    lineWidth: 1
                )
            Circle()
                .fill(isOn
                      ? palette.color(.contentBackground)
                      : palette.color(.secondaryText))
                .frame(
                    width: CampusControlMetrics.toggleKnobDiameter,
                    height: CampusControlMetrics.toggleKnobDiameter
                )
                .offset(x: knobOffset)
        }
        .frame(
            width: CampusControlMetrics.toggleTrackWidth,
            height: CampusControlMetrics.toggleTrackHeight
        )
        .animation(
            reduceMotion ? nil : .easeOut(duration: 0.16),
            value: isOn
        )
    }

    private var knobOffset: CGFloat {
        let travel = (CampusControlMetrics.toggleTrackWidth
                      - CampusControlMetrics.toggleKnobDiameter) / 2 - 2
        return isOn ? travel : -travel
    }

    private func setOn(_ value: Bool) {
        if reduceMotion {
            isOn = value
        } else {
            withAnimation(.easeOut(duration: 0.16)) { isOn = value }
        }
    }
}

// MARK: - Search field

/// Search input with a leading magnifier icon, a clear button while typing,
/// and an optional suggestion panel that reuses `CampusMenuPanel`
/// (phase-4 decomposition plan §4.1).
struct CampusSearchField: View {
    var placeholder: String = "Search"
    @Binding var text: String
    var suggestions: [String] = []
    var noResultsText: String = "No matching skills"
    var onPick: (String) -> Void = { _ in }
    /// External focus driver (for example a Command+F shortcut). When nil
    /// the field keeps its own editing state.
    var focus: Binding<Bool>? = nil

    @State private var isEditing = false

    @Environment(\.skinPalette) private var palette

    /// The responder binding handed to the native field: the caller's
    /// binding when provided, otherwise the internal state.
    private var isFocusedBinding: Binding<Bool> {
        if let focus { return focus }
        return Binding(
            get: { isEditing },
            set: { isEditing = $0 }
        )
    }

    private var filtered: [String] {
        let lowered = text.lowercased()
        guard !lowered.isEmpty else { return suggestions }
        return suggestions.filter { $0.lowercased().contains(lowered) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: CampusControlMetrics.menuSpacingBelowTrigger) {
            HStack(spacing: CampusControlMetrics.fieldAccessorySpacing + 4) {
                DesignIcon("DesignSymbolMagnifyingglass", size: 16)
                    .foregroundStyle(palette.color(.secondaryText))
                CampusNativeTextField(
                    title: placeholder,
                    prompt: placeholder,
                    monospaced: false,
                    textColor: UIColor(palette.color(.fieldText)),
                    tintColor: UIColor(palette.color(.activeText)),
                    keyboardType: .default,
                    autocorrectionType: .no,
                    autocapitalizationType: .none,
                    textContentType: nil,
                    isSecure: false,
                    text: $text,
                    isFocused: isFocusedBinding
                )
                .frame(
                    maxWidth: .infinity,
                    minHeight: CampusControlMetrics.touchTarget,
                    alignment: .leading
                )
                .contentShape(Rectangle())
                if !text.isEmpty {
                    Button {
                        text = ""
                    } label: {
                        DesignIcon("DesignSymbolXmark", size: 14)
                            .foregroundStyle(palette.color(.secondaryText))
                            .frame(
                                width: CampusControlMetrics.touchTarget,
                                height: CampusControlMetrics.touchTarget
                            )
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Clear search")
                }
            }
            .padding(.horizontal, CampusControlMetrics.fieldHorizontalPadding)
            .frame(minHeight: CampusControlMetrics.touchTarget)
            .background(
                RoundedRectangle(
                    cornerRadius: CampusControlMetrics.controlCornerRadius,
                    style: .continuous
                )
                .fill(palette.color(.fieldBackground))
                .frame(height: CampusControlMetrics.fieldSurfaceHeight)
            )
            .overlay(
                RoundedRectangle(
                    cornerRadius: CampusControlMetrics.controlCornerRadius,
                    style: .continuous
                )
                .strokeBorder(
                    isEditing ? palette.color(.brandAccent) : Color.clear,
                    lineWidth: 1
                )
                .frame(height: CampusControlMetrics.fieldSurfaceHeight)
            )
            .contentShape(Rectangle())
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("search-field")

            if isEditing {
                CampusMenuPanel {
                    if filtered.isEmpty {
                        Text(noResultsText)
                            .campusTextStyle(.caption)
                            .foregroundStyle(palette.color(.secondaryText))
                            .frame(
                                maxWidth: .infinity,
                                minHeight: CampusControlMetrics.touchTarget
                            )
                            .accessibilityIdentifier("search-no-results")
                    } else {
                        ForEach(filtered, id: \.self) { suggestion in
                            CampusMenuItem(
                                title: suggestion,
                                isSelected: suggestion == text
                            ) {
                                // Picking fills the field, closes the panel
                                // and dismisses the keyboard (rule R1).
                                text = suggestion
                                isEditing = false
                                dismissKeyboard()
                                onPick(suggestion)
                            }
                        }
                    }
                }
                .frame(maxWidth: .infinity)
                .accessibilityIdentifier("search-panel")
            }
        }
    }

    private var panelVisible: Bool {
        let editing = focus?.wrappedValue ?? isEditing
        return editing && !suggestions.isEmpty
    }

    /// Rule R1 (task #311): picking from a menu dismisses the keyboard.
    private func dismissKeyboard() {
        UIApplication.shared.sendAction(
            #selector(UIResponder.resignFirstResponder),
            to: nil,
            from: nil,
            for: nil
        )
    }

    private var prompt: Text {
        Text(placeholder)
            .foregroundStyle(palette.color(.secondaryText))
            .font(.body)
    }
}
