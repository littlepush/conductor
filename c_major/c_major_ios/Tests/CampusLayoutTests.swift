import CoreGraphics
import SwiftUI
import XCTest
@testable import c_major_ios

final class CampusLayoutTests: XCTestCase {
    func testSharedMetricsMatchTheCampusAlignmentGuides() {
        XCTAssertEqual(CampusLayoutMetrics.phoneFormInset, 16)
        XCTAssertEqual(CampusLayoutMetrics.phoneSessionInset, 20)
        XCTAssertEqual(CampusLayoutMetrics.padSessionInset, 32)
        XCTAssertEqual(CampusLayoutMetrics.padInspectorInset, 20)
        XCTAssertEqual(CampusLayoutMetrics.expandedTurnInset, 16)
        XCTAssertEqual(CampusLayoutMetrics.iconLabelSpacing, 8)
        XCTAssertEqual(CampusLayoutMetrics.titleDetailSpacing, 4)
        XCTAssertEqual(CampusLayoutMetrics.sectionContentSpacing, 8)
        XCTAssertEqual(CampusLayoutMetrics.relatedGroupSpacing, 12)
        XCTAssertEqual(CampusLayoutMetrics.spaciousRelatedGroupSpacing, 16)
        XCTAssertEqual(CampusLayoutMetrics.independentSectionSpacing, 24)
        XCTAssertEqual(CampusLayoutMetrics.dataRowMinimumHeight, 28)
        XCTAssertEqual(CampusLayoutMetrics.actionSpacing, 8)
        XCTAssertEqual(CampusLayoutMetrics.padLeftColumnWidth, 200)
        // The center column has no fixed width any more: it fills the
        // middle region between the side columns (ad858582).
        XCTAssertEqual(CampusLayoutMetrics.padRightColumnWidth, 238)
        XCTAssertEqual(CampusLayoutMetrics.padThreeColumnMinimumWidth, 740)
    }

    func testTrailingColumnStaysInlineWhenBothColumnsFit() {
        XCTAssertFalse(
            CampusTrailingColumnArrangement.wraps(
                titleWidth: 180,
                trailingWidth: 48,
                availableWidth: 260
            )
        )
    }

    func testTrailingColumnDecisionUsesTheTitleRowWidth() {
        XCTAssertFalse(
            CampusTrailingColumnArrangement.wraps(
                titleWidth: 80,
                trailingWidth: 40,
                availableWidth: 128
            )
        )
    }

    func testTrailingColumnWrapsWhenTheFullValuesDoNotFit() {
        XCTAssertTrue(
            CampusTrailingColumnArrangement.wraps(
                titleWidth: 220,
                trailingWidth: 72,
                availableWidth: 260
            )
        )
        XCTAssertFalse(
            CampusTrailingColumnArrangement.wraps(
                titleWidth: 300,
                trailingWidth: 0,
                availableWidth: 260
            )
        )
    }

    func testWrappedDataRowPlacesDetailBeforeTrailingContent() {
        let placement = CampusDataRowPlacement.wrapped(
            titleHeight: 21,
            detailHeight: 17,
            trailingHeight: 17
        )

        XCTAssertEqual(placement.detailY, 25)
        XCTAssertEqual(placement.trailingY, 46)
        XCTAssertEqual(placement.height, 63)
    }

    @MainActor
    func testCollapsedToolRowMeasuresWithoutTheRegularExpansionButtonHeight() throws {
        let tool = ToolCallRecord(
            toolCallID: "tool-1", turnID: "turn-1", jobID: nil,
            subagent: nil, title: "Bash", name: "bash", kind: nil,
            action: "other", status: "completed", targets: nil,
            content: nil, startedAt: "2026-11-01T10:00:00Z",
            endedAt: "2026-11-01T10:00:01Z",
            raw: .object(["rawInput": .string("pwd")])
        )
        let toolRow = ToolCallRowView(tool: tool, onOpenFile: { _ in })
            .environment(\.skinPalette, SkinPalette(.silver))
            .frame(width: 330)
        let regularRow = CampusDataRow(
            title: "Regular row", isExpanded: false, onToggleExpansion: {}
        ) {
            Text("1s")
        }
        .environment(\.skinPalette, SkinPalette(.silver))
        .frame(width: 330)
        let enlargedToolRow = ToolCallRowView(tool: tool, onOpenFile: { _ in })
            .environment(\.skinPalette, SkinPalette(.silver))
            .environment(\.dynamicTypeSize, .accessibility5)
            .frame(width: 330)
        let expandedToolRow = ToolCallRowView(
            tool: tool, onOpenFile: { _ in }, detailsExpanded: true
        )
        .environment(\.skinPalette, SkinPalette(.silver))
        .frame(width: 330)
        .background(Color.white)
        let toolList = VStack(spacing: 0) {
            ForEach(0..<4, id: \.self) { _ in
                ToolCallRowView(tool: tool, onOpenFile: { _ in })
            }
        }
        .environment(\.skinPalette, SkinPalette(.silver))
        .frame(width: 330)
        .background(Color.white)

        let toolHeight = try XCTUnwrap(ImageRenderer(content: toolRow).uiImage).size.height
        let regularHeight = try XCTUnwrap(ImageRenderer(content: regularRow).uiImage).size.height
        let enlargedHeight = try XCTUnwrap(ImageRenderer(content: enlargedToolRow).uiImage).size.height
        let expandedImage = try XCTUnwrap(ImageRenderer(content: expandedToolRow).uiImage)
        let listImage = try XCTUnwrap(ImageRenderer(content: toolList).uiImage)
        XCTAssertEqual(toolHeight, CampusControlMetrics.touchTarget)
        XCTAssertGreaterThanOrEqual(regularHeight, CampusControlMetrics.touchTarget)
        XCTAssertGreaterThan(enlargedHeight, toolHeight)
        XCTAssertGreaterThan(expandedImage.size.height, toolHeight)
        XCTAssertLessThanOrEqual(listImage.size.height, 176)
        let attachment = XCTAttachment(image: listImage)
        attachment.name = "Collapsed tool rows"
        attachment.lifetime = .keepAlways
        add(attachment)
        let expandedAttachment = XCTAttachment(image: expandedImage)
        expandedAttachment.name = "Expanded tool row"
        expandedAttachment.lifetime = .keepAlways
        add(expandedAttachment)
    }

    func testActionPlacementKeepsEqualRowHeightsAndWrapsCompleteActions() {
        let result = CampusWrappingActionPlacement.place(
            sizes: [
                CGSize(width: 92, height: 44),
                CGSize(width: 116, height: 52),
                CGSize(width: 88, height: 44),
            ],
            availableWidth: 240
        )

        XCTAssertEqual(result.size, CGSize(width: 216, height: 104))
        XCTAssertEqual(result.frames[0], CGRect(x: 0, y: 0, width: 92, height: 52))
        XCTAssertEqual(result.frames[1], CGRect(x: 100, y: 0, width: 116, height: 52))
        XCTAssertEqual(result.frames[2], CGRect(x: 0, y: 60, width: 88, height: 44))
    }

    func testActionPlacementStacksAnOversizedActionWithoutClippingItsHeight() {
        let result = CampusWrappingActionPlacement.place(
            sizes: [
                CGSize(width: 300, height: 64),
                CGSize(width: 80, height: 44),
            ],
            availableWidth: 200
        )

        XCTAssertEqual(result.size, CGSize(width: 200, height: 116))
        XCTAssertEqual(result.frames[0], CGRect(x: 0, y: 0, width: 200, height: 64))
        XCTAssertEqual(result.frames[1], CGRect(x: 0, y: 72, width: 80, height: 44))
    }

    func testActionPlacementUsesSeparateRowsAtZeroWidth() {
        let result = CampusWrappingActionPlacement.place(
            sizes: [
                CGSize(width: 80, height: 44),
                CGSize(width: 90, height: 52),
            ],
            availableWidth: 0
        )

        XCTAssertEqual(result.size, CGSize(width: 0, height: 104))
        XCTAssertEqual(result.frames[0], CGRect(x: 0, y: 0, width: 0, height: 44))
        XCTAssertEqual(result.frames[1], CGRect(x: 0, y: 52, width: 0, height: 52))
    }

    @MainActor
    func testActionRowMeasuresTextAndMovesTheActionBelowWhenNeeded() throws {
        func renderedHeight(width: CGFloat, size: DynamicTypeSize) throws -> CGFloat {
            let row = CampusActionRow(
                title: "AGENTS.md",
                detail: "Global instructions and provider-specific sections.",
                leadingAssetName: "SettingsExtensionsAgentsIcon",
                onActivate: {}
            ) {
                CampusButton(title: "Edit", systemImage: nil, action: {})
                    .frame(minWidth: 142)
            }
            .environment(\.skinPalette, SkinPalette(.silver))
            .environment(\.dynamicTypeSize, size)
            .frame(width: width)

            let renderer = ImageRenderer(content: row)
            renderer.scale = 1
            return try XCTUnwrap(renderer.uiImage).size.height
        }

        let wideHeight = try renderedHeight(width: 858, size: .medium)
        let narrowHeight = try renderedHeight(width: 300, size: .medium)
        let accessibilityHeight = try renderedHeight(width: 300, size: .accessibility5)

        XCTAssertGreaterThan(narrowHeight, wideHeight)
        XCTAssertGreaterThan(accessibilityHeight, narrowHeight)
    }
}
