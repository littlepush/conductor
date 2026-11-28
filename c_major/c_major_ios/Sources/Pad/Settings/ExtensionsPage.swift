import SwiftUI

/// The Extensions section (settings/17 of the 2026-11 boards): the hub with
/// four rows — sync, AGENTS.md, MCP servers, skills — each opening its
/// management sub-page in place of the hub.
struct ExtensionsPage: View {
    private enum HubIcon {
        case sync
        case agents
        case mcpServers
        case skills

        var assetName: String {
            switch self {
            case .sync: "SettingsExtensionsSyncIcon"
            case .agents: "SettingsExtensionsAgentsIcon"
            case .mcpServers: "SettingsExtensionsMCPServersIcon"
            case .skills: "SettingsExtensionsSkillsIcon"
            }
        }
    }

    private enum HubLayout {
        static let rowSpacing: CGFloat = 56
        static let groupSpacing: CGFloat = 56
        static let maximumWidth: CGFloat = 858
        static let actionWidth: CGFloat = 142
    }

    @ObservedObject var manager: ConnectionManager
    @Binding var detailTitle: String?
    @Binding var agentsDrafts: [String: String]
    @StateObject private var model: ExtensionsModel

    /// The expanded sub-page; nil shows the hub.
    enum Area: Equatable {
        case sync
        case agentsMD
        case mcp
        case skills

        var title: String {
            switch self {
            case .sync: return "Sync extensions"
            case .agentsMD: return "AGENTS.md"
            case .mcp: return "MCP servers"
            case .skills: return "Skills"
            }
        }
    }

    @State private var area: Area?

    init(
        manager: ConnectionManager,
        detailTitle: Binding<String?>,
        agentsDrafts: Binding<[String: String]>
    ) {
        self.manager = manager
        _detailTitle = detailTitle
        _agentsDrafts = agentsDrafts
        _model = StateObject(wrappedValue: ExtensionsModel(manager: manager))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            if manager.activeServer == nil {
                Text("Connect a server to manage its extensions.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
                    .padding(.top, 8)
            } else if let area {
                subPage(area)
            } else {
                hub
            }
            if let failureText = model.failureText {
                GlassErrorBanner(title: failureText)
            }
        }
        .task(id: manager.activeServer?.id) {
            await model.reload()
        }
        .onChange(of: area, initial: true) { _, newArea in
            detailTitle = newArea?.title
        }
    }

    @Environment(\.skinPalette) private var palette

    // MARK: Hub (settings/17)

    private var hub: some View {
        VStack(alignment: .leading, spacing: HubLayout.groupSpacing) {
            VStack(alignment: .leading, spacing: HubLayout.rowSpacing) {
                hubRow(
                    icon: .sync,
                    title: "Sync",
                    subtitle: "Publish extension changes to the configured providers.",
                    action: .button(
                        title: model.syncBusy ? "Syncing…" : "Sync now",
                        surface: .accented
                    ) {
                        Task { await model.triggerSync() }
                    },
                    onTap: { area = .sync }
                )
                hubRow(
                    icon: .agents,
                    title: "AGENTS.md",
                    subtitle: "Global instructions and provider-specific sections.",
                    action: .button(title: "Edit", surface: .filled) {
                        area = .agentsMD
                    },
                    onTap: { area = .agentsMD }
                )
            }
            VStack(alignment: .leading, spacing: HubLayout.rowSpacing) {
                hubRow(
                    icon: .mcpServers,
                    title: "MCP servers",
                    subtitle: "Shared server definitions and provider overrides.",
                    action: .button(title: "Manage", surface: .filled) {
                        area = .mcp
                    },
                    onTap: { area = .mcp }
                )
                hubRow(
                    icon: .skills,
                    title: "Skills",
                    subtitle: "Single-file skills and their SKILL.md content.",
                    action: .button(title: "Manage", surface: .filled) {
                        area = .skills
                    },
                    onTap: { area = .skills }
                )
            }
        }
        .frame(maxWidth: HubLayout.maximumWidth, alignment: .leading)
    }

    private enum HubAction {
        case button(
            title: String,
            surface: CampusButton.SecondarySurface,
            action: () -> Void
        )
    }

    private func hubRow(
        icon: HubIcon,
        title: String,
        subtitle: String,
        action: HubAction,
        onTap: @escaping () -> Void
    ) -> some View {
        CampusActionRow(
            title: title,
            detail: subtitle,
            leadingAssetName: icon.assetName,
            titleColor: palette.color(.choiceText),
            detailColor: palette.color(.messageOptionsSecondaryText),
            onActivate: onTap
        ) {
            switch action {
            case .button(let title, let surface, let buttonAction):
                CampusButton(
                    title: title,
                    systemImage: nil,
                    style: .secondary,
                    roundedCornerStyle: .circular,
                    secondarySurface: surface,
                    fillsWidth: true,
                    labelStyle: .settingsAction,
                    action: buttonAction
                )
                .frame(minWidth: HubLayout.actionWidth)
                .disabled(model.syncBusy && title == "Syncing…")
            }
        }
        .padding(.vertical, 16)
    }

    // MARK: Sub-pages

    @ViewBuilder
    private func subPage(_ area: Area) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                GlassIconButton(systemImage: "chevron.left", accessibilityLabel: "Back to Extensions") {
                    self.area = nil
                }
            }
            switch area {
            case .sync:
                SyncStatusBlock(model: model)
            case .agentsMD:
                AgentsMDBlock(model: model, drafts: $agentsDrafts)
            case .mcp:
                MCPBlock(model: model)
            case .skills:
                SkillsBlock(model: model)
            }
        }
        .padding(.top, 8)
    }
}

// MARK: - Sync

private struct SyncStatusBlock: View {
    @Environment(\.skinPalette) private var palette

    @ObservedObject var model: ExtensionsModel

    var body: some View {
        VStack(alignment: .leading, spacing: 24) {
            VStack(alignment: .leading, spacing: 6) {
                GlassSectionHeader(title: "Last run")
                Text(lastRunTime)
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
                if let status = model.sync?.lastRun?.status {
                    statusBadge(status)
                }
            }
            if let sync = model.sync {
                if sync.running {
                    HStack(spacing: 10) {
                        ProgressView().controlSize(.small)
                        Text("Synchronizing configured providers…")
                            .font(.system(size: 13))
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
                let providers = SettingsSyncPresentation.providers(in: sync.lastRun)
                if providers.isEmpty {
                    Text(sync.lastRun == nil
                            ? "No sync has run on this server."
                            : "This run did not report provider results.")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                } else {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(providers) { provider in
                            HStack(spacing: 12) {
                                DesignIcon("DesignSymbolGearshape", size: 14)
                                    .foregroundStyle(palette.color(.textSecondary))
                                    .frame(width: 20)
                                Text(provider.name)
                                    .font(.system(size: 14, weight: .semibold, design: .monospaced))
                                    .foregroundStyle(palette.color(.textPrimary))
                                    .fixedSize(horizontal: false, vertical: true)
                                    .layoutPriority(1)
                                Spacer(minLength: 12)
                                Text(provider.detail)
                                    .font(.system(size: 13))
                                    .foregroundStyle(palette.color(provider.succeeded ? .ok : .warn))
                                    .fixedSize(horizontal: true, vertical: false)
                            }
                            .frame(minHeight: 52)
                            if provider.id != providers.last?.id {
                                Rectangle()
                                    .fill(palette.color(.borderSubtle))
                                    .frame(height: 1)
                            }
                        }
                    }
                }
            } else {
                Text(model.isLoading ? "Loading sync status…" : "Sync status is unavailable.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
            GlassPillButton(
                title: model.syncBusy ? "Syncing…" : "Sync again",
                systemImage: "arrow.triangle.2.circlepath",
                style: .primary,
                isLoading: model.syncBusy
            ) {
                Task { await model.triggerSync() }
            }
            .frame(width: 150)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var lastRunTime: String {
        guard let startedAt = model.sync?.lastRun?.startedAt else { return "Never" }
        return short(startedAt)
    }

    private func statusBadge(_ status: String) -> some View {
        Text(status)
            .font(.caption2.weight(.semibold))
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(badgeColor(status).opacity(0.15), in: RoundedRectangle(cornerRadius: 5))
            .foregroundStyle(badgeColor(status))
    }

    private func badgeColor(_ status: String) -> Color {
        switch status.lowercased() {
        case "success", "completed": return palette.color(.ok)
        case "partial": return palette.color(.warn)
        case "failed": return palette.color(.err)
        default: return palette.color(.textSecondary)
        }
    }

    private func short(_ iso: String?) -> String {
        guard let iso else { return "—" }
        if SettingsVisualFixture.isEnabled {
            return iso
        }
        return String(iso.prefix(16)).replacingOccurrences(of: "T", with: " ")
    }
}

/// Read-only presentation of the open sync result envelope. Podium owns the
/// result shape; Settings only extracts provider names, their `ok` flag and
/// the first failed target detail for display.
struct SettingsSyncProvider: Equatable, Identifiable {
    let name: String
    let succeeded: Bool
    let detail: String

    var id: String { name }
}

enum SettingsSyncPresentation {
    static func providers(in run: SyncStatusResponse.Run?) -> [SettingsSyncProvider] {
        guard let values = run?.result?.objectValue?["providers"]?.arrayValue else {
            return []
        }
        return values.compactMap { value in
            guard let object = value.objectValue,
                  let name = object["provider"]?.stringValue else {
                return nil
            }
            let succeeded: Bool
            if case .bool(let ok)? = object["ok"] {
                succeeded = ok
            } else {
                succeeded = false
            }
            return SettingsSyncProvider(
                name: name,
                succeeded: succeeded,
                detail: succeeded ? "Synchronized" : failureDetail(in: object)
            )
        }
    }

    private static func failureDetail(in provider: [String: JSONValue]) -> String {
        let targets = provider["targets"]?.arrayValue ?? []
        for target in targets {
            guard let object = target.objectValue,
                  object["action"]?.stringValue == "failed" else {
                continue
            }
            if let detail = object["detail"]?.stringValue, !detail.isEmpty {
                return detail
            }
        }
        return "Provider unavailable"
    }
}

// MARK: - AGENTS.md

private struct AgentsMDBlock: View {
    @Environment(\.skinPalette) private var palette

    @ObservedObject var model: ExtensionsModel
    /// "global" or a provider name; `nil` means global internally.
    @State private var selectedTab: String = "global"
    @State private var text = ""
    @State private var loadedTab: String?
    @Binding var drafts: [String: String]
    @State private var saveFailed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("AGENTS.MD")
                .font(.system(size: 9.5, weight: .bold))
                .kerning(1.2)
                .foregroundStyle(palette.color(.textSecondary))
            if let agentsMD = model.agentsMD {
                Picker("Section", selection: $selectedTab) {
                    Text("global").tag("global")
                    ForEach(agentsMD.providers.keys.sorted(), id: \.self) { provider in
                        Text(provider).tag(provider)
                    }
                }
                .pickerStyle(.segmented)
                .frame(width: 420, alignment: .leading)
                TextEditor(text: $text)
                    .font(.system(.footnote, design: .monospaced))
                    .frame(minHeight: 180)
                    .scrollContentBackground(.hidden)
                    .padding(8)
                    .background(palette.color(.bgInset), in: RoundedRectangle(cornerRadius: 8))
                HStack {
                    CampusButton(
                        title: "Save section",
                        systemImage: "square.and.arrow.down",
                        style: .primary
                    ) {
                        Task { await save() }
                    }
                    if selectedTab != "global" {
                        Button(role: .destructive) {
                            Task { await deleteSection() }
                        } label: {
                            Text("Delete section")
                                .font(.footnote)
                        }
                    }
                    if saveFailed {
                        Text("Saving failed — the text stays as typed.")
                            .font(.caption)
                            .foregroundStyle(palette.color(.err))
                    }
                }
            } else {
                Text(model.isLoading ? "Loading…" : "No AGENTS.md sections on this server yet.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(palette.color(.bgPanel), in: RoundedRectangle(cornerRadius: 10))
        .onChange(of: selectedTab) { _, newTab in
            loadTab(newTab)
        }
        .onChange(of: text) { _, _ in
            if let loadedTab {
                persistDraft(for: loadedTab)
            }
        }
        .onChange(of: model.agentsMD) { _, _ in
            if loadedTab == nil {
                loadTab(selectedTab)
            }
        }
        .onAppear {
            loadTab(selectedTab)
        }
        .onDisappear {
            if let loadedTab {
                persistDraft(for: loadedTab)
            }
        }
    }

    /// Every section has its own draft. Switching tabs keeps text that has
    /// not been saved, so returning to that provider never replaces input
    /// with the last server response.
    private func loadTab(_ tab: String) {
        saveFailed = false
        if let loadedTab {
            persistDraft(for: loadedTab)
        }
        if let agentsMD = model.agentsMD {
            let nextText: String
            if let draft = drafts[tab] {
                nextText = draft
            } else if tab == "global" {
                nextText = agentsMD.global.content
            } else {
                nextText = agentsMD.providers[tab]?.content ?? ""
            }
            loadedTab = tab
            text = nextText
        }
    }

    private func save() async {
        let key = selectedTab == "global" ? nil : selectedTab
        let ok = await model.writeAgentsMD(sectionKey: key, content: text)
        saveFailed = !ok
        if ok {
            drafts[selectedTab] = nil
        }
    }

    private func persistDraft(for tab: String) {
        let savedContent: String
        if tab == "global" {
            savedContent = model.agentsMD?.global.content ?? ""
        } else {
            savedContent = model.agentsMD?.providers[tab]?.content ?? ""
        }
        drafts[tab] = text == savedContent ? nil : text
    }

    private func deleteSection() async {
        let ok = await model.deleteProviderSection(provider: selectedTab)
        if ok {
            drafts[selectedTab] = nil
            selectedTab = "global"
        }
    }
}

// MARK: - MCP servers

private struct MCPBlock: View {
    @Environment(\.skinPalette) private var palette

    @ObservedObject var model: ExtensionsModel
    @State private var showingEditor: MCPEditorMode?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                GlassSectionHeader(title: "MCP servers")
                Spacer()
                CampusButton(
                    title: "Add server",
                    systemImage: "plus",
                    style: .primary
                ) {
                    showingEditor = .create
                }
                .frame(width: 150)
            }
            if model.mcpServers.isEmpty {
                Text("No MCP servers. Add one to attach MCP tools to the providers.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                ForEach(model.mcpServers) { server in
                    mcpRow(server)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(palette.color(.bgPanel), in: RoundedRectangle(cornerRadius: 10))
        .sheet(item: $showingEditor) { mode in
            MCPEditorSheet(model: model, mode: mode)
        }
    }

    private func mcpRow(_ server: MCPServer) -> some View {
        HStack(spacing: 10) {
            Toggle("", isOn: Binding(
                get: { server.enabled },
                set: { enabled in
                    Task {
                        _ = await model.updateMCPServer(
                            id: server.id, name: nil, base: nil,
                            clearBase: false, overrides: nil, enabled: enabled
                        )
                    }
                }
            ))
            .labelsHidden()
            .accessibilityLabel("Enable \(server.name)")
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(server.name)
                        .font(.subheadline.weight(.medium))
                        .fixedSize(horizontal: false, vertical: true)
                    if let base = server.base {
                        Text(base.kind.rawValue)
                            .font(.caption2.weight(.semibold))
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(palette.color(.bgElevated), in: RoundedRectangle(cornerRadius: 4))
                    }
                    ForEach(server.overrides.keys.sorted(), id: \.self) { provider in
                        Text(provider)
                            .font(.caption2)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(palette.color(.bgInset), in: RoundedRectangle(cornerRadius: 4))
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
                Text(server.base?.summary ?? server.overrides.values.first?.summary ?? "")
                    .font(.caption2.monospaced())
                    .foregroundStyle(palette.color(.textSecondary))
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Spacer()
            Button {
                showingEditor = .edit(server)
            } label: {
                DesignIcon("DesignSymbolPencil", size: 14)
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Edit \(server.name)")
            Button(role: .destructive) {
                Task { await model.deleteMCPServer(id: server.id) }
            } label: {
                Text("Delete")
                    .font(.system(size: 12, weight: .medium))
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Delete \(server.name)")
        }
        .padding(.vertical, 4)
    }
}

/// The sheet mode for the MCP editor.
enum MCPEditorMode: Identifiable {
    case create
    case edit(MCPServer)

    var id: String {
        switch self {
        case .create: return "create"
        case .edit(let server): return server.id
        }
    }
}

/// One editable MCP value: the http or stdio shape (api.md §18). Fields the
/// shape forbids are hidden, so an http entry can never carry a command.
struct MCPValueForm: View {
    @Environment(\.skinPalette) private var palette

    @Binding var value: MCPEntryValue

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Picker("Type", selection: Binding(
                get: { value.kind },
                set: { newKind in
                    value = newKind == .http
                        ? MCPEntryValue(kind: .http, url: value.url ?? "")
                        : MCPEntryValue(kind: .stdio, command: value.command ?? [])
                }
            )) {
                Text("http").tag(MCPEntryValue.Kind.http)
                Text("stdio").tag(MCPEntryValue.Kind.stdio)
            }
            .pickerStyle(.segmented)
            .frame(width: 200)
            switch value.kind {
            case .http:
                TextField("URL", text: Binding(
                    get: { value.url ?? "" },
                    set: { value.url = $0 }
                ))
                .textFieldStyle(.roundedBorder)
                .font(.system(.footnote, design: .monospaced))
                keyValueEditor(
                    "Headers",
                    values: Binding(
                        get: { value.headers ?? [:] },
                        set: { value.headers = $0.isEmpty ? nil : $0 }
                    )
                )
            case .stdio:
                TextField("Command (space-separated)", text: Binding(
                    get: { (value.command ?? []).joined(separator: " ") },
                    set: { value.command = $0.split(separator: " ").map(String.init) }
                ))
                .textFieldStyle(.roundedBorder)
                .font(.system(.footnote, design: .monospaced))
                keyValueEditor(
                    "Env",
                    values: Binding(
                        get: { value.env ?? [:] },
                        set: { value.env = $0.isEmpty ? nil : $0 }
                    )
                )
            }
        }
    }

    private func keyValueEditor(_ title: String, values: Binding<[String: String]>) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.caption.weight(.semibold))
            ForEach(Array(values.wrappedValue.keys.sorted()), id: \.self) { key in
                HStack {
                    Text(key).font(.caption.monospaced())
                    TextField("value", text: Binding(
                        get: { values.wrappedValue[key] ?? "" },
                        set: { values.wrappedValue[key] = $0 }
                    ))
                    .textFieldStyle(.roundedBorder)
                    .font(.caption.monospaced())
                    Button(role: .destructive) {
                        values.wrappedValue.removeValue(forKey: key)
                    } label: {
                        Text("Remove")
                            .font(.system(size: 12, weight: .medium))
                    }
                    .buttonStyle(.borderless)
                }
            }
            AddKeyRow(values: values)
        }
    }
}

/// One "type a key, press Add" row for the header/env maps.
private struct AddKeyRow: View {
    @Environment(\.skinPalette) private var palette

    let values: Binding<[String: String]>
    @State private var typedKey = ""

    var body: some View {
        HStack {
            TextField("new key", text: $typedKey)
                .textFieldStyle(.roundedBorder)
                .font(.caption.monospaced())
                .frame(width: 140)
            Button("Add") {
                let key = typedKey.trimmingCharacters(in: .whitespaces)
                guard !key.isEmpty else { return }
                values.wrappedValue[key] = values.wrappedValue[key] ?? ""
                typedKey = ""
            }
            .buttonStyle(.borderless)
            .disabled(typedKey.trimmingCharacters(in: .whitespaces).isEmpty)
        }
    }
}

/// Create or edit one MCP server: name, the shared base value and the
/// per-provider overrides.
struct MCPEditorSheet: View {
    @Environment(\.skinPalette) private var palette

    @ObservedObject var model: ExtensionsModel
    let mode: MCPEditorMode
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var base: MCPEntryValue?
    @State private var overrides: [String: MCPEntryValue] = [:]
    @State private var baseEnabled = false
    @State private var failureText: String?
    @State private var initialName = ""
    @State private var initialBase: MCPEntryValue?
    @State private var initialOverrides: [String: MCPEntryValue] = [:]
    @State private var initialBaseEnabled = false
    @State private var hasLoaded = false
    @State private var confirmingDiscard = false

    private var existing: MCPServer? {
        if case .edit(let server) = mode {
            return server
        }
        return nil
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Name") {
                    TextField("Server name", text: $name)
                }
                Section("Shared value (base)") {
                    Toggle("Configure a shared base value", isOn: $baseEnabled)
                    if baseEnabled {
                        MCPValueForm(value: Binding(
                            get: { base ?? MCPEntryValue(kind: .http, url: "") },
                            set: { base = $0 }
                        ))
                    }
                }
                Section("Provider overrides") {
                    Text("Each override replaces the value for one provider (opencode, kimi, zcode). The value must use the same type as the base.")
                        .font(.caption)
                        .foregroundStyle(palette.color(.textSecondary))
                    ForEach(["opencode", "kimi", "zcode"], id: \.self) { provider in
                        DisclosureGroup {
                            MCPValueForm(value: Binding(
                                get: { overrides[provider] ?? MCPEntryValue(kind: base?.kind ?? .http, url: "") },
                                set: { overrides[provider] = $0 }
                            ))
                        } label: {
                            Text(provider)
                                .font(.subheadline)
                        }
                    }
                }
                if let failureText {
                    Section {
                        Text(failureText)
                            .font(.footnote)
                            .foregroundStyle(palette.color(.err))
                    }
                }
            }
            .navigationTitle(existing?.name ?? "New MCP server")
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { requestClose() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        Task { await save() }
                    }
                }
            }
            .interactiveDismissDisabled(isDirty)
            .confirmationDialog(
                "Discard changes to this MCP server?",
                isPresented: $confirmingDiscard,
                titleVisibility: .visible
            ) {
                Button("Discard changes", role: .destructive) { dismiss() }
                Button("Keep editing", role: .cancel) {}
            } message: {
                Text("Closing now loses the changes that have not been saved.")
            }
            .onAppear {
                guard !hasLoaded else { return }
                if let existing {
                    name = existing.name
                    base = existing.base
                    baseEnabled = existing.base != nil
                    overrides = existing.overrides
                }
                initialName = name
                initialBase = base
                initialOverrides = overrides
                initialBaseEnabled = baseEnabled
                hasLoaded = true
            }
        }
    }

    private var isDirty: Bool {
        hasLoaded
            && (name != initialName
                || base != initialBase
                || overrides != initialOverrides
                || baseEnabled != initialBaseEnabled)
    }

    private func requestClose() {
        if isDirty {
            confirmingDiscard = true
        } else {
            dismiss()
        }
    }

    private func save() async {
        let ok: Bool
        if let existing {
            // The editor owns every field at once, so the update always
            // replaces the whole overrides map — including with an empty
            // map when every override was removed. Omitting the key would
            // keep the server's old overrides instead (api.md §18).
            ok = await model.updateMCPServer(
                id: existing.id,
                name: name.isEmpty ? nil : name,
                base: baseEnabled ? (base ?? MCPEntryValue(kind: .http, url: "")) : nil,
                clearBase: !baseEnabled && existing.base != nil,
                overrides: overrides,
                replaceOverrides: true,
                enabled: nil
            )
        } else {
            ok = await model.createMCPServer(
                name: name,
                base: baseEnabled ? base : nil,
                overrides: overrides
            )
        }
        if ok {
            dismiss()
        } else {
            failureText = model.failureText ?? "Saving the MCP server failed."
        }
    }
}

// MARK: - Skills

private struct SkillsBlock: View {
    @Environment(\.skinPalette) private var palette

    @ObservedObject var model: ExtensionsModel
    @State private var showingCreate = false
    @State private var editingSkill: SkillSummary?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                GlassSectionHeader(title: "Skills")
                Spacer()
                CampusButton(
                    title: "Create skill",
                    systemImage: "plus",
                    style: .primary
                ) {
                    showingCreate = true
                }
                .frame(width: 160)
            }
            if model.skills.isEmpty {
                Text("No skills yet. Create a single-file skill to start.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                ForEach(model.skills) { skill in
                    skillRow(skill)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(palette.color(.bgPanel), in: RoundedRectangle(cornerRadius: 10))
        .sheet(isPresented: $showingCreate) {
            SkillCreateSheet(model: model)
        }
        .sheet(item: $editingSkill) { skill in
            SkillEditorSheet(model: model, skill: skill)
        }
    }

    private func skillRow(_ skill: SkillSummary) -> some View {
        HStack(spacing: 10) {
            DesignIcon("DesignSymbolSquareStack3dUp", size: 15)
                .foregroundStyle(palette.color(.textSecondary))
            VStack(alignment: .leading, spacing: 2) {
                Text(skill.name)
                    .font(.subheadline.weight(.medium))
                    .fixedSize(horizontal: false, vertical: true)
                if !skill.description.isEmpty {
                    Text(skill.description)
                        .font(.caption)
                        .foregroundStyle(palette.color(.textSecondary))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Spacer()
            Text("\(skill.fileCount) file\(skill.fileCount == 1 ? "" : "s")")
                .font(.caption2)
                .foregroundStyle(palette.color(.textSecondary))
                .fixedSize(horizontal: true, vertical: false)
            Button {
                editingSkill = skill
            } label: {
                DesignIcon("DesignSymbolPencil", size: 14)
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Edit \(skill.name)")
            Button(role: .destructive) {
                Task { await model.deleteSkill(skillID: skill.id) }
            } label: {
                Text("Delete")
                    .font(.system(size: 12, weight: .medium))
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Delete \(skill.name)")
        }
        .padding(.vertical, 4)
    }
}

/// New single-file skill: name plus SKILL.md content.
private struct SkillCreateSheet: View {
    @Environment(\.skinPalette) private var palette

    @ObservedObject var model: ExtensionsModel
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var content = "# skill-name\n\nDescribe what the skill does.\n"
    @State private var failureText: String?
    @State private var confirmingDiscard = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Name") {
                    TextField("Skill name", text: $name)
                }
                Section("SKILL.md") {
                    TextEditor(text: $content)
                        .font(.system(.footnote, design: .monospaced))
                        .frame(minHeight: 220)
                }
                if let failureText {
                    Section {
                        Text(failureText)
                            .font(.footnote)
                            .foregroundStyle(palette.color(.err))
                    }
                }
            }
            .navigationTitle("New skill")
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { requestClose() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Create") {
                        Task { await create() }
                    }
                    .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        }
        .interactiveDismissDisabled(isDirty)
        .confirmationDialog(
            "Discard this new skill?",
            isPresented: $confirmingDiscard,
            titleVisibility: .visible
        ) {
            Button("Discard changes", role: .destructive) { dismiss() }
            Button("Keep editing", role: .cancel) {}
        } message: {
            Text("Closing now loses the name and SKILL.md content that have not been saved.")
        }
    }

    private var isDirty: Bool {
        !name.isEmpty || content != "# skill-name\n\nDescribe what the skill does.\n"
    }

    private func requestClose() {
        if isDirty {
            confirmingDiscard = true
        } else {
            dismiss()
        }
    }

    private func create() async {
        let ok = await model.createSkill(name: name, content: content)
        if ok {
            dismiss()
        } else {
            // The typed name and content stay in the fields.
            failureText = model.failureText ?? "Creating the skill failed."
        }
    }
}

/// Edit a skill's SKILL.md.
private struct SkillEditorSheet: View {
    @Environment(\.skinPalette) private var palette

    @ObservedObject var model: ExtensionsModel
    let skill: SkillSummary
    @Environment(\.dismiss) private var dismiss

    @State private var content = ""
    @State private var initialContent = ""
    @State private var loaded = false
    @State private var failureText: String?
    @State private var confirmingDiscard = false

    var body: some View {
        NavigationStack {
            Form {
                Section("SKILL.md") {
                    if loaded {
                        TextEditor(text: $content)
                            .font(.system(.footnote, design: .monospaced))
                            .frame(minHeight: 260)
                    } else {
                        ProgressView().frame(maxWidth: .infinity, minHeight: 80)
                    }
                }
                if let failureText {
                    Section {
                        Text(failureText)
                            .font(.footnote)
                            .foregroundStyle(palette.color(.err))
                    }
                }
            }
            .navigationTitle(skill.name)
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { requestClose() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        Task { await save() }
                    }
                    .disabled(!loaded)
                }
            }
            .task {
                if let text = await model.skillMD(skillID: skill.id) {
                    content = text
                    initialContent = text
                    loaded = true
                } else {
                    failureText = model.failureText ?? "Reading SKILL.md failed."
                }
            }
        }
        .interactiveDismissDisabled(isDirty)
        .confirmationDialog(
            "Discard changes to this skill?",
            isPresented: $confirmingDiscard,
            titleVisibility: .visible
        ) {
            Button("Discard changes", role: .destructive) { dismiss() }
            Button("Keep editing", role: .cancel) {}
        } message: {
            Text("Closing now loses the SKILL.md changes that have not been saved.")
        }
    }

    private var isDirty: Bool {
        loaded && content != initialContent
    }

    private func requestClose() {
        if isDirty {
            confirmingDiscard = true
        } else {
            dismiss()
        }
    }

    private func save() async {
        let ok = await model.writeSkillMD(skillID: skill.id, content: content)
        if ok {
            dismiss()
        } else {
            failureText = model.failureText ?? "Saving SKILL.md failed."
        }
    }
}
