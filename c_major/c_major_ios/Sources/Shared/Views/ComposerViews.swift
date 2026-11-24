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
    @State private var photoSelection: [PhotosPickerItem] = []
    @State private var editorFocused = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if model.isTakeOver {
                takeoverHeader
            } else {
                ComposerAttachmentRow(model: model)
                ComposerSelectorRow(model: model)
            }
            if let error = model.uploadError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
            }
            ComposerSkillMenu(model: model)
            HStack(alignment: .bottom, spacing: 8) {
                if !model.isTakeOver {
                    attachmentMenu
                }
                ComposerTextView(
                    text: model.isTakeOver
                        ? Binding(get: { model.answerText }, set: { model.answerText = $0 })
                        : Binding(get: { model.draft.text }, set: { model.draft.text = $0 }),
                    prompt: model.isTakeOver
                        ? "Answer the waiting step"
                        : "Message",
                    focused: $editorFocused,
                    restoreCursor: model.isTakeOver ? nil : model.textCursor,
                    onCursorChanged: { offset, composing in
                        model.textCursorChanged(offset, composing: composing)
                    }
                )
                .frame(minHeight: 44)
                ComposerActionButtons(model: model)
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 8)
        .padding(.bottom, 4)
        .background(palette.color(.bgPanel))
        .fileImporter(
            isPresented: $showingFilePicker,
            allowedContentTypes: [.data],
            allowsMultipleSelection: true
        ) { result in
            if let urls = try? result.get() {
                for url in urls {
                    importFileURL(url)
                }
            }
        }
        .onChange(of: photoSelection) { items in
            for item in items {
                loadPhoto(item)
            }
            photoSelection = []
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

    /// Files, Photos or pasteboard — the three attachment sources.
    private var attachmentMenu: some View {
        Menu {
            Button {
                showingFilePicker = true
            } label: {
                Label("Files", systemImage: "folder")
            }
            PhotosPicker(selection: $photoSelection, matching: .images) {
                Label("Photos", systemImage: "photo")
            }
            Button {
                pasteFromPasteboard()
            } label: {
                Label("Paste", systemImage: "doc.on.clipboard")
            }
        } label: {
            Image(systemName: "plus.circle.fill")
                .font(.title3)
                .frame(width: 44, height: 44)
        }
        .accessibilityLabel("Add attachment")
    }

    private func importFileURL(_ url: URL) {
        let accessing = url.startAccessingSecurityScopedResource()
        defer { if accessing { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else {
            return
        }
        model.addAttachment(name: url.lastPathComponent, data: data)
    }

    private func loadPhoto(_ item: PhotosPickerItem) {
        Task {
            if let data = try? await item.loadTransferable(type: Data.self) {
                let name = item.supportedContentTypes.first.map { ext in
                    "photo.\(ext.preferredFilenameExtension ?? "png")"
                } ?? "photo.png"
                model.addAttachment(name: name, data: data)
            }
        }
    }

    private func pasteFromPasteboard() {
        let pasteboard = UIPasteboard.general
        if let url = pasteboard.url, let data = try? Data(contentsOf: url) {
            model.addAttachment(name: url.lastPathComponent, data: data)
            return
        }
        if let image = pasteboard.image, let data = image.pngData() {
            model.addAttachment(name: "pasted.png", data: data)
        }
    }
}

/// iPad input area: the same controls in the wider layout the web central
/// column uses (Phase 4 hosts it inside the three-column shell).
struct PadComposerView: View {
    @ObservedObject var model: ComposerModel
    var onOpenTerminal: (() -> Void)? = nil
    @State private var showingFilePicker = false
    @State private var photoSelection: [PhotosPickerItem] = []
    @State private var editorFocused = false

    @Environment(\.skinPalette) private var palette

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if model.isTakeOver {
                takeoverHeader
            } else {
                HStack(spacing: 8) {
                    ComposerSelectorRow(model: model)
                        .frame(maxWidth: .infinity)
                    if let onOpenTerminal {
                        Button(action: onOpenTerminal) {
                            Label("Terminal", systemImage: "terminal")
                                .font(.system(size: 13))
                                .frame(minHeight: 44)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(palette.color(.textSecondary))
                        .accessibilityLabel("Open the server terminal")
                    }
                }
                ComposerAttachmentRow(model: model)
            }
            if let error = model.uploadError {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
            }
            ComposerSkillMenu(model: model)
            HStack(alignment: .bottom, spacing: 8) {
                if !model.isTakeOver {
                    attachmentMenu
                }
                ComposerTextView(
                    text: model.isTakeOver
                        ? Binding(get: { model.answerText }, set: { model.answerText = $0 })
                        : Binding(get: { model.draft.text }, set: { model.draft.text = $0 }),
                    prompt: model.isTakeOver ? "Answer the waiting step" : "Message",
                    focused: $editorFocused,
                    restoreCursor: model.isTakeOver ? nil : model.textCursor,
                    onCursorChanged: { offset, composing in
                        model.textCursorChanged(offset, composing: composing)
                    }
                )
                .frame(minHeight: 44)
                ComposerActionButtons(model: model)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(palette.color(.bgPanel))
        .fileImporter(
            isPresented: $showingFilePicker,
            allowedContentTypes: [.data],
            allowsMultipleSelection: true
        ) { result in
            if let urls = try? result.get() {
                for url in urls {
                    importFileURL(url)
                }
            }
        }
        .onChange(of: photoSelection) { items in
            for item in items {
                loadPhoto(item)
            }
            photoSelection = []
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

    private var attachmentMenu: some View {
        Menu {
            Button {
                showingFilePicker = true
            } label: {
                Label("Files", systemImage: "folder")
            }
            PhotosPicker(selection: $photoSelection, matching: .images) {
                Label("Photos", systemImage: "photo")
            }
            Button {
                pasteFromPasteboard()
            } label: {
                Label("Paste", systemImage: "doc.on.clipboard")
            }
        } label: {
            Image(systemName: "plus.circle.fill")
                .font(.title3)
                .frame(width: 44, height: 44)
        }
        .accessibilityLabel("Add attachment")
    }

    private func importFileURL(_ url: URL) {
        let accessing = url.startAccessingSecurityScopedResource()
        defer { if accessing { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else {
            return
        }
        model.addAttachment(name: url.lastPathComponent, data: data)
    }

    private func loadPhoto(_ item: PhotosPickerItem) {
        Task {
            if let data = try? await item.loadTransferable(type: Data.self) {
                let name = item.supportedContentTypes.first.map { ext in
                    "photo.\(ext.preferredFilenameExtension ?? "png")"
                } ?? "photo.png"
                model.addAttachment(name: name, data: data)
            }
        }
    }

    private func pasteFromPasteboard() {
        let pasteboard = UIPasteboard.general
        if let url = pasteboard.url, let data = try? Data(contentsOf: url) {
            model.addAttachment(name: url.lastPathComponent, data: data)
            return
        }
        if let image = pasteboard.image, let data = image.pngData() {
            model.addAttachment(name: "pasted.png", data: data)
        }
    }
}
