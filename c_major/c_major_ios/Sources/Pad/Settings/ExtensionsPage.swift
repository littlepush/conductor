import SwiftUI

/// The Extensions section (web S3.7), four blocks top-down: sync status
/// with SYNC NOW, the AGENTS.md sections (global + per provider), the MCP
/// servers, and the skills.
struct ExtensionsPage: View {
    @ObservedObject var manager: ConnectionManager
    @StateObject private var model: ExtensionsModel

    init(manager: ConnectionManager) {
        self.manager = manager
        _model = StateObject(wrappedValue: ExtensionsModel(manager: manager))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            Text("EXTENSIONS")
                .font(.system(size: 15, weight: .bold))
                .kerning(2)
            if manager.activeServer == nil {
                Text("Connect a server to manage its extensions.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                SyncStatusBlock(model: model)
                AgentsMDBlock(model: model)
                MCPBlock(model: model)
                SkillsBlock(model: model)
                if let failureText = model.failureText {
                    Label(failureText, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(.red)
                }
            }
        }
        .task {
            await model.reload()
        }
    }
}

// MARK: - Sync

private struct SyncStatusBlock: View {
    @ObservedObject var model: ExtensionsModel

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("SYNC")
                    .font(.system(size: 9.5, weight: .bold))
                    .kerning(1.2)
                    .foregroundStyle(.secondary)
                Spacer()
                Button {
                    Task { await model.triggerSync() }
                } label: {
                    Label("SYNC NOW", systemImage: "arrow.triangle.2.circlepath")
                        .font(.system(size: 10.5, weight: .semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.syncBusy)
            }
            if let sync = model.sync {
                HStack(spacing: 10) {
                    if sync.running {
                        ProgressView().controlSize(.small)
                        Text("Running…")
                            .font(.footnote)
                    } else if let last = sync.lastRun {
                        statusBadge(last.status)
                        Text("Last run \(short(last.startedAt))")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    } else {
                        Text("Never run.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                }
            } else {
                Text("Loading sync status…")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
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
        switch status {
        case "success", "completed": return .green
        case "partial": return .orange
        case "failed": return .red
        default: return .secondary
        }
    }

    private func short(_ iso: String?) -> String {
        guard let iso else { return "—" }
        return String(iso.prefix(16)).replacingOccurrences(of: "T", with: " ")
    }
}

// MARK: - AGENTS.md

private struct AgentsMDBlock: View {
    @ObservedObject var model: ExtensionsModel
    /// "global" or a provider name; `nil` means global internally.
    @State private var selectedTab: String = "global"
    @State private var text = ""
    @State private var loadedTab: String?
    @State private var saveFailed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("AGENTS.MD")
                .font(.system(size: 9.5, weight: .bold))
                .kerning(1.2)
                .foregroundStyle(.secondary)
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
                    .background(Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
                HStack {
                    Button {
                        Task { await save() }
                    } label: {
                        Label("SAVE", systemImage: "square.and.arrow.down")
                            .font(.system(size: 10.5, weight: .semibold))
                            .padding(.horizontal, 14)
                            .padding(.vertical, 6)
                    }
                    .buttonStyle(.borderedProminent)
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
                            .foregroundStyle(.red)
                    }
                }
            } else {
                Text(model.isLoading ? "Loading…" : "No AGENTS.md sections on this server yet.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
        .onChange(of: selectedTab) { newTab in
            loadTab(newTab)
        }
        .onAppear {
            loadTab(selectedTab)
        }
    }

    /// Fills the editor from the loaded sections; the text survives tab
    /// switches only after a successful save (web parity: unsaved edits warn
    /// by keeping the field until the user switches, so we keep the text of
    /// the last loaded tab).
    private func loadTab(_ tab: String) {
        saveFailed = false
        if let agentsMD = model.agentsMD {
            if tab == "global" {
                text = agentsMD.global.content
            } else {
                text = agentsMD.providers[tab]?.content ?? ""
            }
            loadedTab = tab
        }
    }

    private func save() async {
        let key = selectedTab == "global" ? nil : selectedTab
        let ok = await model.writeAgentsMD(sectionKey: key, content: text)
        saveFailed = !ok
    }

    private func deleteSection() async {
        let ok = await model.deleteProviderSection(provider: selectedTab)
        if ok {
            selectedTab = "global"
        }
    }
}

// MARK: - MCP servers

private struct MCPBlock: View {
    @ObservedObject var model: ExtensionsModel
    @State private var showingEditor: MCPEditorMode?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("MCP SERVERS")
                    .font(.system(size: 9.5, weight: .bold))
                    .kerning(1.2)
                    .foregroundStyle(.secondary)
                Text("· \(model.mcpServers.count)")
                    .font(.caption)
                    .foregroundStyle(Color.accentColor)
                Spacer()
                Button {
                    showingEditor = .create
                } label: {
                    Label("ADD SERVER", systemImage: "plus")
                        .font(.system(size: 10.5, weight: .semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
            }
            if model.mcpServers.isEmpty {
                Text("No MCP servers. Add one to attach MCP tools to the providers.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(model.mcpServers) { server in
                    mcpRow(server)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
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
                    if let base = server.base {
                        Text(base.kind.rawValue)
                            .font(.caption2.weight(.semibold))
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(Color.secondary.opacity(0.12), in: RoundedRectangle(cornerRadius: 4))
                    }
                    ForEach(server.overrides.keys.sorted(), id: \.self) { provider in
                        Text(provider)
                            .font(.caption2)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 4))
                            .foregroundStyle(.secondary)
                    }
                }
                Text(server.base?.summary ?? server.overrides.values.first?.summary ?? "")
                    .font(.caption2.monospaced())
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer()
            Button {
                showingEditor = .edit(server)
            } label: {
                Image(systemName: "pencil")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Edit \(server.name)")
            Button(role: .destructive) {
                Task { await model.deleteMCPServer(id: server.id) }
            } label: {
                Image(systemName: "trash")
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
                        Image(systemName: "minus.circle")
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
    @ObservedObject var model: ExtensionsModel
    let mode: MCPEditorMode
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var base: MCPEntryValue?
    @State private var overrides: [String: MCPEntryValue] = [:]
    @State private var baseEnabled = false
    @State private var failureText: String?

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
                        .foregroundStyle(.secondary)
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
                        Label(failureText, systemImage: "exclamationmark.triangle")
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle(existing?.name ?? "New MCP server")
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        Task { await save() }
                    }
                }
            }
            .onAppear {
                if let existing {
                    name = existing.name
                    base = existing.base
                    baseEnabled = existing.base != nil
                    overrides = existing.overrides
                }
            }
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
    @ObservedObject var model: ExtensionsModel
    @State private var showingCreate = false
    @State private var editingSkill: SkillSummary?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("SKILLS")
                    .font(.system(size: 9.5, weight: .bold))
                    .kerning(1.2)
                    .foregroundStyle(.secondary)
                Text("· \(model.skills.count)")
                    .font(.caption)
                    .foregroundStyle(Color.accentColor)
                Spacer()
                Button {
                    showingCreate = true
                } label: {
                    Label("NEW SKILL", systemImage: "plus")
                        .font(.system(size: 10.5, weight: .semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
            }
            if model.skills.isEmpty {
                Text("No skills yet. Create a single-file skill to start.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(model.skills) { skill in
                    skillRow(skill)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
        .sheet(isPresented: $showingCreate) {
            SkillCreateSheet(model: model)
        }
        .sheet(item: $editingSkill) { skill in
            SkillEditorSheet(model: model, skill: skill)
        }
    }

    private func skillRow(_ skill: SkillSummary) -> some View {
        HStack(spacing: 10) {
            Image(systemName: "sparkles")
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 2) {
                Text(skill.name)
                    .font(.subheadline.weight(.medium))
                if !skill.description.isEmpty {
                    Text(skill.description)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
            }
            Spacer()
            Text("\(skill.fileCount) file\(skill.fileCount == 1 ? "" : "s")")
                .font(.caption2)
                .foregroundStyle(.secondary)
            Button {
                editingSkill = skill
            } label: {
                Image(systemName: "pencil")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Edit \(skill.name)")
            Button(role: .destructive) {
                Task { await model.deleteSkill(skillID: skill.id) }
            } label: {
                Image(systemName: "trash")
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Delete \(skill.name)")
        }
        .padding(.vertical, 4)
    }
}

/// New single-file skill: name plus SKILL.md content.
private struct SkillCreateSheet: View {
    @ObservedObject var model: ExtensionsModel
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var content = "# skill-name\n\nDescribe what the skill does.\n"
    @State private var failureText: String?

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
                        Label(failureText, systemImage: "exclamationmark.triangle")
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle("New skill")
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Create") {
                        Task { await create() }
                    }
                    .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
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
    @ObservedObject var model: ExtensionsModel
    let skill: SkillSummary
    @Environment(\.dismiss) private var dismiss

    @State private var content = ""
    @State private var loaded = false
    @State private var failureText: String?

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
                        Label(failureText, systemImage: "exclamationmark.triangle")
                            .font(.footnote)
                            .foregroundStyle(.red)
                    }
                }
            }
            .navigationTitle(skill.name)
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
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
                    loaded = true
                } else {
                    failureText = model.failureText ?? "Reading SKILL.md failed."
                }
            }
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
