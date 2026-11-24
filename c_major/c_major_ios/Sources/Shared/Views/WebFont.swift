import SwiftUI

/// Native Campus typography. Prose uses the system interface family so
/// Chinese and Latin text follow iOS metrics. Commands, paths, durations,
/// and counts use the system monospaced design.
enum CampusTypography {
    case sessionTitle
    case body
    case command
    case metadata
    case control
    case caption

    fileprivate var size: CGFloat {
        switch self {
        case .sessionTitle: 23
        case .body: 15
        case .command: 13
        case .metadata: 12
        case .control: 15
        case .caption: 12
        }
    }

    fileprivate var lineHeight: CGFloat {
        switch self {
        case .sessionTitle: 28
        case .body: 21
        case .command: 18
        case .metadata: 17
        case .control: 20
        case .caption: 17
        }
    }

    fileprivate var weight: Font.Weight {
        switch self {
        case .sessionTitle: .semibold
        case .body, .command, .metadata, .caption: .regular
        case .control: .medium
        }
    }

    fileprivate var design: Font.Design {
        switch self {
        case .command, .metadata: .monospaced
        case .sessionTitle, .body, .control, .caption: .default
        }
    }

    fileprivate var relativeStyle: Font.TextStyle {
        switch self {
        case .sessionTitle: .title2
        case .body: .body
        case .command, .control: .callout
        case .metadata, .caption: .caption
        }
    }
}

private struct CampusTextStyleModifier: ViewModifier {
    let style: CampusTypography
    @ScaledMetric private var fontSize: CGFloat
    @ScaledMetric private var lineHeight: CGFloat

    init(style: CampusTypography) {
        self.style = style
        _fontSize = ScaledMetric(wrappedValue: style.size, relativeTo: style.relativeStyle)
        _lineHeight = ScaledMetric(wrappedValue: style.lineHeight, relativeTo: style.relativeStyle)
    }

    func body(content: Content) -> some View {
        content
            .font(.system(size: fontSize, weight: style.weight, design: style.design))
            .lineSpacing(max(0, lineHeight - fontSize))
    }
}

extension View {
    /// Applies a Campus text role with Dynamic Type scaling.
    func campusTextStyle(_ style: CampusTypography) -> some View {
        modifier(CampusTextStyleModifier(style: style))
    }
}

/// Compatibility entry point for views that have not moved to the semantic
/// Campus text roles yet. Both methods now use native system fonts.
enum NativeFont {
    static func body(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight)
    }

    static func mono(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }
}

typealias WebFont = NativeFont
