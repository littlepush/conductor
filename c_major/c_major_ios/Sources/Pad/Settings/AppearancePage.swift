import SwiftUI

/// The Appearance section (settings/01–02 of the 2026-11 boards): the two
/// base appearance preview cards (Graphite, Silver), the built-in skin
/// swatches, the server-stored custom skins with create/edit/delete, and
/// the per-server selection. The selected skin lives on this device only;
/// when the server deletes it, the model falls back to the base appearance.
struct AppearancePage: View {
    @ObservedObject var manager: ConnectionManager
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var model: AppearanceModel

    @State private var creatingSkin = false
    @State private var editingSkin: CustomSkin?
    @State private var deleteCandidate: CustomSkin?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 50) {
                if let server = manager.activeServer {
                    baseCards(serverID: server.id)
                    builtInSkins(serverID: server.id)
                    customSkins(serverID: server.id)
                } else {
                    Text("No connection selected. Connect a server to choose its appearance.")
                        .font(.system(size: 13))
                        .foregroundStyle(palette.color(.textSecondary))
                        .padding(.top, 8)
                }
                if let error = model.error {
                    GlassErrorBanner(title: error)
                }
            }
            .padding(.top, 8)
        }
        .sheet(isPresented: $creatingSkin) {
            SkinEditorSheet(model: model, existing: nil)
        }
        .sheet(item: $editingSkin) { skin in
            SkinEditorSheet(model: model, existing: skin)
        }
        .confirmationDialog(
            "Delete skin “\(deleteCandidate?.name ?? "")”?",
            isPresented: Binding(
                get: { deleteCandidate != nil },
                set: { if !$0 { deleteCandidate = nil } }
            ),
            titleVisibility: .visible
        ) {
            Button("Delete", role: .destructive) {
                if let skin = deleteCandidate {
                    Task { await model.deleteSkin(skinID: skin.id) }
                }
                deleteCandidate = nil
            }
            Button("Cancel", role: .cancel) {
                deleteCandidate = nil
            }
        } message: {
            Text("If this device currently uses the skin, the appearance falls back to the base appearance.")
        }
    }

    @Environment(\.skinPalette) private var palette

    // MARK: - Base appearance cards (settings/01 top)

    private func baseCards(serverID: UUID) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            GlassSectionHeader(title: "Appearance")
            Text("Choose the appearance for this server.")
                .font(.system(size: 13))
                .foregroundStyle(palette.color(.textSecondary))
            HStack(spacing: 16) {
                ForEach(AppearanceChoice.baseChoices) { choice in
                    BaseAppearanceCard(
                        choice: choice,
                        selected: preferences.appearance(for: serverID) == choice,
                        onSelect: { model.selectBuiltIn(choice) }
                    )
                }
            }
            .frame(
                width: SettingsLayoutMetrics.appearanceCardWidth * 2 + 16,
                alignment: .leading
            )
            .padding(.top, 10)
        }
    }

    // MARK: - Built-in skins (settings/01 middle)

    private func builtInSkins(serverID: UUID) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            GlassSectionHeader(title: "Built-in skins")
            let choice = preferences.appearance(for: serverID)
            LazyVGrid(
                columns: Array(repeating: GridItem(.flexible(), spacing: 16), count: 4),
                alignment: .leading,
                spacing: 26
            ) {
                ForEach(AppearanceChoice.skinChoices) { skin in
                    SkinSwatchRow(
                        choice: skin,
                        selected: choice == skin,
                        onSelect: { model.selectBuiltIn(skin) }
                    )
                }
            }
        }
    }

    // MARK: - Custom skins (settings/01 bottom)

    private func customSkins(serverID: UUID) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            GlassSectionHeader(title: "Custom skins")
            let choice = preferences.appearance(for: serverID)
            let selectedSkinID = preferences.skinID(for: serverID)
            ForEach(model.skins) { skin in
                customSkinRow(
                    skin,
                    selected: choice == .custom && selectedSkinID == skin.id
                )
            }
            if model.skins.isEmpty && !model.isLoading {
                Text("No custom skins on this server.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textDim))
            }
            GlassPillButton(
                title: "Add custom skin",
                systemImage: nil,
                style: .primary,
                isLoading: model.isSaving
            ) {
                creatingSkin = true
            }
            .frame(width: 150)
            .disabled(manager.activeServer == nil)
        }
        .padding(.top, 19)
    }

    private func customSkinRow(_ skin: CustomSkin, selected: Bool) -> some View {
        Button {
            model.selectSkin(skin)
        } label: {
            HStack(spacing: 12) {
                Image(systemName: "slider.horizontal.3")
                    .font(.system(size: 14))
                    .foregroundStyle(palette.color(.textSecondary))
                VStack(alignment: .leading, spacing: 2) {
                    Text(skin.name)
                        .font(.system(size: 14.5, weight: .medium))
                        .foregroundStyle(palette.color(.textPrimary))
                    Text("\(skin.colors.count) color values")
                        .font(.system(size: 12.5))
                        .foregroundStyle(palette.color(.textSecondary))
                }
                Spacer()
                if selected {
                    Image(systemName: "checkmark")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(palette.color(.accent))
                        .accessibilityLabel("In use")
                }
                Button {
                    editingSkin = skin
                } label: {
                    Text("Edit")
                        .font(.system(size: 13.5, weight: .medium))
                        .foregroundStyle(palette.color(.textPrimary))
                        .frame(minWidth: 44, minHeight: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Edit \(skin.name)")
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Custom skin \(skin.name)")
    }
}

/// One base appearance preview card (settings/01): the mini session card in
/// the appearance's own colors and the name below; the selected card shows
/// the copper check. The card paints itself with the palette it advertises,
/// not with the page palette.
private struct BaseAppearanceCard: View {
    let choice: AppearanceChoice
    let selected: Bool
    let onSelect: () -> Void

    private let preview: SkinPalette

    init(choice: AppearanceChoice, selected: Bool, onSelect: @escaping () -> Void) {
        self.choice = choice
        self.selected = selected
        self.onSelect = onSelect
        self.preview = SkinPalette(choice)
    }

    var body: some View {
        Button(action: onSelect) {
            VStack(alignment: .leading, spacing: 0) {
                miniPreview
                    .padding(12)
                HStack {
                    Text(choice.displayName)
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(preview.color(.textPrimary))
                    Spacer()
                    if selected {
                        Image(systemName: "checkmark")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(preview.color(.accent))
                            .accessibilityLabel("Selected")
                    }
                }
                .padding(.horizontal, 12)
                .padding(.bottom, 12)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .frame(
                width: SettingsLayoutMetrics.appearanceCardWidth,
                height: SettingsLayoutMetrics.appearanceCardHeight,
                alignment: .topLeading
            )
            .background(
                RoundedRectangle(cornerRadius: 12)
                    .fill(preview.color(.bgBase))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 12)
                    .strokeBorder(
                        selected ? preview.color(.borderStrong) : preview.color(.borderSubtle),
                        lineWidth: selected ? 1.5 : 1
                    )
            )
            .contentShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityLabel("Appearance \(choice.displayName)")
    }

    /// The mini session card inside the preview: server name, session name
    /// and a copper pill — the same shape on both cards (settings/01).
    private var miniPreview: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("dev-pipeline")
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(preview.color(.textSecondary))
                Spacer()
            }
            HStack {
                Text("clara_review")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(preview.color(.textPrimary))
                Spacer()
                Capsule()
                    .fill(preview.color(.accent))
                    .frame(width: 30, height: 14)
            }
        }
        .padding(10)
        .frame(height: 67, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 8)
                .fill(preview.color(.bgPanel))
        )
    }
}

/// One built-in skin row (settings/01 middle grid): the color swatch and
/// the name. The swatch paints the skin's base with its accent and text
/// lines, same shape for every skin so the grid reads as one family.
private struct SkinSwatchRow: View {
    let choice: AppearanceChoice
    let selected: Bool
    let onSelect: () -> Void

    @Environment(\.skinPalette) private var palette

    private let swatch: SkinPalette

    init(choice: AppearanceChoice, selected: Bool, onSelect: @escaping () -> Void) {
        self.choice = choice
        self.selected = selected
        self.onSelect = onSelect
        self.swatch = SkinPalette(choice)
    }

    var body: some View {
        Button(action: onSelect) {
            HStack(spacing: 10) {
                swatchShape
                Text(choice.displayName)
                    .font(.system(size: 14, weight: selected ? .semibold : .regular))
                    .foregroundStyle(palette.color(.textPrimary))
                Spacer(minLength: 0)
                if selected {
                    Image(systemName: "checkmark")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.color(.accent))
                        .accessibilityLabel("Selected")
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityLabel("Skin \(choice.displayName)")
    }

    private var swatchShape: some View {
        RoundedRectangle(cornerRadius: 6)
            .fill(swatch.color(.bgBase))
            .frame(width: 44, height: 34)
            .overlay(
                VStack(spacing: 3) {
                    Capsule().fill(swatch.color(.accent)).frame(width: 26, height: 3)
                    Capsule().fill(swatch.color(.textSecondary)).frame(width: 20, height: 2)
                    Capsule().fill(swatch.color(.accentSoft)).frame(width: 14, height: 2)
                }
            )
            .overlay(
                RoundedRectangle(cornerRadius: 6)
                    .strokeBorder(swatch.color(.borderStrong), lineWidth: 1)
            )
    }
}

/// Create / edit one custom skin (settings/02): the name field, the 16
/// color swatches with their hex values, and the footer actions. The
/// server validates the same rules again at write time; failures keep
/// every field filled.
struct SkinEditorSheet: View {
    @ObservedObject var model: AppearanceModel
    let existing: CustomSkin?
    @Environment(\.dismiss) private var dismiss

    @State private var name: String = ""
    @State private var baseSkin: AppearanceChoice = .graphite
    @State private var colors: [String: String] = [:]
    @State private var failureText: String?
    @State private var initialName = ""
    @State private var initialBaseSkin: AppearanceChoice = .graphite
    @State private var initialColors: [String: String] = [:]
    @State private var hasLoaded = false
    @State private var confirmingDiscard = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        NavigationStack {
            VStack(alignment: .leading, spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 20) {
                        GlassTextField(title: "Name", text: $name, prompt: "Skin name")
                        if existing == nil {
                            VStack(alignment: .leading, spacing: 6) {
                                Text("Start from")
                                    .font(.system(size: 12.5, weight: .medium))
                                    .foregroundStyle(palette.color(.textSecondary))
                                Picker("Start from", selection: $baseSkin) {
                                    ForEach(AppearanceChoice.baseChoices + AppearanceChoice.skinChoices) { choice in
                                        Text(choice.displayName).tag(choice)
                                    }
                                }
                                .pickerStyle(.menu)
                                .onChange(of: baseSkin) { _, newValue in
                                    // Re-seeding wipes typed colors only when the
                                    // user explicitly picks another base.
                                    colors = SkinPalette.baseColorsHex(for: newValue)
                                }
                            }
                        }
                        colorGrid
                        if let failureText {
                            GlassErrorBanner(title: failureText)
                        }
                    }
                    .padding(20)
                }
                footer
            }
            .background(palette.color(.bgBase))
            .navigationTitle(existing?.name ?? "New custom skin")
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") { requestClose() }
                }
            }
            .interactiveDismissDisabled(isDirty)
            .confirmationDialog(
                "Discard changes to this skin?",
                isPresented: $confirmingDiscard,
                titleVisibility: .visible
            ) {
                Button("Discard changes", role: .destructive) {
                    dismiss()
                }
                Button("Keep editing", role: .cancel) {}
            } message: {
                Text("Closing now loses the changes that have not been saved.")
            }
            .onAppear {
                if let existing {
                    name = existing.name
                    colors = existing.colors
                } else {
                    colors = SkinPalette.baseColorsHex(for: baseSkin)
                }
                initialName = name
                initialBaseSkin = baseSkin
                initialColors = colors
                hasLoaded = true
            }
        }
    }

    private var colorGrid: some View {
        VStack(alignment: .leading, spacing: 12) {
            LazyVGrid(
                columns: [GridItem(.flexible(), spacing: 16), GridItem(.flexible(), spacing: 16), GridItem(.flexible(), spacing: 16)],
                alignment: .leading,
                spacing: 14
            ) {
                ForEach(SkinColorKey.allCases, id: \.rawValue) { key in
                    colorCell(key)
                }
            }
        }
    }

    private func colorCell(_ key: SkinColorKey) -> some View {
        HStack(alignment: .top, spacing: 10) {
            RoundedRectangle(cornerRadius: 5)
                .fill(SkinPalette(colors: colors).color(key))
                .frame(width: 30, height: 30)
                .overlay(
                    RoundedRectangle(cornerRadius: 5)
                        .strokeBorder(palette.color(.borderSubtle), lineWidth: 1)
                )
            VStack(alignment: .leading, spacing: 2) {
                Text(key.rawValue)
                    .font(.system(size: 12.5, design: .monospaced))
                    .foregroundStyle(palette.color(.textPrimary))
                TextField("#000000", text: Binding(
                    get: { colors[key.rawValue] ?? "" },
                    set: { colors[key.rawValue] = $0 }
                ))
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(palette.color(.textSecondary))
                .textFieldStyle(.plain)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Color \(key.rawValue)")
    }

    private var footer: some View {
        HStack {
            if existing != nil {
                GlassPillButton(
                    title: "Delete skin",
                    systemImage: "trash",
                    role: .destructive
                ) {
                    Task {
                        if await model.deleteSkin(skinID: existing!.id) {
                            dismiss()
                        } else {
                            failureText = model.error ?? "Deleting the skin failed."
                        }
                    }
                }
            }
            Spacer()
            HStack(spacing: 10) {
                CampusButton(title: "Cancel", systemImage: nil) {
                    requestClose()
                }
                GlassPillButton(
                    title: "Save skin",
                    systemImage: "square.and.arrow.down",
                    style: .primary,
                    isLoading: model.isSaving
                ) {
                    Task { await save() }
                }
                .disabled(trimmedName.isEmpty)
            }
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 14)
        .background(palette.color(.bgPanel))
    }

    private var trimmedName: String {
        name.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var isDirty: Bool {
        hasLoaded
            && (name != initialName || baseSkin != initialBaseSkin || colors != initialColors)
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
            ok = await model.updateSkin(
                skinID: existing.id,
                body: CustomSkinWriteBody(name: trimmedName, baseSkin: existing.baseSkin, colors: colors)
            )
        } else {
            ok = await model.createSkin(
                CustomSkinWriteBody(name: trimmedName, baseSkin: baseSkin.rawValue, colors: colors),
                select: true
            )
        }
        if ok {
            dismiss()
        } else {
            // Every field keeps its value; only the failure text appears.
            failureText = model.error ?? "Saving the skin failed."
        }
    }
}
