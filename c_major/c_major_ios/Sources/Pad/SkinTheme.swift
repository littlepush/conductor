import SwiftUI

/// The 16 skin color keys, identical in meaning across every skin
/// (`designs/web/design-tokens.md`). A skin changes colors only — layout,
/// spacing and typography never change.
enum SkinColorKey: String, CaseIterable, Sendable {
    case bgBase = "bg-base"
    case bgPanel = "bg-panel"
    case bgElevated = "bg-elevated"
    case bgInset = "bg-inset"
    case borderSubtle = "border-subtle"
    case borderStrong = "border-strong"
    case textPrimary = "text-primary"
    case textSecondary = "text-secondary"
    case textDim = "text-dim"
    case accent = "accent"
    case accentSoft = "accent-soft"
    case ok
    case warn
    case err
    case errSoft = "err-soft"
    case info
}

/// One appearance by name. The eight built-in names match the web
/// appearance page; `custom` stands for a server-stored skin.
enum AppearanceChoice: String, CaseIterable, Sendable, Identifiable {
    case terminal
    case phantom
    case paper
    case ember
    case orchid
    case glacier
    case dusk
    case slate
    case custom

    var id: String { rawValue }

    /// The display name shown on the appearance card.
    var displayName: String {
        switch self {
        case .terminal: return "Terminal"
        case .phantom: return "Phantom"
        case .paper: return "Paper"
        case .ember: return "Ember"
        case .orchid: return "Orchid"
        case .glacier: return "Glacier"
        case .dusk: return "Dusk"
        case .slate: return "Slate"
        case .custom: return "Custom"
        }
    }

    /// First use is terminal (design §4.1).
    static let defaultValue: AppearanceChoice = .terminal
}

/// The 16 resolved colors of one appearance. Built-ins carry the exact
/// values from `designs/web/design-tokens.md`; a custom skin resolves from
/// its server-stored colors map. The palette also decides the color scheme:
/// the shell paints its chrome with the skin colors, and the matching
/// scheme keeps the system-adaptive content (text, separators, system
/// controls) readable on top of them.
struct SkinPalette: Equatable, Sendable {
    let colors: [SkinColorKey: Color]
    /// True when the skin's base background is light (only Paper today);
    /// decides the forced color scheme.
    let baseIsLight: Bool

    /// The color scheme the skin's backgrounds call for.
    var preferredColorScheme: ColorScheme {
        baseIsLight ? .light : .dark
    }

    /// Values in design-tokens.md order: bg-base, bg-panel, bg-elevated,
    /// bg-inset, border-subtle, border-strong, text-primary, text-secondary,
    /// text-dim, accent, accent-soft, ok, warn, err, err-soft, info.
    private static let hexTables: [AppearanceChoice: [String]] = [
        .terminal: ["#0A0E0A", "#0E140E", "#141C14", "#070A07", "#1D281D", "#2E4030", "#D8E6D8", "#8DA68D", "#54684F", "#4AFF8A", "#16301F", "#4AFF8A", "#FFB84A", "#FF5F5F", "#FF5F571F", "#4AC8FF"],
        .phantom: ["#0B0B14", "#10101C", "#171728", "#080812", "#24243E", "#38385C", "#E4E4F6", "#9595BA", "#5D5D82", "#5AE0FF", "#12303C", "#5AFFC8", "#FFB84A", "#FF6A8A", "#FF6B8A1F", "#8A7AFF"],
        .paper: ["#F2F0E9", "#FAF8F2", "#FFFFFF", "#E9E6DC", "#DCD8CC", "#C2BDAE", "#242720", "#5D6152", "#9A9E8B", "#0E7A3D", "#DDEEDD", "#1D8A4C", "#B06900", "#C23A3A", "#C6282814", "#2266CC"],
        .ember: ["#1D1E18", "#242520", "#2E2F27", "#161711", "#34352B", "#4A493E", "#F4F4EE", "#A6A499", "#75715E", "#FFD866", "#383115", "#A6E22E", "#FD971F", "#F92672", "#F926721F", "#66D9EF"],
        .orchid: ["#191A24", "#1F202B", "#2A2C3A", "#14151E", "#303348", "#44475A", "#F1F1F7", "#A3AAC6", "#6272A4", "#BD93F9", "#302A4D", "#50FA7B", "#FFB86C", "#FF5555", "#FF55551F", "#8BE9FD"],
        .glacier: ["#262B35", "#2E3440", "#3B4252", "#20252E", "#3A4150", "#4C566A", "#ECEFF4", "#A7B1C2", "#6F7D94", "#88C0D0", "#2C3E49", "#A3BE8C", "#EBCB8B", "#BF616A", "#BF616A1F", "#81A1C1"],
        .dusk: ["#14141D", "#1A1B26", "#24283B", "#0F0F16", "#292E42", "#414868", "#C8D3F5", "#9AA5CE", "#565F89", "#7AA2F7", "#20304F", "#9ECE6A", "#E0AF68", "#F7768E", "#F7768E1F", "#7DCFFF"],
        .slate: ["#21252B", "#282C34", "#333842", "#1B1E24", "#353B45", "#4D5566", "#DCDFE4", "#9DA5B4", "#5C6370", "#61AFEF", "#26344A", "#98C379", "#E5C07B", "#E06C75", "#E06C751F", "#C678DD"],
    ]

    /// The palette for one built-in appearance.
    init(_ choice: AppearanceChoice) {
        guard choice != .custom, let hexes = Self.hexTables[choice] else {
            // `.custom` needs the server colors; build with an empty map and
            // let `init(name:colors:)` fill it. Kept safe here so a mistake
            // still renders instead of crashing.
            colors = [:]
            baseIsLight = false
            return
        }
        var map: [SkinColorKey: Color] = [:]
        for (index, key) in SkinColorKey.allCases.enumerated() where index < hexes.count {
            map[key] = Self.color(fromHex: hexes[index])
        }
        colors = map
        // The hex table's first entry is always bg-base (design-tokens order).
        baseIsLight = Self.isLightHex(hexes[0])
    }

    /// The palette for a custom skin's stored colors map. Missing keys fall
    /// back to the terminal default so an incomplete skin still renders.
    init(colors customColors: [String: String]) {
        var map: [SkinColorKey: Color] = SkinPalette(.terminal).colors
        for key in SkinColorKey.allCases {
            if let hex = customColors[key.rawValue] {
                map[key] = Self.color(fromHex: hex)
            }
        }
        colors = map
        baseIsLight = Self.isLightHex(customColors["bg-base"] ?? "")
    }

    /// Luminance of a 6- or 8-digit hex (the alpha byte of an 8-digit value
    /// is ignored — the design allows both shapes, and a light color stays
    /// light whichever it ships as). Above the midpoint reads as light. Used
    /// only for the scheme decision; invalid values stay dark (the terminal
    /// default is dark anyway).
    private static func isLightHex(_ hex: String) -> Bool {
        var body = hex
        if body.hasPrefix("#") {
            body.removeFirst()
        }
        guard body.count == 6 || body.count == 8, let value = UInt64(body, radix: 16) else {
            return false
        }
        let red: Double
        let green: Double
        let blue: Double
        if body.count == 8 {
            red = Double((value >> 24) & 0xFF)
            green = Double((value >> 16) & 0xFF)
            blue = Double((value >> 8) & 0xFF)
        } else {
            red = Double((value >> 16) & 0xFF)
            green = Double((value >> 8) & 0xFF)
            blue = Double(value & 0xFF)
        }
        let luminance = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255
        return luminance > 0.5
    }

    func color(_ key: SkinColorKey) -> Color {
        colors[key] ?? .clear
    }

    /// Parses `#rgb` 6- or 8-digit hex; invalid values fall back to clear so
    /// a bad custom skin cannot crash the shell. Internal for the palette
    /// tests, which pin the exact design-token values through it.
    static func color(fromHex hex: String) -> Color {
        var body = hex
        if body.hasPrefix("#") {
            body.removeFirst()
        }
        guard body.count == 6 || body.count == 8, let value = UInt64(body, radix: 16) else {
            return .clear
        }
        let red: UInt64
        let green: UInt64
        let blue: UInt64
        let alpha: UInt64
        if body.count == 8 {
            red = (value >> 24) & 0xFF
            green = (value >> 16) & 0xFF
            blue = (value >> 8) & 0xFF
            alpha = value & 0xFF
        } else {
            red = (value >> 16) & 0xFF
            green = (value >> 8) & 0xFF
            blue = value & 0xFF
            alpha = 0xFF
        }
        return Color(
            .sRGB,
            red: Double(red) / 255,
            green: Double(green) / 255,
            blue: Double(blue) / 255,
            opacity: Double(alpha) / 255
        )
    }

    /// The full 16-key color map of a built-in skin as hex strings — used by
    /// the custom-skin editor's "start from a base skin" step.
    static func baseColorsHex(for choice: AppearanceChoice) -> [String: String] {
        guard choice != .custom, let hexes = hexTables[choice] else { return [:] }
        var map: [String: String] = [:]
        for (index, key) in SkinColorKey.allCases.enumerated() where index < hexes.count {
            map[key.rawValue] = hexes[index]
        }
        return map
    }
}

/// Per-device appearance state for the Pad shell (design §4.1): the choice
/// per server, the selected custom skin id, and the two bar collapse flags.
/// One JSON file under Application Support; `PadPreferencesStore` is the
/// single write entry.
@MainActor
final class PadPreferencesStore: ObservableObject {
    enum PadPreferencesError: LocalizedError {
        case persistenceFailed(String)

        var errorDescription: String? {
            switch self {
            case .persistenceFailed(let reason):
                return "Saving the appearance settings on this device failed: \(reason)"
            }
        }
    }

    private struct File: Codable {
        var leftBarCollapsed = false
        var rightBarCollapsed = false
        var appearanceChoice: [String: String] = [:]
        var selectedSkinID: [String: String] = [:]
    }

    @Published private(set) var leftBarCollapsed: Bool
    @Published private(set) var rightBarCollapsed: Bool
    @Published private(set) var appearanceChoice: [String: String]
    @Published private(set) var selectedSkinID: [String: String]

    private let fileURL: URL

    /// - Parameter directory: storage root; tests pass a scratch directory.
    init(directory: URL? = nil) {
        let base = directory ?? Self.defaultDirectory()
        self.fileURL = base.appendingPathComponent("pad-preferences.json")
        let loaded = (try? Data(contentsOf: fileURL))
            .flatMap { try? JSONDecoder().decode(File.self, from: $0) } ?? File()
        leftBarCollapsed = loaded.leftBarCollapsed
        rightBarCollapsed = loaded.rightBarCollapsed
        appearanceChoice = loaded.appearanceChoice
        selectedSkinID = loaded.selectedSkinID
    }

    private static func defaultDirectory() -> URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("CMajor", isDirectory: true)
    }

    /// The appearance chosen for one server; servers without a record use
    /// the terminal default.
    func appearance(for serverID: UUID) -> AppearanceChoice {
        AppearanceChoice(rawValue: appearanceChoice[serverID.uuidString] ?? "") ?? .terminal
    }

    /// The selected custom skin id for one server; only meaningful when the
    /// appearance choice is `custom`.
    func skinID(for serverID: UUID) -> String? {
        selectedSkinID[serverID.uuidString]
    }

    /// One bar toggle, written before publish so a failed write keeps the
    /// previous state visible (same rule as the connection store).
    func setLeftBarCollapsed(_ collapsed: Bool) throws {
        var file = currentFile()
        file.leftBarCollapsed = collapsed
        try persist(file)
        leftBarCollapsed = collapsed
    }

    func setRightBarCollapsed(_ collapsed: Bool) throws {
        var file = currentFile()
        file.rightBarCollapsed = collapsed
        try persist(file)
        rightBarCollapsed = collapsed
    }

    /// Selects the appearance for one server. `custom` requires a skin id;
    /// any other choice clears the stored skin id.
    func setAppearance(_ choice: AppearanceChoice, skinID: String? = nil, for serverID: UUID) throws {
        var file = currentFile()
        file.appearanceChoice[serverID.uuidString] = choice.rawValue
        if choice == .custom, let skinID {
            file.selectedSkinID[serverID.uuidString] = skinID
        } else {
            file.selectedSkinID[serverID.uuidString] = nil
        }
        try persist(file)
        appearanceChoice = file.appearanceChoice
        selectedSkinID = file.selectedSkinID
    }

    /// The server deleted the selected skin: fall back to terminal and clear
    /// the id (design §4.1). A no-op when another skin is selected.
    func revertSelectedSkinIfNeeded(for serverID: UUID) throws {
        guard appearance(for: serverID) == .custom,
              let id = skinID(for: serverID) else {
            return
        }
        var file = currentFile()
        file.appearanceChoice[serverID.uuidString] = AppearanceChoice.terminal.rawValue
        file.selectedSkinID[serverID.uuidString] = nil
        try persist(file)
        appearanceChoice = file.appearanceChoice
        selectedSkinID = file.selectedSkinID
        _ = id
    }

    /// Removes the per-server appearance records when the connection is
    /// deleted on this device.
    func removeAll(for serverID: UUID) throws {
        var file = currentFile()
        file.appearanceChoice[serverID.uuidString] = nil
        file.selectedSkinID[serverID.uuidString] = nil
        try persist(file)
        appearanceChoice = file.appearanceChoice
        selectedSkinID = file.selectedSkinID
    }

    private func currentFile() -> File {
        var file = File()
        file.leftBarCollapsed = leftBarCollapsed
        file.rightBarCollapsed = rightBarCollapsed
        file.appearanceChoice = appearanceChoice
        file.selectedSkinID = selectedSkinID
        return file
    }

    private func persist(_ file: File) throws {
        do {
            let directory = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let data = try JSONEncoder().encode(file)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            throw PadPreferencesError.persistenceFailed(error.localizedDescription)
        }
    }
}
