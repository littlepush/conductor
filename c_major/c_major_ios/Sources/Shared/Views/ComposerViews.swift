import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// iPhone input area: text, attachments, selectors and actions above the
/// keyboard. The keyboard lifts the whole bar; the message list shrinks and
/// keeps its reading position (SwiftUI safe-area handling). During a
/// declared text takeover the attachments hide and the field answers the
/// human step instead (design §3.4).
struct PhoneComposerView: View {
    @ObservedObject var model: ComposerModel
    var onFocusChanged: ((Bool) -> Void)? = nil
    @State private var showingAttachments = false
    @State private var showingMessageOptions = false
    @State private var editorFocused = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        let inputState = model.inputState
        // Issue #315 redesign: the editor spans the full width on top and
        // one action row sits below it — paperclip, message options, then
        // the send slot on the trailing edge. The old layout stacked an
        // options summary above the editor and squeezed the send button
        // beside the text, which left it under the keyboard once the draft
        // and attachments grew.
        VStack(alignment: .leading, spacing: 0) {
            if model.isTakeOver {
                takeoverHeader
            }
            if let error = model.uploadError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
            }
            ComposerSkillMenu(model: model)
            ComposerTextView(
                text: model.isTakeOver
                    ? Binding(get: { model.answerText }, set: { model.answerText = $0 })
                    : Binding(get: { model.draft.text }, set: { model.draft.text = $0 }),
                prompt: model.isTakeOver
                    ? "Answer the waiting step"
                    : inputState.draftPrompt,
                focused: $editorFocused,
                restoreCursor: model.isTakeOver ? nil : model.textCursor,
                onCursorChanged: { offset, composing in
                    model.textCursorChanged(offset, composing: composing)
                },
                onPasteImage: { data in
                    // Issue #314 P5: pasting an image in the editor
                    // attaches it instead of being refused.
                    model.addAttachment(name: "pasted.png", data: data)
                }
            )
            .frame(minHeight: ComposerLayout.textMinimumHeight)
            ComposerActionBar(
                model: model,
                onOpenOptions: {
                    editorFocused = false
                    showingMessageOptions = true
                },
                onOpenAttachments: {
                    editorFocused = false
                    showingAttachments = true
                }
            )
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 4)
        .frame(minHeight: ComposerLayout.phoneHeight)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(palette.color(.contentBackground))
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .stroke(palette.color(.borderSubtle), lineWidth: 1)
                )
                .shadow(color: .black.opacity(0.07), radius: 8, y: 2)
        )
        .padding(.horizontal, ComposerLayout.phoneWidthInset)
        .padding(.bottom, 8)
        .onChange(of: editorFocused) { _, focused in
            onFocusChanged?(focused)
        }
        .onDisappear {
            editorFocused = false
        }
        .sheet(isPresented: $showingMessageOptions) {
            PhoneMessageOptionsSheet(model: model) {
                showingMessageOptions = false
            }
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showingAttachments) {
            // Issue #315 T8: the list embeds the Files and Photos pickers
            // itself — one sheet, no chained source sheet.
            NavigationStack {
                ComposerAttachmentList(
                    model: model,
                    onClose: { showingAttachments = false },
                    showsHeader: false
                )
                .navigationTitle("Attachments")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button {
                            showingAttachments = false
                        } label: {
                            Image(systemName: "xmark")
                        }
                        .accessibilityLabel("Close attachments")
                    }
                }
            }
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
    }

    private var takeoverHeader: some View {
        HStack(spacing: 6) {
            Image(systemName: "text.bubble")
                .foregroundStyle(palette.color(.warn))
            Text("This step waits for your text — the draft is kept and attachments are hidden")
                .font(.caption2)
                .foregroundStyle(palette.color(.textSecondary))
            Spacer()
        }
    }

}

/// iPad input area: the same controls in the wider layout the web central
/// column uses (Phase 4 hosts it inside the three-column shell).
struct PadComposerView: View {
    @ObservedObject var model: ComposerModel
    var onOpenTerminal: (() -> Void)? = nil
    var onFocusChanged: ((Bool) -> Void)? = nil
    @State private var showingAttachments = false
    @State private var showingMessageOptions = false
    @State private var editorFocused = false

    @Environment(\.skinPalette) private var palette
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        let inputState = model.inputState
        // Same redesign as the phone: full-width editor on top, one action
        // row below (paperclip, options, terminal, then the send slot).
        VStack(alignment: .leading, spacing: 0) {
            if model.isTakeOver {
                takeoverHeader
            }
            if let error = model.uploadError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
            }
            ComposerSkillMenu(model: model)
            ComposerTextView(
                text: model.isTakeOver
                    ? Binding(get: { model.answerText }, set: { model.answerText = $0 })
                    : Binding(get: { model.draft.text }, set: { model.draft.text = $0 }),
                prompt: model.isTakeOver
                    ? "Answer the waiting step"
                    : inputState.draftPrompt,
                focused: $editorFocused,
                restoreCursor: model.isTakeOver ? nil : model.textCursor,
                onCursorChanged: { offset, composing in
                    model.textCursorChanged(offset, composing: composing)
                },
                onPasteImage: { data in
                    // Issue #314 P5: pasting an image in the editor
                    // attaches it instead of being refused.
                    model.addAttachment(name: "pasted.png", data: data)
                }
            )
            .frame(minHeight: ComposerLayout.textMinimumHeight)
            ComposerActionBar(
                model: model,
                onOpenOptions: {
                    editorFocused = false
                    showingMessageOptions = true
                },
                onOpenAttachments: {
                    editorFocused = false
                    showingAttachments = true
                },
                onOpenTerminal: onOpenTerminal
            )
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 1.5)
        .frame(minHeight: ComposerLayout.padHeight)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(palette.color(.contentBackground))
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .stroke(palette.color(.borderSubtle), lineWidth: 1)
                )
                .shadow(color: .black.opacity(0.06), radius: 7, y: 2)
        )
        .padding(.horizontal, ComposerLayout.padWidthInset)
        .padding(.bottom, 8)
        .onChange(of: editorFocused) { _, focused in
            onFocusChanged?(focused)
        }
        .onDisappear {
            editorFocused = false
        }
        .sheet(isPresented: $showingMessageOptions) {
            HStack(alignment: .top, spacing: 0) {
                Color.clear
                    .frame(width: ComposerLayout.padOptionsLeadingClearWidth)
                if dynamicTypeSize.isAccessibilitySize {
                    ScrollView {
                        padMessageOptions
                    }
                    .scrollIndicators(.visible)
                    .frame(
                        width: ComposerLayout.padOptionsPanelWidth,
                        height: ComposerLayout.padOptionsPanelHeight
                    )
                    .background(palette.color(.optionsPanelBackground))
                } else {
                    padMessageOptions
                        .frame(height: ComposerLayout.padOptionsPanelHeight)
                        .background(palette.color(.optionsPanelBackground))
                }
            }
            .frame(
                width: ComposerLayout.padOptionsSheetWidth,
                height: ComposerLayout.padOptionsSheetHeight,
                alignment: .topLeading
            )
            .presentationBackground(.clear)
            .presentationDragIndicator(.hidden)
            .presentationCornerRadius(0)
        }
        .popover(isPresented: $showingAttachments, arrowEdge: .bottom) {
            ComposerAttachmentList(
                model: model,
                onClose: { showingAttachments = false }
            )
            .frame(width: 420, height: 430)
        }
    }

    private var padMessageOptions: some View {
        MessageOptionsView(
            model: model,
            showsDoneButton: true,
            presentation: .padSheet,
            titleFontSize: 18.5,
            optionSpacing: ComposerLayout.padOptionsSpacing,
            titleToFieldsInset: ComposerLayout.padOptionsTitleToFieldsInset,
            reservesOpenMenuBottomSpace: true,
            onDone: { showingMessageOptions = false }
        )
        .frame(width: ComposerLayout.padOptionsPanelWidth)
    }

    private var takeoverHeader: some View {
        HStack(spacing: 6) {
            Image(systemName: "text.bubble")
                .foregroundStyle(palette.color(.warn))
            Text("This step waits for your text — the draft is kept and attachments are hidden")
                .font(.caption2)
                .foregroundStyle(palette.color(.textSecondary))
            Spacer()
        }
    }

}

/// The single row under the editor (issue #315 redesign): paperclip,
/// message options — and on iPad the terminal entry — with the send slot
/// on the trailing edge. It replaces the summary row that sat above the
/// editor plus the send button that was squeezed beside the text.
struct ComposerActionBar: View {
    @ObservedObject var model: ComposerModel
    let onOpenOptions: () -> Void
    let onOpenAttachments: () -> Void
    var onOpenTerminal: (() -> Void)? = nil

    @Environment(\.skinPalette) private var palette

    var body: some View {
        HStack(spacing: 10) {
            if !model.isTakeOver {
                attachmentTrigger
                optionsTrigger
                if let onOpenTerminal {
                    Button(action: onOpenTerminal) {
                        Label("Terminal", systemImage: "terminal")
                            .font(.system(size: 13))
                            .frame(height: ComposerLayout.actionRowHeight)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.color(.textSecondary))
                    .accessibilityLabel("Open the server terminal")
                }
            }
            Spacer(minLength: 0)
            ComposerActionButtons(model: model)
        }
        .frame(height: ComposerLayout.actionRowHeight)
    }

    /// The paperclip always opens the same attachment panel. The count only
    /// describes its contents.
    private var attachmentTrigger: some View {
        Button(action: onOpenAttachments) {
            HStack(spacing: 4) {
                DesignIcon("DesignSymbolPaperclip", size: 15)
                if !model.draft.attachments.isEmpty {
                    Text("\(model.draft.attachments.count)")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                }
            }
            .foregroundStyle(
                model.draft.attachments.isEmpty
                    ? palette.color(.secondaryText)
                    : palette.color(.activeText)
            )
            .frame(height: ComposerLayout.actionRowHeight)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(
            model.draft.attachments.isEmpty
                ? "Add attachment"
                : "Show \(model.draft.attachments.count) attachments"
        )
    }

    /// Opens the full options sheet. The icon turns active while a template
    /// is set, so the row stays one-line yet still shows draft state.
    private var optionsTrigger: some View {
        Button(action: onOpenOptions) {
            DesignIcon("DesignSymbolSliderHorizontal3", size: 13)
                .foregroundStyle(
                    model.draft.template == nil
                        ? palette.color(.secondaryText)
                        : palette.color(.activeText)
                )
                .frame(height: ComposerLayout.actionRowHeight)
                .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Open message options")
    }
}

// MARK: - Picked-attachment import paths

extension ComposerModel {
    /// Reads a file-importer URL (security-scoped) into a new attachment.
    func importAttachment(from url: URL) {
        let accessing = url.startAccessingSecurityScopedResource()
        defer { if accessing { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else {
            return
        }
        addAttachment(name: url.lastPathComponent, data: data)
    }

    /// Loads selected media into the same attachment upload path as Files.
    /// Videos need a file representation; the picker does not provide their
    /// bytes through the image representation.
    func importAttachment(from item: PhotosPickerItem) {
        Task { @MainActor in
            if let movieType = item.supportedContentTypes.first(where: { $0.conforms(to: .movie) }) {
                if let movie = try? await item.loadTransferable(type: PickedMovieData.self) {
                    let name = "video.\(movieType.preferredFilenameExtension ?? "mov")"
                    addAttachment(name: name, data: movie.value)
                } else {
                    reportAttachmentImportFailure("The selected video could not be imported.")
                }
                return
            }
            if let data = try? await item.loadTransferable(type: Data.self) {
                let name = item.supportedContentTypes.first.map { ext in
                    "photo.\(ext.preferredFilenameExtension ?? "png")"
                } ?? "photo.png"
                addAttachment(name: name, data: data)
                return
            }
            if let data = try? await item.loadTransferable(type: PhotoImageData.self) {
                addAttachment(name: "photo.png", data: data.value)
            } else {
                reportAttachmentImportFailure("The selected photo could not be imported.")
            }
        }
    }
}

/// Photos gives a temporary movie URL. Read it before the transfer ends.
struct PickedMovieData: Transferable {
    let value: Data

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .movie) { received in
            Self(value: try Data(contentsOf: received.file))
        }
    }
}

/// Raw image bytes from a PhotosPickerItem (issue #314 P4). Asking for this
/// concrete Transferable covers HEIF/HEIC where plain `Data` fails.
struct PhotoImageData: Transferable {
    let value: Data

    static var transferRepresentation: some TransferRepresentation {
        DataRepresentation(importedContentType: .data) { data in
            Self(value: data)
        }
    }
}
