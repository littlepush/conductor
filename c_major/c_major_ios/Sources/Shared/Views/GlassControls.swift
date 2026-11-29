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
    static let buttonLabelSpacing: CGFloat = 6
    static let buttonHorizontalPadding: CGFloat = 18
    static let buttonSurfaceHeight: CGFloat = 35
    static let smallButtonSurfaceHeight: CGFloat = 28
    static let largeButtonSurfaceHeight: CGFloat = 44
    static let smallButtonHorizontalPadding: CGFloat = 8
    static let largeButtonHorizontalPadding: CGFloat = 16
    static let fieldLabelSpacing: CGFloat = 1
    static let fieldErrorSpacing: CGFloat = 5
    static let fieldHorizontalPadding: CGFloat = 12
    static let fieldAccessorySpacing: CGFloat = 4
    static let fieldSurfaceHeight: CGFloat = 32
    static let segmentSurfaceHeight: CGFloat = 32
    static let segmentSpacing: CGFloat = 2
    static let segmentSelectionHeight: CGFloat = 28
    static let segmentSelectionHorizontalInset: CGFloat = 2
    static let segmentSelectionOutlineWidth: CGFloat = 1
    static let controlCornerRadius: CGFloat = 7
    static let segmentSelectionCornerRadius: CGFloat = 6
    static let disabledOpacity = 0.42
    static let pressedOpacity = 0.78
    static let pressedScale = 0.985
    // Shared menu panel metrics (phase-2 controls plan: one panel primitive
    // for select, menu button and the slash skill menu).
    static let menuCornerRadius: CGFloat = 10
    static let menuRowHeight: CGFloat = 28
    static let menuRowSpacing: CGFloat = 2
    static let menuPadding: CGFloat = 8
    static let menuMaxVisibleRows: Int = 10
    static let menuSpacingBelowTrigger: CGFloat = 4
    // Toggle metrics (phase-2 controls plan).
    static let toggleTrackWidth: CGFloat = 40
    static let toggleTrackHeight: CGFloat = 24
    static let toggleKnobDiameter: CGFloat = 20

    static func resolvedFieldTouchHeight(for contentHeight: CGFloat) -> CGFloat {
        max(touchTarget, contentHeight)
    }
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
                DesignIcon("DesignSymbolChevronLeft", size: 14)
            }
            .frame(
                width: CampusControlMetrics.touchTarget,
                height: CampusControlMetrics.touchTarget
            )
            .contentShape(Rectangle())
            .buttonStyle(.plain)
            .padding(.leading, 6)
            .padding(.top, 40)
            .accessibilityLabel("Back")

            Text(title)
                .campusTextStyle(.sessionTitle)
                .foregroundStyle(palette.color(.primaryText))
                .padding(.leading, CampusLayoutMetrics.phoneFormInset)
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
    enum SecondarySurface { case standard, filled, accented }
    enum LabelStyle { case standard, settingsAction }
    /// Visible surface height scale (phase-2 controls plan): small 28,
    /// medium 35 (the existing default), large 44. The touch target stays
    /// 44 pt for every size.
    enum Size { case small, medium, large }

    let title: String
    let systemImage: String?
    var symbol: Symbol? = nil
    var symbolSize: CGFloat = 15
    var role: Role = .regular
    var style: Style = .secondary
    var size: Size = .medium
    var surfaceShape: SurfaceShape = .roundedRectangle
    var roundedCornerStyle: RoundedCornerStyle = .continuous
    var secondarySurface: SecondarySurface = .standard
    var isLoading: Bool = false
    var fillsWidth: Bool = false
    var labelStyle: LabelStyle = .standard
    let action: () -> Void

    @Environment(\.skinPalette) private var palette
    @ScaledMetric(relativeTo: .callout) private var mediumHorizontalPadding =
        CampusControlMetrics.buttonHorizontalPadding
    @ScaledMetric(relativeTo: .caption) private var smallHorizontalPadding =
        CampusControlMetrics.smallButtonHorizontalPadding
    @ScaledMetric(relativeTo: .callout) private var largeHorizontalPadding =
        CampusControlMetrics.largeButtonHorizontalPadding
    @ScaledMetric(relativeTo: .caption) private var smallSurfaceHeight =
        CampusControlMetrics.smallButtonSurfaceHeight
    @ScaledMetric(relativeTo: .callout) private var mediumSurfaceHeight =
        CampusControlMetrics.buttonSurfaceHeight
    @ScaledMetric(relativeTo: .callout) private var largeSurfaceHeight =
        CampusControlMetrics.largeButtonSurfaceHeight

    private var resolvedHorizontalPadding: CGFloat {
        switch size {
        case .small: smallHorizontalPadding
        case .medium: mediumHorizontalPadding
        case .large: largeHorizontalPadding
        }
    }

    private var resolvedSurfaceHeight: CGFloat {
        switch size {
        case .small: smallSurfaceHeight
        case .medium: mediumSurfaceHeight
        case .large: largeSurfaceHeight
        }
    }

    /// Icon follows the size scale 14/16/20 unless the caller set an
    /// explicit size.
    private var resolvedSymbolSize: CGFloat {
        if symbolSize != 15 { return symbolSize }
        switch size {
        case .small: return 14
        case .medium: return 15
        case .large: return 20
        }
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: CampusControlMetrics.buttonLabelSpacing) {
                if isLoading {
                    ProgressView()
                        .controlSize(.small)
                        .tint(labelColor)
                } else if symbol == .save {
                    DesignIcon("DesignSymbolSquareArrowDown", size: resolvedSymbolSize)
                        .foregroundStyle(iconColor)
                } else if let systemImage,
                          let icon = DesignIcon(symbolName: systemImage, size: resolvedSymbolSize) {
                    icon.foregroundStyle(iconColor)
                }
                Text(title)
                    .modifier(CampusButtonLabelStyle(style: labelStyle, size: size))
                    .multilineTextAlignment(.center)
                    .foregroundStyle(labelColor)
            }
            .padding(.horizontal, resolvedHorizontalPadding)
            .frame(maxWidth: style == .primary || fillsWidth ? .infinity : nil)
        }
        .buttonStyle(CampusButtonStyle(
            style: style,
            surfaceShape: surfaceShape,
            roundedCornerStyle: roundedCornerStyle,
            secondarySurface: secondarySurface,
            palette: palette,
            surfaceHeight: resolvedSurfaceHeight
        ))
        .disabled(isLoading)
        .accessibilityLabel(title)
    }

    private var labelColor: Color {
        if style == .primary {
            return palette.color(.primaryActionText)
        }
        if role == .destructive {
            return palette.color(.failure)
        }
        if secondarySurface == .accented {
            return palette.color(.messageOptionsActionText)
        }
        if secondarySurface == .filled {
            return palette.color(.choiceText)
        }
        return palette.color(.primaryText)
    }

    private var iconColor: Color {
        role == .destructive ? palette.color(.failure) : labelColor
    }
}

private struct CampusButtonLabelStyle: ViewModifier {
    let style: CampusButton.LabelStyle
    var size: CampusButton.Size = .medium

    @ViewBuilder
    func body(content: Content) -> some View {
        switch style {
        case .standard:
            // Small buttons use the caption role; medium and large keep the
            // 13 pt control role (phase-2 controls plan §4.4).
            switch size {
            case .small: content.campusTextStyle(.caption)
            case .medium, .large: content.campusTextStyle(.control)
            }
        case .settingsAction:
            content.font(.custom("Inter-Medium", size: 12, relativeTo: .caption))
        }
    }
}

private struct CampusButtonStyle: ButtonStyle {
    let style: CampusButton.Style
    let surfaceShape: CampusButton.SurfaceShape
    let roundedCornerStyle: RoundedCornerStyle
    let secondarySurface: CampusButton.SecondarySurface
    let palette: SkinPalette
    var surfaceHeight: CGFloat = CampusControlMetrics.buttonSurfaceHeight
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .frame(minHeight: max(CampusControlMetrics.touchTarget, surfaceHeight))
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
                style: roundedCornerStyle
            )
            .fill(background)
            .frame(height: resolvedSurfaceHeight)
        case .capsule:
            Capsule(style: .continuous)
                .fill(background)
                .frame(height: resolvedSurfaceHeight)
        }
    }

    @ViewBuilder
    private var buttonBorder: some View {
        switch surfaceShape {
        case .roundedRectangle:
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.controlCornerRadius,
                style: roundedCornerStyle
            )
            .strokeBorder(borderColor, lineWidth: style == .quiet ? 0 : 1)
            .frame(height: resolvedSurfaceHeight)
        case .capsule:
            Capsule(style: .continuous)
                .strokeBorder(borderColor, lineWidth: style == .quiet ? 0 : 1)
                .frame(height: resolvedSurfaceHeight)
        }
    }

    private var background: LinearGradient {
        let colors: [Color]
        switch style {
        case .primary:
            colors = [palette.color(.primaryActionTop), palette.color(.primaryActionBottom)]
        case .secondary:
            let color: Color
            switch secondarySurface {
            case .standard:
                color = palette.color(.controlBackground)
            case .filled:
                color = palette.color(.secondaryActionBackground)
            case .accented:
                color = palette.color(.messageOptionsActionBackground)
            }
            colors = [color, color]
        case .quiet:
            colors = [.clear, .clear]
        }
        return LinearGradient(colors: colors, startPoint: .top, endPoint: .bottom)
    }

    private var resolvedSurfaceHeight: CGFloat {
        surfaceHeight
    }

    private var borderColor: Color {
        switch style {
        case .primary: palette.color(.activeText).opacity(0.12)
        case .secondary:
            secondarySurface == .standard
                ? palette.color(.metadataText).opacity(0.18)
                : .clear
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
    var style: CampusButton.Style = .secondary
    var role: CampusButton.Role = .regular
    let action: () -> Void

    @Environment(\.skinPalette) private var palette
    @Environment(\.isEnabled) private var isEnabled

    init(
        systemImage: String,
        accessibilityLabel: String,
        fontSize: CGFloat = CampusControlMetrics.symbolSize,
        style: CampusButton.Style = .secondary,
        role: CampusButton.Role = .regular,
        action: @escaping () -> Void
    ) {
        self.systemImage = systemImage
        self.accessibilityLabel = accessibilityLabel
        self.fontSize = fontSize
        self.style = style
        self.role = role
        self.action = action
    }

    init(
        symbol: CampusSymbol,
        accessibilityLabel: String,
        fontSize: CGFloat = CampusControlMetrics.symbolSize,
        style: CampusButton.Style = .secondary,
        role: CampusButton.Role = .regular,
        action: @escaping () -> Void
    ) {
        self.init(
            systemImage: symbol.rawValue,
            accessibilityLabel: accessibilityLabel,
            fontSize: fontSize,
            style: style,
            role: role,
            action: action
        )
    }

    var body: some View {
        Button(action: action) {
            Group {
                if let icon = DesignIcon(symbolName: systemImage, size: fontSize) {
                    icon.foregroundStyle(iconColor)
                } else {
                    Image(systemName: systemImage)
                        .font(.system(size: fontSize, weight: .medium))
                        .foregroundStyle(iconColor)
                }
            }
                .frame(
                    width: CampusControlMetrics.touchTarget,
                    height: CampusControlMetrics.touchTarget
                )
                .background { background }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .opacity(isEnabled ? 1 : CampusControlMetrics.disabledOpacity)
        .accessibilityLabel(accessibilityLabel)
    }

    @ViewBuilder
    private var background: some View {
        if style != .quiet {
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(backgroundGradient)
                .overlay {
                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                        .strokeBorder(
                            style == .primary
                                ? palette.color(.activeText).opacity(0.12)
                                : palette.color(.metadataText).opacity(0.18),
                            lineWidth: 1
                        )
                }
        }
    }

    private var backgroundGradient: LinearGradient {
        let colors = style == .primary
            ? [palette.color(.primaryActionTop), palette.color(.primaryActionBottom)]
            : [palette.color(.controlBackground), palette.color(.controlBackground)]
        return LinearGradient(colors: colors, startPoint: .top, endPoint: .bottom)
    }

    private var iconColor: Color {
        if role == .destructive {
            return palette.color(.failure)
        }
        return style == .primary
            ? palette.color(.primaryActionText)
            : palette.color(.primaryText)
    }
}

// MARK: - Cards, fields, and rows

/// The Settings sidebar uses the two-color diagonal gradient. Session-list
/// boards add the separate bottom color from the same Penpot gradient.
struct CampusNavigationBackground: View {
    let palette: SkinPalette
    var returnsToNavigationColor = false

    private static let settingsArtwork: UIImage? = {
        guard let url = Bundle.main.url(
            forResource: "settings-navigation-campus@2x",
            withExtension: "png"
        ) else { return nil }
        return UIImage(contentsOfFile: url.path)
    }()

    var body: some View {
        GeometryReader { proxy in
            if !returnsToNavigationColor,
               palette == SkinPalette(.silver),
               abs(proxy.size.width - 224) < 0.5,
               abs(proxy.size.height - 834) < 0.5,
               let artwork = Self.settingsArtwork
            {
                Image(uiImage: artwork)
                    .renderingMode(.original)
                    .resizable()
                    .interpolation(.none)
                    .frame(width: 224, height: 834)
            } else {
                gradient
            }
        }
    }

    private var gradient: some View {
        CampusLinearGradientLayer(
            colors: returnsToNavigationColor
                ? [
                    UIColor(palette.color(.navigationBackground)),
                    UIColor(palette.color(.inspectorBackground)),
                    UIColor(palette.color(.navigationBottomBackground)),
                ]
                : [
                    UIColor(palette.color(.navigationBackground)),
                    UIColor(palette.color(.inspectorBackground)),
                ],
            locations: returnsToNavigationColor ? [0, 0.68, 1] : [0, 1],
            // The settings boards use a steeper diagonal than the session
            // list boards, which also include the third bottom color.
            startPoint: returnsToNavigationColor
                ? CGPoint(x: 0.2, y: 0)
                : CGPoint(x: 0.04, y: -0.04),
            endPoint: returnsToNavigationColor
                ? CGPoint(x: 0.8, y: 1)
                : CGPoint(x: 0.64, y: 0.96)
        )
    }
}

private struct CampusLinearGradientLayer: UIViewRepresentable {
    let colors: [UIColor]
    let locations: [NSNumber]
    let startPoint: CGPoint
    let endPoint: CGPoint

    final class GradientView: UIView {
        override class var layerClass: AnyClass { CAGradientLayer.self }

        var gradientLayer: CAGradientLayer {
            layer as! CAGradientLayer
        }
    }

    func makeUIView(context: Context) -> GradientView {
        let view = GradientView()
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ view: GradientView, context: Context) {
        view.gradientLayer.colors = colors.map(\.cgColor)
        view.gradientLayer.locations = locations
        view.gradientLayer.startPoint = startPoint
        view.gradientLayer.endPoint = endPoint
    }
}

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

enum CampusFieldPlacement: Sendable {
    case standard
    case messageOptions

    /// The iPad message-options board places the label lower inside the
    /// shared field height while keeping the 44 pt touch target unchanged.
    var labelYAdjustment: CGFloat {
        self == .messageOptions ? 4 : 0
    }

    var contentYAdjustment: CGFloat {
        self == .messageOptions ? 1 : 0
    }
}

private struct CampusFieldColumnLayout: Layout {
    let spacing: CGFloat
    let placement: CampusFieldPlacement

    func sizeThatFits(
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) -> CGSize {
        guard subviews.count == 2 else { return .zero }
        let labelSize = subviews[0].sizeThatFits(
            ProposedViewSize(width: proposal.width, height: nil)
        )
        let contentSize = subviews[1].sizeThatFits(
            ProposedViewSize(width: proposal.width, height: nil)
        )
        return CGSize(
            width: max(labelSize.width, contentSize.width),
            height: labelSize.height + spacing + contentSize.height
                + placement.contentYAdjustment
        )
    }

    func placeSubviews(
        in bounds: CGRect,
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) {
        guard subviews.count == 2 else { return }
        let labelSize = subviews[0].sizeThatFits(
            ProposedViewSize(width: bounds.width, height: nil)
        )
        let contentSize = subviews[1].sizeThatFits(
            ProposedViewSize(width: bounds.width, height: nil)
        )
        subviews[0].place(
            at: CGPoint(
                x: bounds.minX,
                y: bounds.minY + placement.labelYAdjustment
            ),
            anchor: .topLeading,
            proposal: ProposedViewSize(width: bounds.width, height: labelSize.height)
        )
        subviews[1].place(
            at: CGPoint(
                x: bounds.minX,
                y: bounds.minY + labelSize.height + spacing
                    + placement.contentYAdjustment
            ),
            anchor: .topLeading,
            proposal: ProposedViewSize(width: bounds.width, height: contentSize.height)
        )
    }
}

/// A label and field container shared by connection and settings forms.
struct CampusField<Content: View>: View {
    let title: String
    var monospaced = false
    var state: CampusFieldState = .normal
    var reservesTouchInsets = false
    var labelSpacing = CampusControlMetrics.fieldLabelSpacing
    var backgroundRole: CampusColorRole = .fieldBackground
    var labelColorRole: CampusColorRole = .secondaryText
    var fieldTextRole: CampusColorRole = .fieldText
    var fieldHorizontalPadding = CampusControlMetrics.fieldHorizontalPadding
    var minimumSurfaceHeight: CGFloat?
    var placement: CampusFieldPlacement = .standard
    @ViewBuilder let content: Content

    @Environment(\.skinPalette) private var palette
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @ScaledMetric(relativeTo: .body) private var scaledSurfaceHeight =
        CampusControlMetrics.fieldSurfaceHeight

    var body: some View {
        Group {
            if placement == .standard {
                VStack(alignment: .leading, spacing: labelSpacing) {
                    fieldLabel
                    fieldContent
                }
            } else {
                CampusFieldColumnLayout(spacing: labelSpacing, placement: placement) {
                    fieldLabel
                    fieldContent
                }
            }
        }
    }

    @ViewBuilder
    private var fieldLabel: some View {
        if placement == .messageOptions,
           MessageOptionsArtwork.canRender(
               palette: palette,
               dynamicTypeSize: dynamicTypeSize
           ),
           let image = MessageOptionsArtwork.fieldLabelImage(title: title)
        {
            Color.clear
                .frame(
                    width: MessageOptionsArtwork.fieldLabelSize.width,
                    height: MessageOptionsArtwork.fieldLabelLayoutHeight
                )
                .overlay(alignment: .topLeading) {
                    Image(uiImage: image)
                        .resizable()
                        .interpolation(.none)
                        .frame(
                            width: MessageOptionsArtwork.fieldLabelSize.width,
                            height: MessageOptionsArtwork.fieldLabelSize.height
                        )
                }
                .accessibilityLabel(title)
        } else {
            Text(title)
                .campusTextStyle(.caption)
                .foregroundStyle(labelColor)
        }
    }

    private var fieldContent: some View {
        content
            .campusTextStyle(monospaced ? .command : .body)
            .foregroundStyle(palette.color(fieldTextRole))
            .padding(.horizontal, fieldHorizontalPadding)
            .frame(minHeight: resolvedSurfaceHeight, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(fieldBackground)
            .overlay(fieldBorder)
            .frame(minHeight: CampusControlMetrics.touchTarget, alignment: .center)
    }

    @ViewBuilder
    private var fieldBackground: some View {
        let shape = RoundedRectangle(
            cornerRadius: CampusControlMetrics.controlCornerRadius,
            style: .continuous
        )
        if reservesTouchInsets {
            shape
                .fill(palette.color(backgroundRole))
                .frame(height: resolvedSurfaceHeight)
        } else {
            shape.fill(palette.color(backgroundRole))
        }
    }

    @ViewBuilder
    private var fieldBorder: some View {
        let shape = RoundedRectangle(
            cornerRadius: CampusControlMetrics.controlCornerRadius,
            style: .continuous
        )
        if reservesTouchInsets {
            shape
                .strokeBorder(borderColor, lineWidth: state == .normal ? 0 : 1)
                .frame(height: resolvedSurfaceHeight)
        } else {
            shape.strokeBorder(borderColor, lineWidth: state == .normal ? 0 : 1)
        }
    }

    private var labelColor: Color {
        state == .error ? palette.color(.failure) : palette.color(labelColorRole)
    }

    private var resolvedSurfaceHeight: CGFloat {
        max(minimumSurfaceHeight ?? 0, scaledSurfaceHeight)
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
        VStack(alignment: .leading, spacing: CampusControlMetrics.fieldErrorSpacing) {
            CampusField(
                title: title,
                monospaced: monospaced,
                state: fieldState,
                reservesTouchInsets: true
            ) {
                HStack(spacing: CampusControlMetrics.fieldAccessorySpacing) {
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

struct CampusNativeTextField: UIViewRepresentable {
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
        let typography: CampusTypography = monospaced ? .command : .body
        textField.font = typography.scaledUIFont(monospaced: monospaced)
        textField.adjustsFontForContentSizeCategory = true

        if isFocused, !textField.isFirstResponder {
            DispatchQueue.main.async {
                textField.becomeFirstResponder()
            }
        } else if !isFocused, textField.isFirstResponder {
            textField.resignFirstResponder()
        }
    }

    func sizeThatFits(
        _ proposal: ProposedViewSize,
        uiView: UITextField,
        context: Context
    ) -> CGSize? {
        let fitting = uiView.sizeThatFits(
            CGSize(
                width: proposal.width ?? .greatestFiniteMagnitude,
                height: .greatestFiniteMagnitude
            )
        )
        return CGSize(
            width: proposal.width ?? fitting.width,
            height: CampusControlMetrics.resolvedFieldTouchHeight(
                for: ceil(uiView.font?.lineHeight ?? fitting.height)
            )
        )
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
            .campusTextStyle(.control)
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
        HStack(spacing: CampusControlMetrics.segmentSpacing) {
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
