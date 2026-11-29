import SwiftUI

/// Vector artwork exported from the approved Penpot files.
enum DesignAssetCatalog {
    private static let symbolAssets: [String: String] = [
        "sidebar.left": "DesignSymbolSidebarLeft",
        "sidebar.right": "DesignSymbolSidebarRight",
        "plus": "DesignSymbolPlus",
        "magnifyingglass": "DesignSymbolMagnifyingglass",
        "archivebox": "DesignSymbolArchivebox",
        "terminal": "DesignSymbolTerminal",
        "folder": "DesignSymbolFolder",
        "gearshape": "DesignSymbolGearshape",
        "doc.text": "DesignSymbolDocText",
        "photo": "DesignSymbolPhoto",
        "paperclip": "DesignSymbolPaperclip",
        "square.and.arrow.down": "DesignSymbolSquareArrowDown",
        "arrow.triangle.branch": "DesignSymbolBranch",
        "cpu": "DesignSymbolCpu",
        "brain": "DesignSymbolBrain",
        "hand.raised": "DesignSymbolHandRaised",
        "play.fill": "DesignSymbolPlayFill",
        "pencil": "DesignSymbolPencil",
        "square.and.pencil": "DesignSymbolPencil",
        "xmark": "DesignSymbolXmark",
        "stop.fill": "DesignSymbolStopFill",
        "checkmark": "DesignSymbolCheckmark",
        "clock": "DesignSymbolClock",
        "arrow.clockwise": "DesignSymbolArrowClockwise",
        "slider.horizontal.3": "DesignSymbolSliderHorizontal3",
        "square.stack.3d.up": "DesignSymbolSquareStack3dUp",
        "waveform.path.ecg": "DesignSymbolWaveformPathEcg",
        "arrow.triangle.2.circlepath": "DesignSymbolArrowTriangle2Circlepath",
        "chevron.right": "DesignSymbolChevronRight",
        "chevron.down": "DesignSymbolChevronDown",
        "chevron.left": "DesignSymbolChevronLeft",
        "tray": "DesignSymbolTray",
        "rectangle.stack": "DesignSymbolRectangleStack",
        "questionmark.bubble": "DesignSymbolQuestionmarkBubble",
        "server.rack": "DesignSymbolServerRack",
        "paintpalette": "DesignSymbolPaintpalette",
        "keyboard": "DesignSymbolKeyboard",
        "arrow.up.right": "DesignSymbolArrowUpRight",
        "arrow.up.circle.fill": "DesignSymbolArrowUpRight",
        "arrow.turn.down.left": "DesignSymbolQueueAction",
        "sparkles": "DesignSymbolSparkles",
    ]

    static func assetName(for symbolName: String) -> String? {
        symbolAssets[symbolName]
    }

    static var assetNames: [String] {
        Array(Set(symbolAssets.values)).sorted()
    }
}

/// An icon exported from Penpot and rendered as a tintable vector asset.
struct DesignIcon: View {
    let assetName: String
    let size: CGFloat?

    init(
        _ assetName: String,
        size: CGFloat? = nil
    ) {
        self.assetName = assetName
        self.size = size
    }

    init?(
        symbolName: String,
        size: CGFloat? = nil
    ) {
        guard let assetName = DesignAssetCatalog.assetName(for: symbolName) else {
            return nil
        }
        self.init(assetName, size: size)
    }

    @ViewBuilder
    var body: some View {
        if let size {
            icon
                .resizable()
                .scaledToFit()
                .frame(width: size, height: size)
                .accessibilityHidden(true)
        } else {
            icon
                .accessibilityHidden(true)
        }
    }

    private var icon: Image {
        Image(assetName)
            .renderingMode(.template)
    }
}
