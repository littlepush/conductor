import SwiftUI

/// The finalized Glass control set (components 21–27 of the 2026-11 boards):
/// pill buttons with a subtle vertical sheen and hairline edge, circular
/// icon buttons, filled text fields and the sliding segmented control. Both
/// devices and the Settings pages build their chrome from these pieces, so
/// paddings, corner radii and centering stay identical everywhere (§4.1).
/// Every control reads the active palette from the environment — Graphite
/// and Silver only change the colors, never the metrics.

// MARK: - Pill button

/// The pill button of the boards: icon + label centered as one unit,
/// minimum 44 pt tall, glass sheen and hairline border per appearance.
/// `role: .destructive` keeps the label plain but tints the trash icon —
/// the boards render destructive pills (Delete template, Clear) in the same
/// neutral glass, only the icon carries the warning color.
struct GlassPillButton: View {
    enum Role { case regular, destructive }

    let title: String
    let systemImage: String?
    var role: Role = .regular
    var isLoading: Bool = false
    let action: () -> Void

    @Environment(\.skinPalette) private var palette
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                if isLoading {
                    ProgressView()
                        .controlSize(.small)
                        .tint(palette.color(.textPrimary))
                } else if let systemImage {
                    Image(systemName: systemImage)
                        .font(.system(size: 15, weight: .medium))
                        .foregroundStyle(iconColor)
                }
                Text(title)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(palette.color(.textPrimary))
            }
            .padding(.horizontal, 18)
            .frame(minHeight: 44)
            .background(GlassPillBackground(palette: palette))
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .disabled(isLoading)
        .opacity(isEnabled ? 1 : 0.45)
        .accessibilityLabel(title)
    }

    private var iconColor: Color {
        role == .destructive ? palette.color(.err) : palette.color(.textPrimary)
    }
}

/// The pill surface: vertical sheen (top lighter) over the elevated color,
/// hairline strong border and a top inner highlight. In Silver the sheen is
/// near-white; in Graphite a soft light band over the dark fill.
struct GlassPillBackground: View {
    let palette: SkinPalette

    var body: some View {
        Capsule()
            .fill(palette.color(.bgElevated))
            .overlay(
                Capsule().fill(
                    LinearGradient(
                        colors: [
                            Color.white.opacity(palette.baseIsLight ? 0.55 : 0.08),
                            Color.white.opacity(0),
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
            )
            .overlay(
                Capsule().strokeBorder(palette.color(.borderStrong).opacity(0.8), lineWidth: 1)
            )
            .overlay(alignment: .top) {
                // The top inner highlight of the finalized buttons.
                Capsule()
                    .fill(Color.white.opacity(palette.baseIsLight ? 0.6 : 0.10))
                    .frame(height: 1)
                    .padding(.horizontal, 10)
                    .offset(y: 0.5)
                    .allowsHitTesting(false)
            }
    }
}

// MARK: - Circular icon button

/// The circular icon-only button (close, back, refresh): 36 pt glass circle
/// with the glyph centered — pure icon controls keep a VoiceOver name.
struct GlassIconButton: View {
    let systemImage: String
    let accessibilityLabel: String
    var fontSize: CGFloat = 14
    let action: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.system(size: fontSize, weight: .semibold))
                .foregroundStyle(palette.color(.textPrimary))
                .frame(width: 36, height: 36)
                .background(GlassPillBackground(palette: palette))
                .clipShape(Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(accessibilityLabel)
    }
}

// MARK: - Card and field containers

/// The rounded card surface of the boards (metric cards, panels, rows).
struct GlassCardBackground: View {
    let palette: SkinPalette
    var cornerRadius: CGFloat = 12

    var body: some View {
        RoundedRectangle(cornerRadius: cornerRadius)
            .fill(palette.color(.bgElevated))
            .overlay(
                RoundedRectangle(cornerRadius: cornerRadius)
                    .strokeBorder(palette.color(.borderSubtle), lineWidth: 1)
            )
    }
}

/// A labeled field: the small caption above and the filled field container
/// below ("Text field", components 22/26). `monospaced` matches the boards'
/// path/address fields.
struct GlassField<Content: View>: View {
    let title: String
    var monospaced = false
    @ViewBuilder let content: Content

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.system(size: 12.5, weight: .medium))
                .foregroundStyle(palette.color(.textSecondary))
            content
                .font(monospaced ? .system(size: 14, design: .monospaced) : .system(size: 15))
                .foregroundStyle(palette.color(.textPrimary))
                .padding(.horizontal, 12)
                .frame(minHeight: 40, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(
                    RoundedRectangle(cornerRadius: 8)
                        .fill(palette.color(.bgInset))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 8)
                        .strokeBorder(palette.color(.borderSubtle), lineWidth: 1)
                )
        }
    }
}

/// Single-line text input inside `GlassField`.
struct GlassTextField: View {
    let title: String
    var monospaced = false
    @Binding var text: String
    var prompt: String = ""

    var body: some View {
        GlassField(title: title, monospaced: monospaced) {
            TextField(prompt, text: $text)
                .textFieldStyle(.plain)
                .autocorrectionDisabled(monospaced)
                .textInputAutocapitalization(monospaced ? .never : .sentences)
        }
    }
}

// MARK: - Section header

/// The bold section label above a group ("Server templates", "Declared
/// inputs").
struct GlassSectionHeader: View {
    let title: String

    @Environment(\.skinPalette) private var palette

    var body: some View {
        Text(title)
            .font(.system(size: 15, weight: .bold))
            .foregroundStyle(palette.color(.textPrimary))
    }
}

// MARK: - Segmented control

/// The sliding segmented control of the boards (authentication kind, step
/// editor tabs, statistics range): one sliding capsule marks the active
/// segment; segments center their labels; the whole control is 40 pt tall.
struct GlassSegmentedControl<Option: Identifiable & Hashable>: View {
    let options: [Option]
    let title: (Option) -> String
    @Binding var selection: Option

    @Environment(\.skinPalette) private var palette
    @Namespace private var indicatorNamespace

    var body: some View {
        HStack(spacing: 2) {
            ForEach(options) { option in
                segment(option)
            }
        }
        .padding(3)
        .background(
            Capsule().fill(palette.color(.bgInset))
        )
        .overlay(
            Capsule().strokeBorder(palette.color(.borderSubtle), lineWidth: 1)
        )
    }

    /// One segment: the label with the sliding capsule behind it when
    /// selected. Extracted so the type checker handles each piece alone.
    @ViewBuilder
    private func segment(_ option: Option) -> some View {
        let selected = option == selection
        Button {
            withAnimation(.easeOut(duration: 0.15)) {
                selection = option
            }
        } label: {
            Text(title(option))
                .font(.system(size: 13.5, weight: selected ? .semibold : .regular))
                .foregroundStyle(palette.color(.textPrimary))
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity)
                .background {
                    if selected {
                        indicator
                    }
                }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// The sliding capsule marking the active segment.
    private var indicator: some View {
        Capsule()
            .fill(palette.color(.bgElevated))
            .overlay(
                Capsule().fill(
                    LinearGradient(
                        colors: [
                            Color.white.opacity(palette.baseIsLight ? 0.55 : 0.10),
                            Color.white.opacity(0),
                        ],
                        startPoint: .top,
                        endPoint: .bottom
                    )
                )
            )
            .overlay(
                Capsule().strokeBorder(
                    palette.color(.borderStrong).opacity(0.8),
                    lineWidth: 1
                )
            )
            .matchedGeometryEffect(id: "indicator", in: indicatorNamespace)
    }
}

// MARK: - Status banner

/// The error banner of the boards (settings/14): a soft error background,
/// bold first line and explanatory second line. `title` carries what
/// happened; `detail` carries what to do next.
struct GlassErrorBanner: View {
    let title: String
    var detail: String? = nil

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(palette.color(.err))
            if let detail, !detail.isEmpty {
                Text(detail)
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 8)
                .fill(palette.color(.errSoft))
        )
    }
}
