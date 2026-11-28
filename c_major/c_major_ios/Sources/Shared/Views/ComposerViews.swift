import PhotosUI
import SwiftUI

/// iPhone input area: text, attachments, selectors and actions above the
/// keyboard. The keyboard lifts the whole bar; the message list shrinks and
/// keeps its reading position (SwiftUI safe-area handling). During a
/// declared text takeover the attachments hide and the field answers the
/// human step instead (design §3.4).
struct PhoneComposerView: View {
    @ObservedObject var model: ComposerModel
    @State private var showingFilePicker = false
    @State private var showingAttachments = false
    @State private var showingMessageOptions = false
    @State private var photoSelection: [PhotosPickerItem] = []
    /// Issue #314 P4: PhotosPicker never presents from inside a Menu; the
    /// paperclip opens this sheet where PhotosPicker is a real control.
    @State private var showingAttachmentSource = false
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
                onOpenOptions: { showingMessageOptions = true },
                onAddAttachment: { showingAttachmentSource = true },
                onShowAttachments: { showingAttachments = true }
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
        .fileImporter(
            isPresented: $showingFilePicker,
            allowedContentTypes: [.data],
            allowsMultipleSelection: true
        ) { result in
            if let urls = try? result.get() {
                for url in urls {
                    model.importAttachment(from: url)
                }
            }
        }
        .onChange(of: photoSelection) { items in
            for item in items {
                model.importAttachment(from: item)
            }
            photoSelection = []
            showingAttachmentSource = false
        }
        .sheet(isPresented: $showingAttachmentSource) {
            AttachmentSourceSheet(
                onPickFiles: {
                    showingAttachmentSource = false
                    showingFilePicker = true
                },
                photoSelection: $photoSelection,
                onPickPhotos: {
                    showingAttachmentSource = false
                }
            )
            .presentationDetents([.height(180)])
            .presentationCornerRadius(20)
        }
        .sheet(isPresented: $showingMessageOptions) {
            MessageOptionsView(
                model: model,
                showsDoneButton: true,
                titleFontSize: 17,
                usesFullWidthDoneButton: true,
                onDone: { showingMessageOptions = false }
            )
            .padding(.horizontal, ComposerLayout.phoneOptionsHorizontalPadding)
            .padding(.vertical, 18)
            .background(palette.color(.optionsPanelBackground).ignoresSafeArea())
            .presentationDetents([.height(ComposerLayout.phoneOptionsDetentHeight)])
            .presentationDragIndicator(.visible)
            .presentationCornerRadius(20)
        }
        .sheet(isPresented: $showingAttachments) {
            // Issue #315 T8: the list embeds the Files and Photos pickers
            // itself — one sheet, no chained source sheet.
            ComposerAttachmentList(
                model: model,
                onClose: { showingAttachments = false }
            )
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
            .presentationCornerRadius(20)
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
    @State private var showingFilePicker = false
    @State private var showingAttachments = false
    @State private var showingMessageOptions = false
    @State private var photoSelection: [PhotosPickerItem] = []
    /// Issue #314 P4: PhotosPicker never presents from inside a Menu; the
    /// paperclip opens this sheet where PhotosPicker is a real control.
    @State private var showingAttachmentSource = false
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
                onOpenOptions: { showingMessageOptions = true },
                onAddAttachment: { showingAttachmentSource = true },
                onShowAttachments: { showingAttachments = true },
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
        .fileImporter(
            isPresented: $showingFilePicker,
            allowedContentTypes: [.data],
            allowsMultipleSelection: true
        ) { result in
            if let urls = try? result.get() {
                for url in urls {
                    model.importAttachment(from: url)
                }
            }
        }
        .onChange(of: photoSelection) { items in
            for item in items {
                model.importAttachment(from: item)
            }
            photoSelection = []
            showingAttachmentSource = false
        }
        .sheet(isPresented: $showingAttachmentSource) {
            AttachmentSourceSheet(
                onPickFiles: {
                    showingAttachmentSource = false
                    showingFilePicker = true
                },
                photoSelection: $photoSelection,
                onPickPhotos: {
                    showingAttachmentSource = false
                }
            )
            .presentationDetents([.height(180)])
            .presentationCornerRadius(20)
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
            // Issue #315 T8: pickers embedded — no chained source sheet.
            ComposerAttachmentList(
                model: model,
                onClose: { showingAttachments = false }
            )
            .frame(idealWidth: 420, maxHeight: 480)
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
    /// Opens the compact Files/Photos source sheet (no attachments yet).
    let onAddAttachment: () -> Void
    /// Opens the attachments list (attachments exist).
    let onShowAttachments: () -> Void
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

    /// The paperclip doubles as the attachment state: bare it starts an
    /// attachment, with a count badge it opens the list.
    private var attachmentTrigger: some View {
        Button {
            if model.draft.attachments.isEmpty {
                onAddAttachment()
            } else {
                onShowAttachments()
            }
        } label: {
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

    /// Loads a photo-picker item into a new attachment. Plain `Data.self`
    /// fails for HEIF/HEIC (the iPhone camera default), so the concrete
    /// image representation is the fallback (issue #314 P4).
    func importAttachment(from item: PhotosPickerItem) {
        Task { @MainActor in
            if let data = try? await item.loadTransferable(type: Data.self) {
                let name = item.supportedContentTypes.first.map { ext in
                    "photo.\(ext.preferredFilenameExtension ?? "png")"
                } ?? "photo.png"
                addAttachment(name: name, data: data)
                return
            }
            if let data = try? await item.loadTransferable(type: PhotoImageData.self) {
                addAttachment(name: "photo.png", data: data.value)
            }
        }
    }
}

/// Issue #314 P4: the attachment source picker. PhotosPicker never presents
/// from inside a Menu on iOS, so the paperclip opens this sheet where
/// Files is a plain button and Photos is a real PhotosPicker control.
struct AttachmentSourceSheet: View {
    let onPickFiles: () -> Void
    @Binding var photoSelection: [PhotosPickerItem]
    /// Called when a photo is committed so the sheet can close (R2: photos
    /// stay reachable with attachments present, via the attachments list).
    var onPickPhotos: (() -> Void)? = nil

    @Environment(\.skinPalette) private var palette
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 0) {
            Capsule()
                .fill(palette.color(.metadataText))
                .frame(width: 36, height: 4)
                .padding(.top, 8)
            Text("Add attachment")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(palette.color(.primaryText))
                .padding(.top, 14)
            VStack(spacing: 8) {
                Button(action: onPickFiles) {
                    HStack(spacing: 10) {
                        DesignIcon("DesignSymbolFolder", size: 18)
                            .foregroundStyle(palette.color(.secondaryText))
                        Text("Files")
                            .font(.system(size: 15, weight: .medium))
                            .foregroundStyle(palette.color(.primaryText))
                        Spacer()
                    }
                    .padding(.horizontal, 16)
                    .frame(minHeight: 44)
                    .background(
                        palette.color(.fieldBackground),
                        in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                    )
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Choose files")

                PhotosPicker(selection: $photoSelection, matching: .images) {
                    HStack(spacing: 10) {
                        DesignIcon("DesignSymbolPhoto", size: 18)
                            .foregroundStyle(palette.color(.secondaryText))
                        Text("Photos")
                            .font(.system(size: 15, weight: .medium))
                            .foregroundStyle(palette.color(.primaryText))
                        Spacer()
                    }
                    .padding(.horizontal, 16)
                    .frame(minHeight: 44)
                    .background(
                        palette.color(.fieldBackground),
                        in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                    )
                }
                .onChange(of: photoSelection) { _ in
                    if !photoSelection.isEmpty {
                        onPickPhotos?()
                        dismiss()
                    }
                }
                .accessibilityLabel("Choose photos")
            }
            .padding(.horizontal, 16)
            .padding(.top, 14)
            .padding(.bottom, 16)
            Spacer(minLength: 0)
        }
        .background(palette.color(.navigationBackground))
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
