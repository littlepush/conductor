import SwiftUI

/// The Appearance section (web S3.1): the eight built-in skin cards, the
/// server-stored custom skins with create/edit/delete, and the per-server
/// selection. The selected skin lives on this device only; when the server
/// deletes it, the model falls back to terminal.
struct AppearancePage: View {
    @ObservedObject var manager: ConnectionManager
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var model: AppearanceModel

    @State private var creatingSkin = false
    @State private var editingSkin: CustomSkin?
    @State private var deleteCandidate: CustomSkin?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            titleRow
            if let server = manager.activeServer {
                let selectedID = preferences.skinID(for: server.id)
                let choice = preferences.appearance(for: server.id)
                ScrollView(.horizontal, showsIndicators: false) {
                    LazyHGrid(rows: [GridItem(.fixed(150)), GridItem(.fixed(150))], spacing: 12) {
                        ForEach(AppearanceChoice.allCases.filter { $0 != .custom }) { builtIn in
                            skinCard(
                                title: builtIn.displayName,
                                palette: SkinPalette(builtIn),
                                selected: choice == builtIn
                            ) {
                                model.selectBuiltIn(builtIn)
                            }
                        }
                        ForEach(model.skins) { skin in
                            skinCard(
                                title: skin.name,
                                palette: SkinPalette(colors: skin.colors),
                                selected: choice == .custom && selectedID == skin.id,
                                onEdit: { editingSkin = skin },
                                onDelete: { deleteCandidate = skin }
                            ) {
                                model.selectSkin(skin)
                            }
                        }
                        newSkinCard
                    }
                    .padding(.vertical, 4)
                }
                .frame(height: 320)
            } else {
                Text("No connection selected. Connect a server to choose its appearance.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            if let error = model.error {
                Label(error, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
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
            Text("If this device currently uses the skin, the appearance falls back to Terminal.")
        }
    }

    private var titleRow: some View {
        HStack {
            HStack(spacing: 6) {
                Text("APPEARANCE")
                    .font(.system(size: 15, weight: .bold))
                    .kerning(2)
                if !model.skins.isEmpty {
                    Text("· \(model.skins.count) custom")
                        .font(.system(size: 15))
                        .foregroundStyle(Color.accentColor)
                }
            }
            Spacer()
            Button {
                creatingSkin = true
            } label: {
                Label("NEW SKIN", systemImage: "plus")
                    .font(.system(size: 10.5, weight: .semibold))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
            }
            .buttonStyle(.borderedProminent)
            .disabled(manager.activeServer == nil)
        }
    }

    private func skinCard(
        title: String,
        palette: SkinPalette,
        selected: Bool,
        onEdit: (() -> Void)? = nil,
        onDelete: (() -> Void)? = nil,
        onSelect: @escaping () -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            // The palette strip: four of the skin's colors, same shape for
            // every card so the row reads as one family.
            HStack(spacing: 0) {
                palette.color(.bgPanel).frame(width: 34)
                palette.color(.bgBase).frame(width: 34)
                palette.color(.bgInset).frame(width: 34)
                palette.color(.accent).frame(width: 34)
            }
            .frame(height: 74)
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .stroke(palette.color(.borderStrong), lineWidth: 1)
            )
            HStack {
                Text(title)
                    .font(.subheadline.weight(.medium))
                    .lineLimit(1)
                Spacer()
                if let onEdit {
                    Button(action: onEdit) {
                        Image(systemName: "pencil")
                            .font(.caption)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Edit \(title)")
                }
                if let onDelete {
                    Button(action: onDelete) {
                        Image(systemName: "trash")
                            .font(.caption)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Delete \(title)")
                }
            }
            if selected {
                Label("In use", systemImage: "checkmark.circle.fill")
                    .font(.caption2)
                    .foregroundStyle(Color.accentColor)
            }
        }
        .frame(width: 136, alignment: .leading)
        .padding(10)
        .background(
            selected ? Color.accentColor.opacity(0.10) : Color.secondary.opacity(0.05),
            in: RoundedRectangle(cornerRadius: 10)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 10)
                .stroke(selected ? Color.accentColor : Color.clear, lineWidth: 2)
        )
        .contentShape(Rectangle())
        .onTapGesture(perform: onSelect)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityLabel("Appearance \(title)")
        .accessibilityHint(selected ? "In use" : "Double tap to use")
    }

    private var newSkinCard: some View {
        Button {
            creatingSkin = true
        } label: {
            VStack(spacing: 8) {
                Image(systemName: "plus.square.dashed")
                    .font(.title2)
                Text("New custom skin")
                    .font(.caption)
            }
            .frame(width: 136, height: 130)
            .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
            .overlay(
                RoundedRectangle(cornerRadius: 10)
                    .stroke(style: StrokeStyle(lineWidth: 1, dash: [5]))
                    .foregroundStyle(Color.secondary)
            )
        }
        .buttonStyle(.plain)
        .disabled(manager.activeServer == nil)
    }
}

/// Create / edit one custom skin: name, an optional base skin to start the
/// 16 colors from, and the color fields. The server validates the same
/// rules again at write time; failures keep every field filled.
struct SkinEditorSheet: View {
    @ObservedObject var model: AppearanceModel
    let existing: CustomSkin?
    @Environment(\.dismiss) private var dismiss

    @State private var name: String = ""
    @State private var baseSkin: AppearanceChoice = .terminal
    @State private var colors: [String: String] = [:]
    @State private var failureText: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("Name") {
                    TextField("Skin name", text: $name)
                }
                if existing == nil {
                    Section("Base skin") {
                        Picker("Start from", selection: $baseSkin) {
                            ForEach(AppearanceChoice.allCases.filter { $0 != .custom }) {
                                Text($0.displayName).tag($0)
                            }
                        }
                        .onChange(of: baseSkin) { newValue in
                            // Re-seeding wipes typed colors only when the
                            // user explicitly picks another base.
                            colors = SkinPalette.baseColorsHex(for: newValue)
                        }
                    }
                }
                Section("Colors (16 keys)") {
                    ForEach(SkinColorKey.allCases, id: \.rawValue) { key in
                        colorField(key)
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
            .navigationTitle(existing?.name ?? "New custom skin")
            .navigationBarTitleDisplayModeOnPhone(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(existing == nil ? "Create" : "Save") {
                        Task { await save() }
                    }
                    .disabled(model.isSaving || trimmedName.isEmpty)
                }
            }
            .onAppear {
                if let existing {
                    name = existing.name
                    colors = existing.colors
                } else {
                    colors = SkinPalette.baseColorsHex(for: baseSkin)
                }
            }
        }
    }

    private var trimmedName: String {
        name.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func colorField(_ key: SkinColorKey) -> some View {
        HStack(spacing: 10) {
            Circle()
                .fill(SkinPalette(colors: colors).color(key))
                .frame(width: 22, height: 22)
                .overlay(Circle().stroke(Color.secondary, lineWidth: 0.5))
            Text(key.rawValue)
                .font(.system(.footnote, design: .monospaced))
            TextField("#0A0E0A", text: Binding(
                get: { colors[key.rawValue] ?? "" },
                set: { colors[key.rawValue] = $0 }
            ))
            .font(.system(.footnote, design: .monospaced))
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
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
