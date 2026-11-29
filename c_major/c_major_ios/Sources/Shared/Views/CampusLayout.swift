import SwiftUI

/// Spacing and column measurements shared by Campus pages and controls.
/// Screen-specific measurements remain with their owning page.
enum CampusLayoutMetrics {
    static let phoneFormInset: CGFloat = 16
    static let phoneSessionInset: CGFloat = 20
    static let padSessionInset: CGFloat = 32
    static let padInspectorInset: CGFloat = 20
    static let expandedTurnInset: CGFloat = 16

    static let iconLabelSpacing: CGFloat = 8
    static let titleDetailSpacing: CGFloat = 4
    static let sectionContentSpacing: CGFloat = 8
    static let relatedGroupSpacing: CGFloat = 12
    static let spaciousRelatedGroupSpacing: CGFloat = 16
    static let independentSectionSpacing: CGFloat = 24
    static let dataRowMinimumHeight: CGFloat = 28
    static let actionSpacing: CGFloat = 8

    static let padLeftColumnWidth: CGFloat = 200
    static let padRightColumnWidth: CGFloat = 238
    static let padThreeColumnMinimumWidth: CGFloat = 740
}

enum CampusTrailingColumnArrangement {
    static func wraps(
        titleWidth: CGFloat,
        trailingWidth: CGFloat,
        availableWidth: CGFloat,
        spacing: CGFloat = CampusLayoutMetrics.iconLabelSpacing
    ) -> Bool {
        guard trailingWidth > 0 else { return false }
        return titleWidth + spacing + trailingWidth > max(0, availableWidth)
    }
}

struct CampusWrappedDataRowPlacement: Equatable {
    let detailY: CGFloat?
    let trailingY: CGFloat
    let height: CGFloat
}

enum CampusDataRowPlacement {
    static func wrapped(
        titleHeight: CGFloat,
        detailHeight: CGFloat?,
        trailingHeight: CGFloat,
        spacing: CGFloat = CampusLayoutMetrics.titleDetailSpacing
    ) -> CampusWrappedDataRowPlacement {
        let detailY = detailHeight.map { _ in titleHeight + spacing }
        let contentBottom = detailHeight.map { titleHeight + spacing + $0 } ?? titleHeight
        let trailingY = contentBottom + spacing
        return CampusWrappedDataRowPlacement(
            detailY: detailY,
            trailingY: trailingY,
            height: trailingY + trailingHeight
        )
    }
}

private struct CampusTrailingColumnLayout: Layout {
    let horizontalSpacing: CGFloat
    let verticalSpacing: CGFloat
    let centerColumns: Bool

    func sizeThatFits(
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) -> CGSize {
        measurement(width: proposal.width, subviews: subviews).size
    }

    func placeSubviews(
        in bounds: CGRect,
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) {
        let result = measurement(width: bounds.width, subviews: subviews)
        guard subviews.count >= 3 else { return }

        subviews[0].place(
            at: CGPoint(
                x: bounds.minX + result.titleOrigin.x,
                y: bounds.minY + result.titleOrigin.y
            ),
            anchor: .topLeading,
            proposal: result.titleProposal
        )
        subviews[1].place(
            at: CGPoint(
                x: bounds.minX + result.detailOrigin.x,
                y: bounds.minY + result.detailOrigin.y
            ),
            anchor: .topLeading,
            proposal: result.detailProposal
        )
        subviews[2].place(
            at: CGPoint(
                x: bounds.minX + result.trailingOrigin.x,
                y: bounds.minY + result.trailingOrigin.y
            ),
            anchor: .topLeading,
            proposal: result.trailingProposal
        )
    }

    private func measurement(width proposedWidth: CGFloat?, subviews: Subviews) -> Measurement {
        guard subviews.count >= 3 else {
            return Measurement.empty
        }

        let titleNatural = subviews[0].dimensions(in: .unspecified)
        let detailNatural = subviews[1].dimensions(in: .unspecified)
        let trailingNatural = subviews[2].dimensions(in: .unspecified)
        let hasDetail = detailNatural.width > 0 || detailNatural.height > 0
        let hasTrailing = trailingNatural.width > 0 || trailingNatural.height > 0
        let spacing = hasTrailing ? horizontalSpacing : 0
        let naturalWidth = max(
            titleNatural.width + spacing + trailingNatural.width,
            detailNatural.width
        )
        let width = max(0, proposedWidth ?? naturalWidth)
        let wraps = CampusTrailingColumnArrangement.wraps(
            titleWidth: titleNatural.width,
            trailingWidth: trailingNatural.width,
            availableWidth: width,
            spacing: spacing
        )

        let titleWidth = wraps
            ? width
            : max(0, width - spacing - trailingNatural.width)
        let trailingWidth = min(trailingNatural.width, width)
        let titleProposal = ProposedViewSize(width: titleWidth, height: nil)
        let detailProposal = ProposedViewSize(width: titleWidth, height: nil)
        let trailingProposal = ProposedViewSize(width: trailingWidth, height: nil)
        let title = subviews[0].dimensions(in: titleProposal)
        let detail = subviews[1].dimensions(in: detailProposal)
        let trailing = subviews[2].dimensions(in: trailingProposal)

        if !hasTrailing {
            let detailY = hasDetail ? title.height + verticalSpacing : 0
            return Measurement(
                size: CGSize(
                    width: width,
                    height: hasDetail ? detailY + detail.height : title.height
                ),
                titleOrigin: .zero,
                detailOrigin: CGPoint(x: 0, y: detailY),
                trailingOrigin: CGPoint(x: width, y: 0),
                titleProposal: titleProposal,
                detailProposal: detailProposal,
                trailingProposal: trailingProposal
            )
        }

        if wraps {
            let placement = CampusDataRowPlacement.wrapped(
                titleHeight: title.height,
                detailHeight: hasDetail ? detail.height : nil,
                trailingHeight: trailing.height,
                spacing: verticalSpacing
            )
            return Measurement(
                size: CGSize(width: width, height: placement.height),
                titleOrigin: .zero,
                detailOrigin: CGPoint(x: 0, y: placement.detailY ?? 0),
                trailingOrigin: CGPoint(
                    x: max(0, width - trailing.width),
                    y: placement.trailingY
                ),
                titleProposal: titleProposal,
                detailProposal: detailProposal,
                trailingProposal: trailingProposal
            )
        }

        if centerColumns {
            let rowHeight = max(title.height, trailing.height)
            let detailY = hasDetail ? rowHeight + verticalSpacing : 0
            return Measurement(
                size: CGSize(
                    width: width,
                    height: hasDetail ? detailY + detail.height : rowHeight
                ),
                titleOrigin: CGPoint(x: 0, y: (rowHeight - title.height) / 2),
                detailOrigin: CGPoint(x: 0, y: detailY),
                trailingOrigin: CGPoint(
                    x: max(0, width - trailing.width),
                    y: (rowHeight - trailing.height) / 2
                ),
                titleProposal: titleProposal,
                detailProposal: detailProposal,
                trailingProposal: trailingProposal
            )
        }

        let leadingBaseline = title[VerticalAlignment.firstTextBaseline]
        let trailingBaseline = trailing[VerticalAlignment.firstTextBaseline]
        let titleY = max(0, trailingBaseline - leadingBaseline)
        let trailingY = max(0, leadingBaseline - trailingBaseline)
        let detailY = hasDetail ? titleY + title.height + verticalSpacing : 0
        let titleColumnHeight = hasDetail ? detailY + detail.height : titleY + title.height
        let height = max(titleColumnHeight, trailingY + trailing.height)
        return Measurement(
            size: CGSize(width: width, height: height),
            titleOrigin: CGPoint(x: 0, y: titleY),
            detailOrigin: CGPoint(x: 0, y: detailY),
            trailingOrigin: CGPoint(
                x: max(0, width - trailing.width),
                y: trailingY
            ),
            titleProposal: titleProposal,
            detailProposal: detailProposal,
            trailingProposal: trailingProposal
        )
    }

    private struct Measurement {
        let size: CGSize
        let titleOrigin: CGPoint
        let detailOrigin: CGPoint
        let trailingOrigin: CGPoint
        let titleProposal: ProposedViewSize
        let detailProposal: ProposedViewSize
        let trailingProposal: ProposedViewSize

        static let empty = Measurement(
            size: .zero,
            titleOrigin: .zero,
            detailOrigin: .zero,
            trailingOrigin: .zero,
            titleProposal: .unspecified,
            detailProposal: .unspecified,
            trailingProposal: .unspecified
        )
    }
}

/// A full-width data row whose trailing content shares the parent's trailing
/// edge. When both columns no longer fit, the trailing content moves below
/// the title without truncating either column.
struct CampusDataRow<Trailing: View>: View {
    let title: String
    var detail: String? = nil
    var systemImage: String? = nil
    var customLeading: AnyView? = nil
    var titleStyle: CampusTypography = .body
    var titleColor: Color? = nil
    var detailColor: Color? = nil
    var isExpanded: Bool? = nil
    /// Activity rows expand from the full row without a tall trailing button.
    var compactExpandableRow = false
    var onToggleExpansion: (() -> Void)? = nil
    @ViewBuilder let trailing: Trailing

    @Environment(\.skinPalette) private var palette
    @ScaledMetric(relativeTo: .body) private var symbolSize =
        CampusControlMetrics.symbolSize

    init(
        title: String,
        detail: String? = nil,
        systemImage: String? = nil,
        customLeading: AnyView? = nil,
        titleStyle: CampusTypography = .body,
        titleColor: Color? = nil,
        detailColor: Color? = nil,
        isExpanded: Bool? = nil,
        compactExpandableRow: Bool = false,
        onToggleExpansion: (() -> Void)? = nil,
        @ViewBuilder trailing: () -> Trailing
    ) {
        self.title = title
        self.detail = detail
        self.systemImage = systemImage
        self.customLeading = customLeading
        self.titleStyle = titleStyle
        self.titleColor = titleColor
        self.detailColor = detailColor
        self.isExpanded = isExpanded
        self.compactExpandableRow = compactExpandableRow
        self.onToggleExpansion = onToggleExpansion
        self.trailing = trailing()
    }

    var body: some View {
        Group {
            if compactExpandableRow, isExpanded != nil, let onToggleExpansion {
                Button(action: onToggleExpansion) {
                    rowContent
                }
                .buttonStyle(.plain)
                .accessibilityHint(isExpanded == true ? "Collapse details" : "Expand details")
            } else {
                rowContent
            }
        }
        .accessibilityElement(children: .contain)
    }

    private var rowContent: some View {
        CampusTrailingColumnLayout(
            horizontalSpacing: CampusLayoutMetrics.iconLabelSpacing,
            verticalSpacing: CampusLayoutMetrics.titleDetailSpacing,
            centerColumns: compactExpandableRow
        ) {
            titleContent
            detailContent
            trailingContent
        }
        .frame(
            maxWidth: .infinity,
            minHeight: CampusLayoutMetrics.dataRowMinimumHeight,
            alignment: .leading
        )
    }

    private var detailContent: some View {
        ZStack(alignment: .topLeading) {
            if let detail, !detail.isEmpty {
                Text(detail)
                    .campusTextStyle(.metadata)
                    .foregroundStyle(detailColor ?? palette.color(.secondaryText))
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, detailLeadingInset)
            }
        }
    }

    private var titleContent: some View {
        HStack(alignment: .center, spacing: CampusLayoutMetrics.iconLabelSpacing) {
            if let customLeading {
                customLeading
                    .frame(width: symbolSize)
            } else if let systemImage {
                Image(systemName: systemImage)
                    .font(.system(size: symbolSize, weight: .regular))
                    .foregroundStyle(palette.color(.secondaryText))
                    .frame(width: symbolSize)
                    .accessibilityHidden(true)
            }
            Text(title)
                .campusTextStyle(titleStyle)
                .foregroundStyle(titleColor ?? palette.color(.primaryText))
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var detailLeadingInset: CGFloat {
        systemImage == nil && customLeading == nil
            ? 0
            : symbolSize + CampusLayoutMetrics.iconLabelSpacing
    }

    private var trailingContent: some View {
        HStack(spacing: CampusLayoutMetrics.iconLabelSpacing) {
            trailing
                .fixedSize(horizontal: false, vertical: true)
            if let isExpanded {
                if compactExpandableRow {
                    Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                        .font(.system(size: 12, weight: .medium))
                        .frame(
                            width: CampusControlMetrics.touchTarget,
                            height: CampusLayoutMetrics.dataRowMinimumHeight
                        )
                        .foregroundStyle(palette.color(.secondaryText))
                        .accessibilityHidden(true)
                } else {
                    Button {
                        onToggleExpansion?()
                    } label: {
                        Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                            .font(.system(size: 12, weight: .medium))
                            .frame(
                                width: CampusControlMetrics.touchTarget,
                                height: CampusControlMetrics.touchTarget
                            )
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.color(.secondaryText))
                    .accessibilityLabel(isExpanded ? "Collapse" : "Expand")
                    .disabled(onToggleExpansion == nil)
                }
            }
        }
    }
}

extension CampusDataRow where Trailing == EmptyView {
    init(
        title: String,
        detail: String? = nil,
        systemImage: String? = nil,
        customLeading: AnyView? = nil,
        titleStyle: CampusTypography = .body,
        titleColor: Color? = nil,
        detailColor: Color? = nil,
        isExpanded: Bool? = nil,
        onToggleExpansion: (() -> Void)? = nil
    ) {
        self.init(
            title: title,
            detail: detail,
            systemImage: systemImage,
            customLeading: customLeading,
            titleStyle: titleStyle,
            titleColor: titleColor,
            detailColor: detailColor,
            isExpanded: isExpanded,
            onToggleExpansion: onToggleExpansion
        ) {
            EmptyView()
        }
    }
}

private struct CampusActionRowLayout: Layout {
    let horizontalSpacing: CGFloat
    let verticalSpacing: CGFloat
    let minimumInlineContentWidth: CGFloat

    func sizeThatFits(
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) -> CGSize {
        measurement(width: proposal.width, subviews: subviews).size
    }

    func placeSubviews(
        in bounds: CGRect,
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) {
        let result = measurement(width: bounds.width, subviews: subviews)
        guard subviews.count == 2 else { return }
        subviews[0].place(
            at: CGPoint(x: bounds.minX, y: bounds.minY),
            anchor: .topLeading,
            proposal: result.contentProposal
        )
        subviews[1].place(
            at: CGPoint(
                x: bounds.minX + result.actionOrigin.x,
                y: bounds.minY + result.actionOrigin.y
            ),
            anchor: .topLeading,
            proposal: result.actionProposal
        )
    }

    private func measurement(width proposedWidth: CGFloat?, subviews: Subviews) -> Measurement {
        guard subviews.count == 2 else { return .empty }
        let contentNatural = subviews[0].dimensions(in: .unspecified)
        let actionNatural = subviews[1].dimensions(in: .unspecified)
        let naturalWidth = contentNatural.width + horizontalSpacing + actionNatural.width
        let width = max(0, proposedWidth ?? naturalWidth)
        let availableContentWidth = max(
            0,
            width - horizontalSpacing - actionNatural.width
        )
        let wraps = proposedWidth != nil
            && availableContentWidth < minimumInlineContentWidth

        if wraps {
            let contentProposal = ProposedViewSize(width: width, height: nil)
            let actionProposal = ProposedViewSize(
                width: min(actionNatural.width, width),
                height: nil
            )
            let content = subviews[0].dimensions(in: contentProposal)
            let action = subviews[1].dimensions(in: actionProposal)
            return Measurement(
                size: CGSize(
                    width: width,
                    height: content.height + verticalSpacing + action.height
                ),
                contentProposal: contentProposal,
                actionProposal: actionProposal,
                actionOrigin: CGPoint(
                    x: max(0, width - action.width),
                    y: content.height + verticalSpacing
                )
            )
        }

        let actionProposal = ProposedViewSize(
            width: min(actionNatural.width, width),
            height: nil
        )
        let action = subviews[1].dimensions(in: actionProposal)
        let contentProposal = ProposedViewSize(
            width: max(0, width - horizontalSpacing - action.width),
            height: nil
        )
        let content = subviews[0].dimensions(in: contentProposal)
        let height = max(content.height, action.height)
        return Measurement(
            size: CGSize(width: width, height: height),
            contentProposal: contentProposal,
            actionProposal: actionProposal,
            actionOrigin: CGPoint(
                x: max(0, width - action.width),
                y: max(0, (height - action.height) / 2)
            )
        )
    }

    private struct Measurement {
        let size: CGSize
        let contentProposal: ProposedViewSize
        let actionProposal: ProposedViewSize
        let actionOrigin: CGPoint

        static let empty = Measurement(
            size: .zero,
            contentProposal: .unspecified,
            actionProposal: .unspecified,
            actionOrigin: .zero
        )
    }
}

/// A title, supporting text, and action arranged from their measured sizes.
/// The action moves below the text when both columns do not fit.
struct CampusActionRow<Action: View>: View {
    let title: String
    let detail: String
    let leadingAssetName: String
    var titleColor: Color? = nil
    var detailColor: Color? = nil
    let onActivate: () -> Void
    @ViewBuilder let action: Action

    @Environment(\.skinPalette) private var palette

    var body: some View {
        CampusActionRowLayout(
            horizontalSpacing: CampusLayoutMetrics.spaciousRelatedGroupSpacing,
            verticalSpacing: CampusLayoutMetrics.relatedGroupSpacing,
            minimumInlineContentWidth: CampusActionRowMetrics.minimumInlineContentWidth
        ) {
            Button(action: onActivate) {
                HStack(
                    alignment: .center,
                    spacing: CampusActionRowMetrics.leadingTextSpacing
                ) {
                    DesignIcon(
                        leadingAssetName,
                        size: CampusActionRowMetrics.leadingIconSize
                    )
                        .frame(width: CampusActionRowMetrics.leadingColumnWidth)
                        .foregroundStyle(palette.color(.settingsContentIcon))
                        .accessibilityHidden(true)
                    VStack(
                        alignment: .leading,
                        spacing: CampusActionRowMetrics.titleDetailSpacing
                    ) {
                        Text(title)
                            .font(CampusActionRowTypography.title)
                            .foregroundStyle(titleColor ?? palette.color(.primaryText))
                            .fixedSize(horizontal: false, vertical: true)
                        Text(detail)
                            .font(CampusActionRowTypography.detail)
                            .tracking(CampusActionRowMetrics.detailTracking)
                            .foregroundStyle(detailColor ?? palette.color(.secondaryText))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minHeight: CampusControlMetrics.touchTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityLabel(title)

            action
                .fixedSize(horizontal: true, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private enum CampusActionRowMetrics {
    static let leadingIconSize: CGFloat = 22
    static let leadingColumnWidth: CGFloat = 24
    static let leadingTextSpacing: CGFloat = 18
    static let titleDetailSpacing: CGFloat = 13
    static let detailTracking: CGFloat = 0.35
    static let minimumInlineContentWidth: CGFloat = 320
}

private enum CampusActionRowTypography {
    static let title = Font.custom("Inter-Medium", size: 15, relativeTo: .body)
    static let detail = Font.custom("Inter-Regular", size: 12, relativeTo: .caption)
}

struct CampusWrappingActionLayoutResult: Equatable {
    let size: CGSize
    let frames: [CGRect]
}

enum CampusWrappingActionPlacement {
    static func place(
        sizes: [CGSize],
        availableWidth: CGFloat?,
        horizontalSpacing: CGFloat = CampusLayoutMetrics.actionSpacing,
        verticalSpacing: CGFloat = CampusLayoutMetrics.actionSpacing
    ) -> CampusWrappingActionLayoutResult {
        guard !sizes.isEmpty else {
            return CampusWrappingActionLayoutResult(size: .zero, frames: [])
        }

        let naturalWidth = sizes.reduce(0) { $0 + $1.width }
            + horizontalSpacing * CGFloat(max(0, sizes.count - 1))
        let widthLimit = max(0, availableWidth ?? naturalWidth)
        var frames: [CGRect] = []
        var rowStart = 0
        var rowWidth: CGFloat = 0
        var rowHeight: CGFloat = 0
        var rowItemCount = 0
        var y: CGFloat = 0
        var maximumRowWidth: CGFloat = 0

        func finishRow(endingAt end: Int) {
            guard end > rowStart else { return }
            for index in rowStart..<end {
                frames[index].origin.y = y
                frames[index].size.height = rowHeight
            }
            maximumRowWidth = max(maximumRowWidth, rowWidth)
            y += rowHeight + verticalSpacing
            rowStart = end
            rowWidth = 0
            rowHeight = 0
            rowItemCount = 0
        }

        for (index, originalSize) in sizes.enumerated() {
            let size = CGSize(
                width: min(originalSize.width, widthLimit),
                height: originalSize.height
            )
            let itemSpacing = rowItemCount > 0 ? horizontalSpacing : 0
            if rowItemCount > 0, rowWidth + itemSpacing + size.width > widthLimit {
                finishRow(endingAt: index)
            }
            let x = rowItemCount > 0 ? rowWidth + horizontalSpacing : 0
            frames.append(CGRect(origin: CGPoint(x: x, y: y), size: size))
            rowWidth = x + size.width
            rowHeight = max(rowHeight, size.height)
            rowItemCount += 1
        }
        finishRow(endingAt: sizes.count)

        return CampusWrappingActionLayoutResult(
            size: CGSize(
                width: min(widthLimit, maximumRowWidth),
                height: max(0, y - verticalSpacing)
            ),
            frames: frames
        )
    }
}

private struct CampusWrappingActionLayout: Layout {
    let horizontalSpacing: CGFloat
    let verticalSpacing: CGFloat

    func sizeThatFits(
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) -> CGSize {
        result(proposal: proposal, subviews: subviews).size
    }

    func placeSubviews(
        in bounds: CGRect,
        proposal: ProposedViewSize,
        subviews: Subviews,
        cache: inout ()
    ) {
        let measured = result(
            proposal: ProposedViewSize(width: bounds.width, height: proposal.height),
            subviews: subviews
        )
        for (index, subview) in subviews.enumerated() where index < measured.frames.count {
            let frame = measured.frames[index]
            subview.place(
                at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY),
                anchor: .topLeading,
                proposal: ProposedViewSize(width: frame.width, height: frame.height)
            )
        }
    }

    private func result(
        proposal: ProposedViewSize,
        subviews: Subviews
    ) -> CampusWrappingActionLayoutResult {
        let availableWidth = proposal.width.map { max(0, $0) }
        let sizes = subviews.map { subview in
            guard let availableWidth else {
                return subview.sizeThatFits(.unspecified)
            }
            return subview.sizeThatFits(
                ProposedViewSize(width: availableWidth, height: proposal.height)
            )
        }
        return CampusWrappingActionPlacement.place(
            sizes: sizes,
            availableWidth: availableWidth,
            horizontalSpacing: horizontalSpacing,
            verticalSpacing: verticalSpacing
        )
    }
}

/// Places complete action controls from leading to trailing and moves a
/// control to the next row when the available width cannot contain it.
struct CampusWrappingActionGroup<Content: View>: View {
    var horizontalSpacing: CGFloat = CampusLayoutMetrics.actionSpacing
    var verticalSpacing: CGFloat = CampusLayoutMetrics.actionSpacing
    @ViewBuilder let content: Content

    init(
        horizontalSpacing: CGFloat = CampusLayoutMetrics.actionSpacing,
        verticalSpacing: CGFloat = CampusLayoutMetrics.actionSpacing,
        @ViewBuilder content: () -> Content
    ) {
        self.horizontalSpacing = horizontalSpacing
        self.verticalSpacing = verticalSpacing
        self.content = content()
    }

    var body: some View {
        CampusWrappingActionLayout(
            horizontalSpacing: horizontalSpacing,
            verticalSpacing: verticalSpacing
        ) {
            content
        }
    }
}
