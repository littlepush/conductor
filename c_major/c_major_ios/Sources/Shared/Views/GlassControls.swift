import SwiftUI
import UIKit

/// System symbols used by native Campus screens. The names stay in one
/// place so iPhone and iPad use the same symbol for the same action.
enum CampusSymbol: String, CaseIterable, Sendable {
    case sessions = "sidebar.left"
    case inspector = "sidebar.right"
    case newSession = "plus"
    case search = "magnifyingglass"
    case history = "archivebox"
    case terminal = "terminal"
    case files = "folder"
    case settings = "gearshape"
    case document = "doc.text"
    case image = "photo"
    case attachment = "paperclip"
    case download = "square.and.arrow.down"
    case subagent = "arrow.triangle.branch"
    case provider = "cpu"
    case thinking = "brain"
    case humanRequest = "hand.raised"
    case runNow = "play.fill"
    case edit = "pencil"
    case cancel = "xmark"
    case stop = "stop.fill"
    case completed = "checkmark"
    case waiting = "clock"
    case retry = "arrow.clockwise"
    case options = "slider.horizontal.3"
}

/// Measurements shared by the Campus controls. The component PNGs draw a
/// 35 pt button and 32 pt field surface inside a 44 pt touch target.
enum CampusControlMetrics {
    static let touchTarget: CGFloat = 44
    static let symbolSize: CGFloat = 20
    static let buttonSurfaceHeight: CGFloat = 35
    static let fieldSurfaceHeight: CGFloat = 32
    static let segmentSurfaceHeight: CGFloat = 32
    static let segmentSelectionHeight: CGFloat = 28
    static let segmentSelectionHorizontalInset: CGFloat = 2
    static let segmentSelectionOutlineWidth: CGFloat = 1
    static let controlCornerRadius: CGFloat = 7
    static let segmentSelectionCornerRadius: CGFloat = 6
    static let disabledOpacity = 0.42
    static let pressedOpacity = 0.78
    static let pressedScale = 0.985
}

/// The Campus phone boards place a plain back symbol above the page title
/// instead of using the current system navigation material.
struct CampusPhonePageHeader: View {
    let title: String
    let onBack: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        ZStack(alignment: .topLeading) {
            Button(action: onBack) {
                Image(systemName: "chevron.left")
                    .font(.system(size: 15, weight: .regular))
                    .frame(
                        width: CampusControlMetrics.touchTarget,
                        height: CampusControlMetrics.touchTarget
                    )
            }
            .buttonStyle(.plain)
            .padding(.leading, 6)
            .padding(.top, 40)
            .accessibilityLabel("Back")

            Text(title)
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.primaryText))
                .padding(.leading, 16)
                .padding(.top, 79)
        }
    }
}

// MARK: - Buttons

/// A Campus text button. The 44 pt minimum height is the touch target; the
/// visible rounded rectangle remains aligned with adjacent controls.
struct CampusButton: View {
    enum Role { case regular, destructive }
    enum Style { case primary, secondary, quiet }
    enum Symbol { case save }
    enum SurfaceShape { case roundedRectangle, capsule }

    let title: String
    let systemImage: String?
    var symbol: Symbol? = nil
    var symbolSize: CGFloat = 15
    var role: Role = .regular
    var style: Style = .secondary
    var surfaceShape: SurfaceShape = .roundedRectangle
    var isLoading: Bool = false
    var fillsWidth: Bool = false
    let action: () -> Void

    @Environment(\.skinPalette) private var palette
    @ScaledMetric(relativeTo: .callout) private var horizontalPadding: CGFloat = 18

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                if isLoading {
                    ProgressView()
                        .controlSize(.small)
                        .tint(labelColor)
                } else if symbol == .save {
                    CampusSaveIcon(color: iconColor)
                } else if let systemImage {
                    Image(systemName: systemImage)
                        .font(.system(size: symbolSize, weight: .medium))
                        .foregroundStyle(iconColor)
                }
                Text(title)
                    .campusTextStyle(.control)
                    .multilineTextAlignment(.center)
                    .foregroundStyle(labelColor)
            }
            .padding(.horizontal, horizontalPadding)
            .frame(maxWidth: style == .primary || fillsWidth ? .infinity : nil)
        }
        .buttonStyle(CampusButtonStyle(
            style: style,
            surfaceShape: surfaceShape,
            palette: palette
        ))
        .disabled(isLoading)
        .accessibilityLabel(title)
    }

    private var labelColor: Color {
        if style == .primary {
            return palette.color(.primaryActionText)
        }
        return role == .destructive
            ? palette.color(.failure)
            : palette.color(.primaryText)
    }

    private var iconColor: Color {
        role == .destructive ? palette.color(.failure) : labelColor
    }
}

private struct CampusSaveIcon: View {
    let color: Color

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                .stroke(color, lineWidth: 1.5)
            Path { path in
                path.move(to: CGPoint(x: 5, y: 1))
                path.addLine(to: CGPoint(x: 5, y: 7))
                path.addLine(to: CGPoint(x: 13, y: 7))
                path.addLine(to: CGPoint(x: 13, y: 1))
            }
            .stroke(color, style: StrokeStyle(lineWidth: 1.5, lineJoin: .round))
            RoundedRectangle(cornerRadius: 1, style: .continuous)
                .stroke(color, lineWidth: 1.5)
                .frame(width: 8, height: 5)
                .offset(y: 4.5)
        }
        .frame(width: 18, height: 18)
        .accessibilityHidden(true)
    }
}

private struct CampusButtonStyle: ButtonStyle {
    let style: CampusButton.Style
    let surfaceShape: CampusButton.SurfaceShape
    let palette: SkinPalette
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .callout) private var surfaceHeight =
        CampusControlMetrics.buttonSurfaceHeight

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .frame(minHeight: CampusControlMetrics.touchTarget)
            .background { buttonBackground }
            .overlay { buttonBorder }
            .contentShape(Rectangle())
            .opacity(opacity(isPressed: configuration.isPressed))
            .scaleEffect(
                configuration.isPressed && !reduceMotion
                    ? CampusControlMetrics.pressedScale : 1
            )
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
    }

    @ViewBuilder
    private var buttonBackground: some View {
        switch surfaceShape {
        case .roundedRectangle:
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.controlCornerRadius,
                style: .continuous
            )
            .fill(background)
            .frame(height: surfaceHeight)
        case .capsule:
            Capsule(style: .continuous)
                .fill(background)
                .frame(height: surfaceHeight)
        }
    }

    @ViewBuilder
    private var buttonBorder: some View {
        switch surfaceShape {
        case .roundedRectangle:
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.controlCornerRadius,
                style: .continuous
            )
            .strokeBorder(borderColor, lineWidth: style == .quiet ? 0 : 1)
            .frame(height: surfaceHeight)
        case .capsule:
            Capsule(style: .continuous)
                .strokeBorder(borderColor, lineWidth: style == .quiet ? 0 : 1)
                .frame(height: surfaceHeight)
        }
    }

    private var background: LinearGradient {
        let colors: [Color]
        switch style {
        case .primary:
            colors = [palette.color(.primaryActionTop), palette.color(.primaryActionBottom)]
        case .secondary:
            colors = [palette.color(.controlBackground), palette.color(.controlBackground)]
        case .quiet:
            colors = [.clear, .clear]
        }
        return LinearGradient(colors: colors, startPoint: .top, endPoint: .bottom)
    }

    private var borderColor: Color {
        switch style {
        case .primary: palette.color(.activeText).opacity(0.12)
        case .secondary: palette.color(.metadataText).opacity(0.18)
        case .quiet: .clear
        }
    }

    private func opacity(isPressed: Bool) -> Double {
        guard isEnabled else { return CampusControlMetrics.disabledOpacity }
        return isPressed ? CampusControlMetrics.pressedOpacity : 1
    }
}

/// Secondary button surface retained for labels that build their own button
/// content. New buttons should use `CampusButton` directly.
struct CampusButtonBackground: View {
    let palette: SkinPalette

    var body: some View {
        RoundedRectangle(cornerRadius: 10, style: .continuous)
            .fill(palette.color(.controlBackground))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .strokeBorder(palette.color(.metadataText).opacity(0.18), lineWidth: 1)
            )
    }
}

/// A symbol button with a 20 pt symbol inside a 44 pt touch target.
struct CampusIconButton: View {
    let systemImage: String
    let accessibilityLabel: String
    var fontSize: CGFloat = CampusControlMetrics.symbolSize
    let action: () -> Void

    @Environment(\.skinPalette) private var palette

    init(
        systemImage: String,
        accessibilityLabel: String,
        fontSize: CGFloat = CampusControlMetrics.symbolSize,
        action: @escaping () -> Void
    ) {
        self.systemImage = systemImage
        self.accessibilityLabel = accessibilityLabel
        self.fontSize = fontSize
        self.action = action
    }

    init(
        symbol: CampusSymbol,
        accessibilityLabel: String,
        fontSize: CGFloat = CampusControlMetrics.symbolSize,
        action: @escaping () -> Void
    ) {
        self.init(
            systemImage: symbol.rawValue,
            accessibilityLabel: accessibilityLabel,
            fontSize: fontSize,
            action: action
        )
    }

    var body: some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.system(size: fontSize, weight: .regular))
                .foregroundStyle(palette.color(.primaryText))
                .frame(
                    width: CampusControlMetrics.touchTarget,
                    height: CampusControlMetrics.touchTarget
                )
                .background(
                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .fill(palette.color(.controlBackground))
                )
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityLabel)
    }
}

// MARK: - Cards, fields, and rows

struct CampusCardBackground: View {
    let palette: SkinPalette
    var cornerRadius: CGFloat = 12

    var body: some View {
        RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
            .fill(palette.color(.controlBackground))
            .overlay(
                RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                    .strokeBorder(palette.color(.metadataText).opacity(0.12), lineWidth: 1)
            )
    }
}

enum CampusFieldState: Sendable {
    case normal
    case focused
    case error
}

/// A label and field container shared by connection and settings forms.
struct CampusField<Content: View>: View {
    let title: String
    var monospaced = false
    var state: CampusFieldState = .normal
    @ViewBuilder let content: Content

    @Environment(\.skinPalette) private var palette
    @ScaledMetric(relativeTo: .body) private var surfaceHeight =
        CampusControlMetrics.fieldSurfaceHeight

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title)
                .campusTextStyle(.caption)
                .foregroundStyle(labelColor)
            content
                .font(monospaced ? NativeFont.mono(14) : NativeFont.body(14))
                .foregroundStyle(palette.color(.fieldText))
                .padding(.horizontal, 12)
                .frame(minHeight: CampusControlMetrics.touchTarget, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(
                        cornerRadius: CampusControlMetrics.controlCornerRadius,
                        style: .continuous
                    )
                        .fill(palette.color(.fieldBackground))
                        .frame(height: surfaceHeight),
                    alignment: .top
                )
                .overlay(
                    RoundedRectangle(
                        cornerRadius: CampusControlMetrics.controlCornerRadius,
                        style: .continuous
                    )
                        .strokeBorder(borderColor, lineWidth: state == .normal ? 0 : 1)
                        .frame(height: surfaceHeight),
                    alignment: .top
                )
        }
    }

    private var labelColor: Color {
        state == .error ? palette.color(.failure) : palette.color(.secondaryText)
    }

    private var borderColor: Color {
        switch state {
        case .normal: .clear
        case .focused: palette.color(.activeText)
        case .error: palette.color(.failure)
        }
    }
}

struct CampusTextField: View {
    let title: String
    var monospaced: Bool
    @Binding var text: String
    var prompt: String
    var errorMessage: String?
    var keyboardType: UIKeyboardType
    var autocorrectionType: UITextAutocorrectionType
    var autocapitalizationType: UITextAutocapitalizationType
    var textContentType: UITextContentType?
    var isSecure: Bool
    var revealsSecureText: Binding<Bool>?

    @Environment(\.skinPalette) private var palette
    @State private var isFocused = false

    init(
        title: String,
        monospaced: Bool = false,
        text: Binding<String>,
        prompt: String = "",
        errorMessage: String? = nil,
        keyboardType: UIKeyboardType = .default,
        autocorrectionType: UITextAutocorrectionType? = nil,
        autocapitalizationType: UITextAutocapitalizationType? = nil,
        textContentType: UITextContentType? = nil,
        isSecure: Bool = false,
        revealsSecureText: Binding<Bool>? = nil
    ) {
        self.title = title
        self.monospaced = monospaced
        _text = text
        self.prompt = prompt
        self.errorMessage = errorMessage
        self.keyboardType = keyboardType
        self.autocorrectionType = autocorrectionType ?? (monospaced ? .no : .default)
        self.autocapitalizationType = autocapitalizationType
            ?? (monospaced ? .none : .sentences)
        self.textContentType = textContentType
        self.isSecure = isSecure
        self.revealsSecureText = revealsSecureText
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            CampusField(title: title, monospaced: monospaced, state: fieldState) {
                HStack(spacing: 4) {
                    CampusNativeTextField(
                        title: title,
                        prompt: prompt,
                        monospaced: monospaced,
                        textColor: UIColor(palette.color(.fieldText)),
                        tintColor: UIColor(palette.color(.activeText)),
                        keyboardType: keyboardType,
                        autocorrectionType: autocorrectionType,
                        autocapitalizationType: autocapitalizationType,
                        textContentType: textContentType,
                        isSecure: isSecure && !(revealsSecureText?.wrappedValue ?? false),
                        text: $text,
                        isFocused: $isFocused
                    )
                    .frame(
                        maxWidth: .infinity,
                        minHeight: CampusControlMetrics.touchTarget,
                        alignment: .leading
                    )
                    .contentShape(Rectangle())

                    if let revealsSecureText {
                        Button {
                            revealsSecureText.wrappedValue.toggle()
                        } label: {
                            Image(
                                systemName: revealsSecureText.wrappedValue
                                    ? "eye.slash" : "eye"
                            )
                            .frame(width: 32, height: 32)
                        }
                        .frame(
                            width: CampusControlMetrics.touchTarget,
                            height: CampusControlMetrics.touchTarget
                        )
                        .contentShape(Rectangle())
                        .buttonStyle(.plain)
                        .accessibilityLabel(
                            revealsSecureText.wrappedValue
                                ? "Hide credential" : "Show credential"
                        )
                    }
                }
            }
            .contentShape(Rectangle())
            .onTapGesture {
                isFocused = true
            }
            if let errorMessage, !errorMessage.isEmpty {
                Text(errorMessage)
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.failure))
            }
        }
    }

    private var fieldState: CampusFieldState {
        if errorMessage?.isEmpty == false { return .error }
        return isFocused ? .focused : .normal
    }
}

private struct CampusNativeTextField: UIViewRepresentable {
    let title: String
    let prompt: String
    let monospaced: Bool
    let textColor: UIColor
    let tintColor: UIColor
    let keyboardType: UIKeyboardType
    let autocorrectionType: UITextAutocorrectionType
    let autocapitalizationType: UITextAutocapitalizationType
    let textContentType: UITextContentType?
    let isSecure: Bool
    @Binding var text: String
    @Binding var isFocused: Bool

    func makeCoordinator() -> Coordinator {
        Coordinator(parent: self)
    }

    func makeUIView(context: Context) -> UITextField {
        let textField = UITextField(frame: .zero)
        textField.borderStyle = .none
        textField.backgroundColor = .clear
        textField.delegate = context.coordinator
        textField.addTarget(
            context.coordinator,
            action: #selector(Coordinator.textChanged(_:)),
            for: .editingChanged
        )
        return textField
    }

    func updateUIView(_ textField: UITextField, context: Context) {
        context.coordinator.parent = self
        if textField.isSecureTextEntry != isSecure {
            textField.isSecureTextEntry = isSecure
        }
        if textField.text != text {
            textField.text = text
        }
        textField.placeholder = prompt
        textField.textColor = textColor
        textField.tintColor = tintColor
        textField.accessibilityLabel = title
        textField.keyboardType = keyboardType
        textField.autocorrectionType = autocorrectionType
        textField.autocapitalizationType = autocapitalizationType
        textField.textContentType = textContentType
        let baseFont = monospaced
            ? UIFont.monospacedSystemFont(ofSize: 14, weight: .regular)
            : UIFont.systemFont(ofSize: 14, weight: .regular)
        textField.font = UIFontMetrics(forTextStyle: .body).scaledFont(for: baseFont)
        textField.adjustsFontForContentSizeCategory = true

        if isFocused, !textField.isFirstResponder {
            DispatchQueue.main.async {
                textField.becomeFirstResponder()
            }
        } else if !isFocused, textField.isFirstResponder {
            textField.resignFirstResponder()
        }
    }

    final class Coordinator: NSObject, UITextFieldDelegate {
        var parent: CampusNativeTextField

        init(parent: CampusNativeTextField) {
            self.parent = parent
        }

        @objc func textChanged(_ sender: UITextField) {
            parent.text = sender.text ?? ""
        }

        func textFieldDidBeginEditing(_ textField: UITextField) {
            parent.isFocused = true
        }

        func textFieldDidEndEditing(_ textField: UITextField) {
            parent.isFocused = false
        }
    }
}

private struct CampusSelectableRowModifier: ViewModifier {
    let isSelected: Bool
    let cornerRadius: CGFloat
    @Environment(\.skinPalette) private var palette

    func body(content: Content) -> some View {
        content
            .frame(minHeight: CampusControlMetrics.touchTarget)
            .background(
                RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                    .fill(isSelected ? palette.color(.selectedBackground) : Color.clear)
            )
            .contentShape(Rectangle())
            .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

extension View {
    /// Gives a selectable row the shared Campus fill and touch height.
    func campusSelectableRow(isSelected: Bool, cornerRadius: CGFloat = 9) -> some View {
        modifier(CampusSelectableRowModifier(isSelected: isSelected, cornerRadius: cornerRadius))
    }
}

// MARK: - Labels and segmented controls

struct CampusSectionHeader: View {
    let title: String
    @Environment(\.skinPalette) private var palette

    var body: some View {
        Text(title)
            .font(NativeFont.body(15, weight: .semibold))
            .foregroundStyle(palette.color(.primaryText))
    }
}

struct CampusSegmentedControl<Option: Identifiable & Hashable>: View {
    let options: [Option]
    let title: (Option) -> String
    @Binding var selection: Option

    @Environment(\.skinPalette) private var palette
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .footnote) private var surfaceHeight =
        CampusControlMetrics.segmentSurfaceHeight
    @ScaledMetric(relativeTo: .footnote) private var selectionHeight =
        CampusControlMetrics.segmentSelectionHeight
    @Namespace private var indicatorNamespace

    var body: some View {
        HStack(spacing: 2) {
            ForEach(options) { option in
                segment(option)
            }
        }
        .frame(minHeight: CampusControlMetrics.touchTarget)
        .background(
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.controlCornerRadius,
                style: .continuous
            )
                .fill(palette.color(.fieldBackground))
                .frame(height: surfaceHeight)
        )
    }

    @ViewBuilder
    private func segment(_ option: Option) -> some View {
        let selected = option == selection
        Button {
            if reduceMotion {
                selection = option
            } else {
                withAnimation(.easeOut(duration: 0.16)) {
                    selection = option
                }
            }
        } label: {
            Text(title(option))
                .font(NativeFont.body(13, weight: selected ? .medium : .regular))
                .foregroundStyle(
                    selected ? palette.color(.activeText) : palette.color(.secondaryText)
                )
                .frame(
                    maxWidth: .infinity,
                    minHeight: CampusControlMetrics.touchTarget
                )
                .background {
                    if selected {
                        RoundedRectangle(
                            cornerRadius: CampusControlMetrics.segmentSelectionCornerRadius,
                            style: .continuous
                        )
                            .fill(palette.color(.selectedBackground))
                            .overlay {
                                RoundedRectangle(
                                    cornerRadius: CampusControlMetrics.segmentSelectionCornerRadius,
                                    style: .continuous
                                )
                                .strokeBorder(
                                    palette.color(.borderStrong),
                                    lineWidth: CampusControlMetrics.segmentSelectionOutlineWidth
                                )
                            }
                            .padding(
                                .horizontal,
                                CampusControlMetrics.segmentSelectionHorizontalInset
                            )
                            .frame(height: selectionHeight)
                            .matchedGeometryEffect(id: "indicator", in: indicatorNamespace)
                    }
                }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(title(option))
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

// MARK: - Status banner

struct CampusErrorBanner: View {
    let title: String
    var detail: String? = nil

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(NativeFont.body(14, weight: .semibold))
                .foregroundStyle(palette.color(.failure))
            if let detail, !detail.isEmpty {
                Text(detail)
                    .font(NativeFont.body(13))
                    .foregroundStyle(palette.color(.secondaryText))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(palette.color(.errSoft))
        )
    }
}

// Existing settings pages keep these names until their page-specific Campus
// work is completed. They resolve to the shared native controls above.
typealias GlassPillButton = CampusButton
typealias GlassPillBackground = CampusButtonBackground
typealias GlassIconButton = CampusIconButton
typealias GlassCardBackground = CampusCardBackground
typealias GlassField = CampusField
typealias GlassTextField = CampusTextField

extension View {
    @ViewBuilder
    func campusNavigationBarHidden(_ hidden: Bool) -> some View {
        if hidden {
            toolbar(.hidden, for: .navigationBar)
        } else {
            self
        }
    }
}
typealias GlassSectionHeader = CampusSectionHeader
typealias GlassSegmentedControl = CampusSegmentedControl
typealias GlassErrorBanner = CampusErrorBanner
