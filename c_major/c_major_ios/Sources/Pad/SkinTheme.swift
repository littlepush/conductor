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

/// One appearance by name. The stored `graphite` and `silver` values stay
/// compatible with existing preferences, while their user-facing names and
/// colors follow the Campus Night and Campus boards. The eight named skins
/// remain available below the base appearances; `custom` stands for a
/// server-stored skin.
enum AppearanceChoice: String, CaseIterable, Sendable, Identifiable {
    case graphite
    case silver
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
        case .graphite: return "Campus Night"
        case .silver: return "Campus"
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

    /// The two base appearances the Appearance page shows as the preview
    /// cards; the remaining built-ins are the "skins" section.
    static let baseChoices: [AppearanceChoice] = [.graphite, .silver]

    /// The eight built-in skins shown below the base cards.
    static let skinChoices: [AppearanceChoice] = [
        .terminal, .phantom, .paper, .ember, .orchid, .glacier, .dusk, .slate,
    ]

    /// First use is Campus (`silver`), matching the first-connection boards
    /// so the login screen and the shell after login share one skin and the
    /// appearance never jumps on the first sign-in.
    static let defaultValue: AppearanceChoice = .silver
}

/// Native semantic colors that are not represented by the server's 16 skin
/// keys. Campus controls use these roles so a selected row, an input field,
/// and a primary action do not reuse the brand accent for unrelated states.
enum CampusColorRole: CaseIterable, Sendable {
    case contentBackground
    case navigationBackground
    case navigationBottomBackground
    case inspectorBackground
    case controlBackground
    case secondaryActionBackground
    case appearanceCardBackground
    case appearancePreviewAccent
    case optionsPanelBackground
    case messageOptionsSecondaryText
    case messageOptionsDragIndicator
    case messageOptionsActionBackground
    case messageOptionsActionText
    case settingsContentIcon
    case settingsNavigationChevron
    case codeBackground
    case fieldBackground
    case selectedBackground
    case primaryText
    case identityText
    case secondaryText
    case metadataText
    case fieldText
    case choiceText
    case primaryActionTop
    case primaryActionBottom
    case primaryActionText
    case activeText
    case choiceSelectedText
    case waiting
    case success
    case failure
    case brandAccent
}

/// The 16 stored colors of one appearance. Campus Night and Campus use the
/// native design guide; the remaining skins keep their existing values. A
/// custom skin resolves from its server-stored color map. The palette also
/// chooses the system color scheme so adaptive controls remain readable.
struct SkinPalette: Equatable, Sendable {
    let colors: [SkinColorKey: Color]
    private let baseAppearance: AppearanceChoice?
    /// True when the skin's base background is light (Campus and Paper);
    /// decides the forced color scheme.
    let baseIsLight: Bool

    /// The color scheme the skin's backgrounds call for.
    var preferredColorScheme: ColorScheme {
        baseIsLight ? .light : .dark
    }

    /// The finalized Campus artwork keeps its exported colors. Other
    /// appearances tint the same exported geometry with their own body and
    /// brand colors.
    var conductorMarkPreservesArtworkColors: Bool {
        baseAppearance == .graphite || baseAppearance == .silver
    }

    var conductorMarkUsesGraphiteArtwork: Bool {
        baseAppearance == .graphite
    }

    /// Values in design-tokens.md order: bg-base, bg-panel, bg-elevated,
    /// bg-inset, border-subtle, border-strong, text-primary, text-secondary,
    /// text-dim, accent, accent-soft, ok, warn, err, err-soft, info.
    ///
    /// The two base tables use the exact labeled colors from the Campus
    /// design guide. Their raw names remain unchanged because preferences
    /// and server-stored custom skins already use those values.
    private static let hexTables: [AppearanceChoice: [String]] = [
        .graphite: ["#17191B", "#202225", "#202224", "#101314", "#26292B", "#58696E", "#EBEDEB", "#C0C4C4", "#9FA6A6", "#ED956F", "#34383A", "#A4B9A5", "#EFBB79", "#F0A5A5", "#38292A", "#FF9B75"],
        .silver: ["#FFFFFF", "#F8F9FC", "#F4F6FA", "#E9EFEE", "#DDE5E4", "#9AA8A7", "#23242B", "#555A62", "#585D64", "#AE4B29", "#DEF0EB", "#307966", "#865A25", "#AA454B", "#F2E0E0", "#007D75"],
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
            baseAppearance = nil
            baseIsLight = false
            return
        }
        var map: [SkinColorKey: Color] = [:]
        for (index, key) in SkinColorKey.allCases.enumerated() where index < hexes.count {
            map[key] = Self.color(fromHex: hexes[index])
        }
        colors = map
        baseAppearance = choice
        // The hex table's first entry is always bg-base (design-tokens order).
        baseIsLight = Self.isLightHex(hexes[0])
    }

    /// The palette for a custom skin's stored colors map. Missing keys fall
    /// back to the base appearance default so an incomplete skin still
    /// renders.
    init(colors customColors: [String: String]) {
        var map: [SkinColorKey: Color] = SkinPalette(AppearanceChoice.defaultValue).colors
        for key in SkinColorKey.allCases {
            if let hex = customColors[key.rawValue] {
                map[key] = Self.color(fromHex: hex)
            }
        }
        colors = map
        baseAppearance = nil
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

    /// Resolves a native Campus role. The two base appearances use exact
    /// component colors. Other built-in and custom skins derive the same
    /// meaning from their existing 16 keys so they remain usable.
    func color(_ role: CampusColorRole) -> Color {
        if baseAppearance == .graphite {
            return Self.color(fromHex: Self.campusNightRoleHex[role] ?? "")
        }
        if baseAppearance == .silver {
            return Self.color(fromHex: Self.campusRoleHex[role] ?? "")
        }
        return derivedColor(for: role)
    }

    private func derivedColor(for role: CampusColorRole) -> Color {
        switch role {
        case .contentBackground: color(.bgBase)
        case .navigationBackground, .navigationBottomBackground: color(.bgPanel)
        case .inspectorBackground: color(.bgElevated)
        case .controlBackground: color(.bgElevated)
        case .secondaryActionBackground: color(.bgElevated)
        case .appearanceCardBackground: color(.bgElevated)
        case .appearancePreviewAccent: color(.accentSoft)
        case .optionsPanelBackground: color(.bgPanel)
        case .messageOptionsSecondaryText: color(.textSecondary)
        case .messageOptionsDragIndicator: color(.textSecondary)
        case .messageOptionsActionBackground: color(.accentSoft)
        case .messageOptionsActionText: color(.accent)
        case .settingsContentIcon: color(.textSecondary)
        case .settingsNavigationChevron: color(.textDim)
        case .codeBackground, .fieldBackground: color(.bgInset)
        case .selectedBackground: color(.accentSoft)
        case .primaryText, .identityText, .fieldText, .choiceText, .primaryActionText:
            color(.textPrimary)
        case .secondaryText: color(.textSecondary)
        case .metadataText: color(.textDim)
        case .primaryActionTop: color(.accent)
        case .primaryActionBottom: color(.accent)
        case .activeText, .choiceSelectedText: color(.info)
        case .waiting: color(.warn)
        case .success: color(.ok)
        case .failure: color(.err)
        case .brandAccent: color(.accent)
        }
    }

    private static let campusNightRoleHex: [CampusColorRole: String] = [
        // Running-session boards override the older color-guide value.
        .contentBackground: "#20272B",
        .navigationBackground: "#202225",
        .navigationBottomBackground: "#202225",
        .inspectorBackground: "#202224",
        .controlBackground: "#26292B",
        .secondaryActionBackground: "#26292B",
        .appearanceCardBackground: "#202224",
        .appearancePreviewAccent: "#34383A",
        .optionsPanelBackground: "#202224",
        .messageOptionsSecondaryText: "#C0C4C4",
        .messageOptionsDragIndicator: "#C0C4C4",
        .messageOptionsActionBackground: "#476866",
        .messageOptionsActionText: "#E9F1F1",
        .settingsContentIcon: "#C0C4C4",
        .settingsNavigationChevron: "#C0C4C4",
        .codeBackground: "#101314",
        .fieldBackground: "#2A363B",
        .selectedBackground: "#34383A",
        .primaryText: "#EBEDEB",
        .identityText: "#EBEDEB",
        .secondaryText: "#C0C4C4",
        .metadataText: "#9FA6A6",
        .fieldText: "#E9F1F1",
        .choiceText: "#EBEDEB",
        .primaryActionTop: "#52716F",
        .primaryActionBottom: "#476866",
        .primaryActionText: "#E9F1F1",
        .activeText: "#FF9B75",
        .choiceSelectedText: "#FF9B75",
        .waiting: "#EFBB79",
        .success: "#A4B9A5",
        .failure: "#F0A5A5",
        .brandAccent: "#ED956F",
    ]

    private static let campusRoleHex: [CampusColorRole: String] = [
        .contentBackground: "#FFFFFF",
        .navigationBackground: "#F8F9FC",
        .navigationBottomBackground: "#F7F8FB",
        .inspectorBackground: "#F4F6FA",
        .controlBackground: "#F8F9F9",
        .secondaryActionBackground: "#F1F6F5",
        .appearanceCardBackground: "#F6F8F8",
        .appearancePreviewAccent: "#D9EEE9",
        .optionsPanelBackground: "#F2F6F6",
        .messageOptionsSecondaryText: "#617077",
        .messageOptionsDragIndicator: "#68777C",
        .messageOptionsActionBackground: "#D9EEE9",
        .messageOptionsActionText: "#11665E",
        .settingsContentIcon: "#46565B",
        .settingsNavigationChevron: "#617077",
        .codeBackground: "#E9EFEE",
        .fieldBackground: "#EDF2F1",
        .selectedBackground: "#DEF0EB",
        .primaryText: "#23242B",
        .identityText: "#25252C",
        .secondaryText: "#555A62",
        .metadataText: "#585D64",
        .fieldText: "#32444B",
        .choiceText: "#26343A",
        .primaryActionTop: "#ECF6F5",
        .primaryActionBottom: "#E2F0F1",
        .primaryActionText: "#007D75",
        .activeText: "#007D75",
        .choiceSelectedText: "#137B73",
        .waiting: "#865A25",
        .success: "#307966",
        .failure: "#AA454B",
        .brandAccent: "#AE4B29",
    ]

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
    /// the base appearance default.
    func appearance(for serverID: UUID) -> AppearanceChoice {
        AppearanceChoice(rawValue: appearanceChoice[serverID.uuidString] ?? "")
            ?? AppearanceChoice.defaultValue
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

    /// The server deleted the selected skin: fall back to the base
    /// appearance (design §4.1). A no-op when another skin is selected.
    func revertSelectedSkinIfNeeded(for serverID: UUID) throws {
        guard appearance(for: serverID) == .custom,
              skinID(for: serverID) != nil else {
            return
        }
        var file = currentFile()
        file.appearanceChoice[serverID.uuidString] = AppearanceChoice.defaultValue.rawValue
        file.selectedSkinID[serverID.uuidString] = nil
        try persist(file)
        appearanceChoice = file.appearanceChoice
        selectedSkinID = file.selectedSkinID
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

    /// The store's file, read-only for the Storage page's size line
    /// (design §6.2 — local usage comes from the local stores).
    var fileLocation: URL { fileURL }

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

    /// The palette for one server: the stored choice, or Campus Night
    /// default when the server has no record. A `custom` choice resolves
    /// against the passed custom skins; when the skin list is unavailable
    /// (the list lives on the server and has not loaded) the base appearance
    /// is used so the shell always renders something coherent.
    func palette(for serverID: UUID?, customSkins: [CustomSkin] = []) -> SkinPalette {
        guard let serverID else { return SkinPalette(AppearanceChoice.defaultValue) }
        let choice = appearance(for: serverID)
        if choice == .custom, let skinID = skinID(for: serverID),
           let skin = customSkins.first(where: { $0.id == skinID }) {
            return SkinPalette(colors: skin.colors)
        }
        if choice == .custom {
            return SkinPalette(AppearanceChoice.defaultValue)
        }
        return SkinPalette(choice)
    }
}

/// The environment key every themed view reads. The roots (phone container,
/// pad shell, settings overlay) inject the active server's palette, so the
/// shared views render the same Campus appearance on both devices
/// without each view resolving the store itself.
private struct SkinPaletteEnvironmentKey: EnvironmentKey {
    static let defaultValue: SkinPalette = SkinPalette(.graphite)
}

extension EnvironmentValues {
    /// The active appearance palette for native Campus views.
    var skinPalette: SkinPalette {
        get { self[SkinPaletteEnvironmentKey.self] }
        set { self[SkinPaletteEnvironmentKey.self] = newValue }
    }
}
