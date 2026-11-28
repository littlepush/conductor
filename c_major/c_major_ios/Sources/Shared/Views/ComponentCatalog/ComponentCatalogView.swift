import SwiftUI

/// Launch arguments accepted by the component catalog. The catalog exists so
/// the real Campus components can be inspected, operated and screenshot on
/// iPhone and iPad without a running server (`designs/mobile/components.md`,
/// foundation-components plan §10.2).
enum ComponentCatalog {
    static let launchArgument = "--component-catalog"
    static let sectionArgument = "--catalog-section"
    static let themeArgument = "--catalog-theme"
    static let contentSizeArgument = "--catalog-content-size"
    static let widthArgument = "--catalog-width"

    static var isRequested: Bool {
        #if DEBUG
        ProcessInfo.processInfo.arguments.contains(launchArgument)
        #else
        false
        #endif
    }

    /// The section opened at launch; nil shows the section list.
    static var requestedSection: String? {
        value(of: sectionArgument)
    }

    /// "campus" or "campus-night"; default is "campus".
    static var requestedThemeName: String {
        value(of: themeArgument) ?? "campus"
    }

    /// A DynamicTypeSize name such as "L" or "AX5"; nil keeps system size.
    static var requestedContentSizeName: String? {
        value(of: contentSizeArgument)
    }

    /// A window/content width in points, e.g. 402, 600 or 1194.
    static var requestedWidth: CGFloat? {
        value(of: widthArgument).flatMap { Double($0).map { CGFloat($0) } }
    }

    /// Maps a launch-argument name such as "L" or "AX5" to a DynamicTypeSize.
    static func dynamicTypeSize(named name: String) -> DynamicTypeSize? {
        switch name.uppercased() {
        case "M": return .medium
        case "L": return .large
        case "XL": return .xLarge
        case "XXL": return .xxLarge
        case "XXXL": return .xxxLarge
        case "AX1": return .accessibility1
        case "AX2": return .accessibility2
        case "AX3": return .accessibility3
        case "AX4": return .accessibility4
        case "AX5": return .accessibility5
        default: return nil
        }
    }

    private static func value(of argument: String) -> String? {
        let arguments = ProcessInfo.processInfo.arguments
        guard let index = arguments.firstIndex(of: argument),
              index + 1 < arguments.count else { return nil }
        return arguments[index + 1]
    }
}

/// Debug-only catalog of the real Campus components. Every example uses the
/// production component types with fixed in-process data; nothing here may
/// read user storage or touch the network.
struct ComponentCatalogView: View {
    enum Section: String, CaseIterable, Identifiable {
        case foundations = "Foundations"
        case actions = "Actions"
        case inputs = "Inputs"
        case contents = "Contents"
        case feedback = "Feedback"
        case rows = "Rows"
        case navigation = "Navigation"
        case containers = "Containers"

        var id: String { rawValue }

        /// Sections beyond the implemented families arrive with their
        /// component families in later steps of the plan; they stay visible
        /// as placeholders so the catalog structure is stable from day one.
        var isImplemented: Bool {
            self == .actions || self == .inputs || self == .contents
        }
    }

    @State private var selectedSection: Section = {
        Section(rawValue: ComponentCatalog.requestedSection ?? "") ?? .actions
    }()

    private let theme: AppearanceChoice
    private let contentSize: DynamicTypeSize?
    private let contentWidth: CGFloat?

    init() {
        theme = ComponentCatalog.requestedThemeName == "campus-night"
            ? .graphite
            : .silver
        contentSize = ComponentCatalog.requestedContentSizeName
            .flatMap { ComponentCatalog.dynamicTypeSize(named: $0) }
        contentWidth = ComponentCatalog.requestedWidth
    }

    /// The palette for the requested theme. Read locally instead of from the
    /// environment: a view cannot read an environment value that it sets on
    /// itself, and the inherited value is unset at the window root.
    private var palette: SkinPalette {
        SkinPalette(theme)
    }

    var body: some View {
        NavigationStack {
            Group {
                if let contentSize {
                    sectionList.dynamicTypeSize(contentSize)
                } else {
                    sectionList
                }
            }
            .navigationTitle("Component Catalog")
            .navigationBarTitleDisplayMode(.inline)
        }
        .environment(\.skinPalette, palette)
        .preferredColorScheme(theme == .graphite ? .dark : .light)
    }

    private var sectionList: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                // The catalog shows real Campus components only, so section
                // switching uses CampusSegmentedControl instead of the
                // system segmented picker.
                ScrollView(.horizontal, showsIndicators: false) {
                    CampusSegmentedControl(
                        options: Section.allCases,
                        title: { $0.rawValue },
                        selection: $selectedSection
                    )
                }
                .accessibilityIdentifier("catalog-section-picker")

                Group {
                    switch selectedSection {
                    case .actions: ActionExamples()
                    case .inputs: InputExamples()
                    case .contents: ContentExamples()
                    default: PlannedSectionPlaceholder(section: selectedSection)
                    }
                }
                .frame(maxWidth: contentWidth ?? .infinity, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(20)
        }
        .background(palette.color(.contentBackground))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("catalog-root")
    }
}

/// Rows for the sections whose component families are not implemented yet.
private struct PlannedSectionPlaceholder: View {
    let section: ComponentCatalogView.Section

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("\(section.rawValue) components")
                .campusTextStyle(.body)
            Text("This section is built in a later step of the foundation components plan.")
                .campusTextStyle(.caption)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("catalog-section-planned")
    }
}

/// A titled group of examples; keeps every state visible with a stable
/// accessibility identifier of the form `catalog-<family>-<state>`. Group
/// titles use the small control role so component examples dominate.
private struct ExampleGroup<Content: View>: View {
    let title: String
    @ViewBuilder let content: Content

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title)
                .campusTextStyle(.control)
                .foregroundStyle(palette.color(.secondaryText))
            content
        }
        // No identifier here: an identifier on this container propagates
        // down and replaces the per-state identifiers the tests rely on.
    }
}

// MARK: - Actions

private struct ActionExamples: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ExampleGroup(title: "Button / Primary") {
                stateRow(family: "button-primary") { state in
                    CampusButton(
                        title: "Continue",
                        systemImage: nil,
                        style: .primary,
                        isLoading: state == "loading"
                    ) {}
                    .disabled(state == "disabled")
                }
            }
            ExampleGroup(title: "Button / Secondary") {
                stateRow(family: "button-secondary") { state in
                    CampusButton(
                        title: "Continue",
                        systemImage: nil,
                        style: .secondary,
                        isLoading: state == "loading"
                    ) {}
                    .disabled(state == "disabled")
                }
            }
            ExampleGroup(title: "Button / Quiet") {
                stateRow(family: "button-quiet") { state in
                    CampusButton(
                        title: "Continue",
                        systemImage: nil,
                        style: .quiet,
                        isLoading: state == "loading"
                    ) {}
                    .disabled(state == "disabled")
                }
            }
            ExampleGroup(title: "Button / Destructive") {
                stateRow(family: "button-destructive") { state in
                    CampusButton(
                        title: "Delete session",
                        systemImage: nil,
                        role: .destructive,
                        style: .secondary,
                        isLoading: state == "loading"
                    ) {}
                    .disabled(state == "disabled")
                }
            }
            ExampleGroup(title: "Button / Sizes") {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(["small", "medium", "large"], id: \.self) { size in
                        HStack(spacing: 12) {
                            CampusButton(
                                title: "Continue",
                                systemImage: nil,
                                style: .primary,
                                size: size == "small" ? .small : size == "large" ? .large : .medium
                            ) {}
                            CampusButton(
                                title: "Continue",
                                systemImage: nil,
                                style: .secondary,
                                size: size == "small" ? .small : size == "large" ? .large : .medium
                            ) {}
                            Spacer()
                        }
                        .accessibilityElement(children: .contain)
                        .accessibilityIdentifier("catalog-button-sizes-\(size)")
                    }
                }
            }
        }
    }

    /// One row per interaction state so tests can address them by name.
    @ViewBuilder
    private func stateRow(family: String, @ViewBuilder content: @escaping (String) -> some View) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(["default", "loading", "disabled"], id: \.self) { state in
                HStack {
                    content(state)
                    Spacer()
                }
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-\(family)-\(state)")
            }
        }
    }
}

// MARK: - Inputs

private struct InputExamples: View {
    @State private var emptyText = ""
    @State private var filledText = "~/projects/conductor"
    @State private var errorText = "~/missing/path"
    @State private var disabledText = "read only value"
    @State private var longText = ""
    @State private var revealsSecureText = false
    @State private var secureText = "archerclaw"

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ExampleGroup(title: "Field / Empty") {
                CampusTextField(
                    title: "Working directory",
                    text: $emptyText,
                    prompt: "e.g. ~/projects/app"
                )
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-empty")
            }
            ExampleGroup(title: "Field / Filled") {
                CampusTextField(
                    title: "Working directory",
                    text: $filledText,
                    prompt: "e.g. ~/projects/app"
                )
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-filled")
            }
            ExampleGroup(title: "Field / Error") {
                CampusTextField(
                    title: "Working directory",
                    text: $errorText,
                    prompt: "e.g. ~/projects/app",
                    errorMessage: "Path does not exist"
                )
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-error")
            }
            ExampleGroup(title: "Field / Disabled") {
                CampusTextField(
                    title: "Working directory",
                    text: $disabledText,
                    prompt: "e.g. ~/projects/app"
                )
                .disabled(true)
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-disabled")
            }
            ExampleGroup(title: "Search") {
                SearchExamples()
            }
            ExampleGroup(title: "Field / Secure") {
                CampusTextField(
                    title: "Password",
                    text: $secureText,
                    prompt: "Enter password",
                    isSecure: true,
                    revealsSecureText: $revealsSecureText
                )
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-secure")
            }
            ExampleGroup(title: "Field / Long placeholder") {
                CampusTextField(
                    title: "Long Chinese placeholder",
                    text: $longText,
                    prompt: "请输入会话的工作目录路径，较长的说明文字必须保留在输入框的内容区域内"
                )
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-long-chinese")
                CampusTextField(
                    title: "Long English placeholder",
                    text: $longText,
                    prompt: "Type the working directory of the session; long placeholder text must stay inside the field"
                )
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-long-english")
                CampusTextField(
                    title: "Continuous characters",
                    text: $longText,
                    prompt: String(repeating: "a", count: 128)
                )
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("catalog-field-128-chars")
            }
            ExampleGroup(title: "Toggle") {
                ToggleExamples()
            }
            ExampleGroup(title: "Select") {
                SelectExamples()
            }
            ExampleGroup(title: "Slash input") {
                SlashFieldExamples()
            }
        }
    }
}

// MARK: - Search examples

private struct SearchExamples: View {
    @State private var query = ""

    private let sessions = [
        "Fix composer focus loss",
        "Settings navigation tests",
        "Stop confirmation tools",
        "Queue edit composer state",
    ]

    var body: some View {
        CampusSearchField(
            placeholder: "Search sessions",
            text: $query,
            suggestions: sessions
        )
    }
}

// MARK: - Content examples

private struct ContentExamples: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            ExampleGroup(title: "Attachment / Image") {
                CampusAttachmentImage(
                    fileName: "migration-check.png",
                    fileMeta: "PNG image · 186 KB",
                    variant: .image(Image("DesignLogoSilver60"))
                )
                .accessibilityIdentifier("catalog-attachment-image")
            }
            ExampleGroup(title: "Attachment / Text file") {
                CampusAttachmentImage(
                    fileName: "spec.txt",
                    fileMeta: "TXT · 4 KB",
                    variant: .textFile(firstLine: "Component catalog spec")
                )
                .accessibilityIdentifier("catalog-attachment-text")
            }
            ExampleGroup(title: "Attachment / Binary") {
                CampusAttachmentImage(
                    fileName: "ledger.bin",
                    fileMeta: "BIN · 12 KB",
                    variant: .binary
                )
                .accessibilityIdentifier("catalog-attachment-binary")
            }
            ExampleGroup(title: "Attachment / Loading and failure") {
                CampusAttachmentImage(
                    fileName: "migration-check.png",
                    fileMeta: "PNG image · 186 KB",
                    variant: .image(Image("DesignLogoSilver60")),
                    isLoading: true
                )
                .accessibilityIdentifier("catalog-attachment-loading")
                CampusAttachmentImage(
                    fileName: "migration-check.png",
                    fileMeta: "PNG image · 186 KB",
                    variant: .image(Image("DesignLogoSilver60")),
                    hasFailed: true
                )
                .accessibilityIdentifier("catalog-attachment-failed")
            }
        }
    }
}

// MARK: - Toggle examples

private struct ToggleExamples: View {
    @State private var leadingOn = true
    @State private var trailingOn = false
    @State private var plainOn = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                CampusToggle(
                    isOn: $leadingOn,
                    labelSide: .leading,
                    label: "Enabled"
                )
                Spacer()
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("catalog-toggle-leading")

            HStack {
                CampusToggle(
                    isOn: $trailingOn,
                    labelSide: .trailing,
                    label: "Sync extensions"
                )
                Spacer()
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("catalog-toggle-trailing")

            HStack {
                // Identifier sits on the switch itself so tests can read the
                // exposed On/Off accessibility value directly.
                CampusToggle(isOn: $plainOn)
                    .accessibilityIdentifier("catalog-toggle-plain")
                Spacer()
            }

            HStack {
                CampusToggle(isOn: .constant(true))
                    .opacity(CampusControlMetrics.disabledOpacity)
                    .disabled(true)
                Spacer()
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("catalog-toggle-disabled")
        }
    }
}

// MARK: - Select examples

private struct SelectExamples: View {
    private struct Model: Identifiable, Hashable {
        let id: String
        static let all: [Model] = [
            Model(id: "gpt-5.2-sol"),
            Model(id: "claude-opus-4.6"),
            Model(id: "glm-5.3"),
            Model(id: "kimi-k2.5"),
        ]
    }

    @State private var model = Model.all[0]
    @State private var brokenModel = Model.all[1]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            CampusSelect(
                title: "Model",
                options: Model.all,
                optionTitle: { $0.id },
                selection: $model
            )
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("catalog-select-model")

            CampusSelect(
                title: "Fallback model",
                options: Model.all,
                optionTitle: { $0.id },
                selection: $brokenModel,
                hasError: true
            )
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("catalog-select-error")
        }
    }
}

// MARK: - Slash input examples

/// Standalone slash-menu demo: the panel appears while the text ends in a
/// `/query` token; picking rewrites the token to `/name `. The production
/// composer binds the same panel to `ComposerModel.visibleSkillItems`.
private struct SlashFieldExamples: View {
    private static let skills: [CampusSkillMenuItem] = [
        CampusSkillMenuItem(name: "zcode", description: "coding", source: "default"),
        CampusSkillMenuItem(name: "how-to-coding", description: "dev workflow guide", source: "default"),
        CampusSkillMenuItem(name: "how-to-review-plan", description: "plan review guide", source: "default"),
        CampusSkillMenuItem(name: "glab-cli", description: "GitLab operations", source: "default"),
        CampusSkillMenuItem(name: "jargon-blocklist", description: "wording check", source: "default"),
    ]

    @State private var text = ""

    /// The trailing `/query` token, mirroring the shared trigger rule.
    private var slashQuery: String? {
        guard let range = text.range(of: #"/[^/\s]*$"#, options: .regularExpression) else {
            return nil
        }
        return String(String(text[range]).dropFirst())
    }

    private var visibleItems: [CampusSkillMenuItem] {
        let lowered = (slashQuery ?? "").lowercased()
        return Self.skills.filter {
            lowered.isEmpty
                || $0.name.lowercased().contains(lowered)
                || $0.description.lowercased().contains(lowered)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if slashQuery != nil, !visibleItems.isEmpty {
                CampusSkillMenuPanel(items: visibleItems) { item in
                    if let range = text.range(
                        of: #"/[^/\s]*$"#,
                        options: .regularExpression
                    ) {
                        // Same insertion contract as the composer model:
                        // the token becomes `/name ` with a trailing space.
                        text = text.replacingCharacters(
                            in: range,
                            with: "/" + item.name + " "
                        )
                    }
                }
            }

            CampusTextField(
                title: "Message",
                text: $text,
                prompt: "Type / to pick a skill"
            )
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("catalog-slash-field")
        }
    }
}
