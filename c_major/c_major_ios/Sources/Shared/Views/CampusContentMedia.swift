import SwiftUI

/// Inline attachment preview inside a message or artifact list
/// (phase-4 decomposition plan §4.2). Three variants: a real image with a
/// caption line, a text-file summary card, and a binary placeholder card.
/// Opening the full-screen viewer is the page's job, not this component's.
struct CampusAttachmentImage: View {
    enum Variant {
        case image(Image)
        case textFile(firstLine: String)
        case binary
    }

    let fileName: String
    let fileMeta: String
    var variant: Variant
    var isLoading = false
    var hasFailed = false

    @Environment(\.skinPalette) private var palette

    private let maxHeight: CGFloat = 240

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            surface
            caption
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(fileName), \(fileMeta)")
    }

    @ViewBuilder
    private var surface: some View {
        ZStack {
            RoundedRectangle(
                cornerRadius: CampusControlMetrics.menuCornerRadius,
                style: .continuous
            )
            .fill(palette.color(.fieldBackground))

            switch variant {
            case .image(let image):
                image
                    .resizable()
                    .scaledToFit()
                    .frame(maxHeight: maxHeight)
                    .clipShape(RoundedRectangle(
                        cornerRadius: CampusControlMetrics.menuCornerRadius,
                        style: .continuous
                    ))
            case .textFile(let firstLine):
                VStack(alignment: .leading, spacing: 8) {
                    DesignIcon("DesignSymbolDocText", size: 20)
                        .foregroundStyle(palette.color(.secondaryText))
                    Text(firstLine)
                        .campusTextStyle(.body)
                        .foregroundStyle(palette.color(.primaryText))
                        .lineLimit(2)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(12)
            case .binary:
                VStack(spacing: 8) {
                    DesignIcon("DesignSymbolPhoto", size: 20)
                        .foregroundStyle(palette.color(.secondaryText))
                    Text(fileMeta)
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.secondaryText))
                }
                .padding(12)
            }

            if isLoading {
                ProgressView()
                    .frame(
                        width: CampusControlMetrics.touchTarget,
                        height: CampusControlMetrics.touchTarget
                    )
            }
            if hasFailed {
                VStack(spacing: 8) {
                    DesignIcon("DesignSymbolPhoto", size: 20)
                        .foregroundStyle(palette.color(.failure))
                    Text("Failed to load")
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.failure))
                }
            }
        }
    }

    private var caption: some View {
        HStack {
            Text(fileName)
                .campusTextStyle(.command)
                .foregroundStyle(palette.color(.primaryText))
                .lineLimit(1)
                .truncationMode(.middle)
            Spacer(minLength: 8)
            Text(fileMeta)
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.secondaryText))
                .lineLimit(1)
        }
    }
}
