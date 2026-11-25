import PhotosUI
import SwiftUI

/// The blank-draft page: working-directory picker, message options,
/// attachments, and the first message that creates the session. The most
/// recent selections fill the options once when the page opens.
struct NewSessionView: View {
    let server: ServerConnection
    let credential: PodiumCredential
    let draftStore: DraftStore
    let recentWorkdirs: RecentWorkdirStore
    let uploader: AttachmentUploader
    var onCancel: (() -> Void)?

    @Environment(\.dismiss) private var dismiss
    @StateObject private var composer: ComposerModel
    @StateObject private var model: NewSessionModel
    @State private var showingWorkdirPicker = false
    @State private var showingFilePicker = false
    @State private var showingAttachments = false
    @State private var photoSelection: [PhotosPickerItem] = []
    @State private var createdSessionID: String?
    @State private var editorFocused = false

    @Environment(\.skinPalette) private var palette

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        draftStore: DraftStore,
        recentWorkdirs: RecentWorkdirStore,
        uploader: AttachmentUploader,
        onCancel: (() -> Void)? = nil
    ) {
        self.server = server
        self.credential = credential
        self.draftStore = draftStore
        self.recentWorkdirs = recentWorkdirs
        self.uploader = uploader
        self.onCancel = onCancel
        let composer = ComposerModel(
            server: server,
            credential: credential,
            sessionKey: DraftStore.blankKey,
            draftStore: draftStore,
            uploader: uploader,
            console: nil
        )
        _composer = StateObject(wrappedValue: composer)
        _model = StateObject(wrappedValue: NewSessionModel(
            server: server,
            credential: credential,
            draftStore: draftStore,
            recentWorkdirs: recentWorkdirs,
            composer: composer
        ))
    }

    var body: some View {
        GeometryReader { geometry in
            ScrollView {
                if geometry.size.width >= 700 {
                    padContent
                } else {
                    phoneContent
                }
            }
            .scrollIndicators(.hidden)
        }
        .background(palette.color(.contentBackground).ignoresSafeArea())
        .navigationBarHidden(true)
        .task {
            await model.loadPickers()
        }
        .onDisappear {
            if createdSessionID == nil {
                composer.persistNow()
            }
        }
        .sheet(isPresented: $showingWorkdirPicker) {
            WorkdirPickerView(
                server: server,
                credential: credential,
                initialPath: composer.draft.workdir,
                recentPaths: recentWorkdirs.paths(for: server.id)
            ) { path in
                composer.draft.workdir = path
            }
        }
        .popover(isPresented: $showingAttachments, arrowEdge: .bottom) {
            ComposerAttachmentList(
                model: composer,
                onAddFiles: {
                    showingAttachments = false
                    showingFilePicker = true
                },
                onClose: { showingAttachments = false }
            )
            .frame(idealWidth: 420, idealHeight: 430)
            .presentationDetents([.medium, .large])
        }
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
                Task {
                    if let data = try? await item.loadTransferable(type: Data.self) {
                        composer.addAttachment(name: "photo.png", data: data)
                    }
                }
            }
            photoSelection = []
        }
        .onChange(of: createdSessionID) { sessionID in
            guard let sessionID else { return }
            // Hand over to the console of the freshly created session.
            NotificationCenter.default.post(
                name: .openCreatedSession, object: nil,
                userInfo: ["sessionID": sessionID]
            )
            dismiss()
        }
    }

    private var phoneContent: some View {
        VStack(alignment: .leading, spacing: 16) {
            phoneHeader
            directoryField
            MessageOptionsView(model: composer, showsTitle: true, showsHelpText: false)
            messageSection
            statusMessages
            sendExplanation
            phoneSendButton
        }
        .padding(.horizontal, 16)
        .padding(.top, 0)
        .padding(.bottom, 18)
    }

    private var phoneHeader: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Button(action: cancel) {
                    Image(systemName: "chevron.left")
                        .font(.system(size: 17, weight: .medium))
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Back to sessions")
                Spacer()
                Text(server.displayName)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(palette.color(.secondaryText))
            }
            Text("Working directory")
                .font(.system(size: 22, weight: .semibold))
                .foregroundStyle(palette.color(.primaryText))
        }
    }

    private var padContent: some View {
        VStack(alignment: .leading, spacing: 24) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 10) {
                    Text("\(server.name)   /   Sessions")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(palette.color(.secondaryText))
                    Text("New session")
                        .font(.system(size: 22, weight: .semibold))
                        .foregroundStyle(palette.color(.primaryText))
                }
                Spacer()
                if let onCancel {
                    Button(action: onCancel) {
                        Image(systemName: "xmark")
                            .frame(width: 44, height: 44)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Close new session")
                }
            }
            HStack(alignment: .top, spacing: 38) {
                VStack(alignment: .leading, spacing: 28) {
                    directoryField
                    messageSection
                        .frame(height: 200)
                    statusMessages
                    sendExplanation
                    padSendButton
                        .frame(maxWidth: 180, alignment: .trailing)
                        .frame(maxWidth: .infinity, alignment: .trailing)
                }
                .frame(maxWidth: 390)
                MessageOptionsView(model: composer, showsTitle: true, showsHelpText: false)
                    .padding(24)
                    .frame(maxWidth: 520, minHeight: 500, alignment: .top)
                    .background(
                        palette.color(.navigationBackground),
                        in: RoundedRectangle(cornerRadius: 14)
                    )
            }
        }
        .frame(maxWidth: 950, alignment: .topLeading)
        .padding(.horizontal, 26)
        .padding(.vertical, 28)
        .frame(maxWidth: .infinity, alignment: .top)
    }

    private var directoryField: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("Working directory")
                .font(.system(size: 11))
                .foregroundStyle(palette.color(.secondaryText))
            Button {
                showingWorkdirPicker = true
            } label: {
                HStack(spacing: 8) {
                    Text(composer.draft.workdir.isEmpty ? "Pick a directory" : composer.draft.workdir)
                        .font(.system(size: 13, design: .monospaced))
                        .foregroundStyle(composer.draft.workdir.isEmpty
                            ? palette.color(.secondaryText)
                            : palette.color(.fieldText))
                        .lineLimit(1)
                        .truncationMode(.head)
                    Spacer()
                    Image(systemName: "chevron.down")
                        .font(.system(size: 10))
                }
                .padding(.horizontal, 12)
                .frame(minHeight: 40)
                .background(
                    palette.color(.fieldBackground),
                    in: RoundedRectangle(cornerRadius: 7)
                )
            }
            .buttonStyle(.plain)
        }
    }

    private var messageSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("First message")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(palette.color(.primaryText))
            ComposerSkillMenu(model: composer)
            VStack(alignment: .leading, spacing: 0) {
                ComposerTextView(
                    text: Binding(
                        get: { composer.draft.text },
                        set: { composer.draft.text = $0 }
                    ),
                    prompt: "Describe the task",
                    focused: $editorFocused,
                    restoreCursor: composer.textCursor,
                    onCursorChanged: { offset, composing in
                        composer.textCursorChanged(offset, composing: composing)
                    }
                )
                .frame(minHeight: 58)
                HStack(spacing: 8) {
                    attachmentMenu
                    Button {
                        insertSlash()
                    } label: {
                        Text("/")
                            .font(.system(size: 18, design: .monospaced))
                            .frame(width: 44, height: 44)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.color(.secondaryText))
                    .accessibilityLabel("Insert a skill command")
                    Spacer()
                }
            }
            .padding(.horizontal, 4)
            .background(
                palette.color(.fieldBackground),
                in: RoundedRectangle(cornerRadius: 10)
            )
        }
    }

    @ViewBuilder
    private var statusMessages: some View {
        if let error = model.loadError {
            Label(error, systemImage: "exclamationmark.triangle")
                .font(.system(size: 12))
                .foregroundStyle(palette.color(.failure))
        }
        if let error = model.sendError {
            Label(error, systemImage: "exclamationmark.triangle.fill")
                .font(.system(size: 12))
                .foregroundStyle(palette.color(.failure))
        }
        if let error = composer.uploadError {
            Label(error, systemImage: "paperclip")
                .font(.system(size: 12))
                .foregroundStyle(palette.color(.failure))
        }
    }

    private var sendExplanation: some View {
        Text("Sending the first message creates the session.")
            .font(.system(size: 12))
            .foregroundStyle(palette.color(.secondaryText))
            .frame(maxWidth: .infinity, alignment: .center)
    }

    private var phoneSendButton: some View {
        HStack {
            Spacer()
            Button {
                send()
            } label: {
                Group {
                    if model.isSending {
                        ProgressView()
                    } else {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 19, weight: .medium))
                    }
                }
                .foregroundStyle(palette.color(.primaryActionText))
                .frame(width: 48, height: 48)
                .background(palette.color(.primaryActionBottom), in: Circle())
            }
            .buttonStyle(.plain)
            .disabled(!canSend)
            .opacity(canSend ? 1 : 0.5)
            .accessibilityLabel("Send first message")
        }
    }

    private var padSendButton: some View {
        Button {
            send()
        } label: {
            Group {
                if model.isSending {
                    ProgressView()
                } else {
                    Text("Send")
                        .font(.system(size: 14, weight: .medium))
                }
            }
            .foregroundStyle(palette.color(.primaryActionText))
            .frame(maxWidth: .infinity, minHeight: 44)
            .background(
                palette.color(.primaryActionBottom),
                in: RoundedRectangle(cornerRadius: 8)
            )
        }
        .buttonStyle(.plain)
        .disabled(!canSend)
        .opacity(canSend ? 1 : 0.5)
    }

    private func send() {
        Task {
            createdSessionID = await model.send()
        }
    }

    private func cancel() {
        if let onCancel {
            onCancel()
        } else {
            dismiss()
        }
    }

    private var canSend: Bool {
        !model.isSending
            && composer.draft.hasSendableContent
            && !composer.draft.isUploading
            && !composer.draft.workdir.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && (composer.draft.template != nil || composer.draft.provider != nil)
    }

    @ViewBuilder
    private var attachmentMenu: some View {
        if composer.draft.attachments.isEmpty {
            Menu {
                Button {
                    showingFilePicker = true
                } label: {
                    Label("Files", systemImage: "folder")
                }
                PhotosPicker(selection: $photoSelection, matching: .images) {
                    Label("Photos", systemImage: "photo")
                }
            } label: {
                Image(systemName: "paperclip")
                    .font(.system(size: 16))
                    .frame(width: 44, height: 44)
            }
            .accessibilityLabel("Add attachment")
        } else {
            Button {
                showingAttachments = true
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "paperclip")
                    Text("\(composer.draft.attachments.count)")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                }
                .frame(minWidth: 44, minHeight: 44)
            }
            .buttonStyle(.plain)
            .foregroundStyle(palette.color(.activeText))
            .accessibilityLabel("Show \(composer.draft.attachments.count) attachments")
        }
    }

    private func insertSlash() {
        let cursor = composer.draft.cursor ?? (composer.draft.text as NSString).length
        let text = composer.draft.text as NSString
        composer.draft.text = text.replacingCharacters(in: NSRange(location: cursor, length: 0), with: "/")
        composer.textCursorChanged(cursor + 1, composing: false)
        editorFocused = true
    }

    private func importFileURL(_ url: URL) {
        let accessing = url.startAccessingSecurityScopedResource()
        defer { if accessing { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else {
            return
        }
        composer.addAttachment(name: url.lastPathComponent, data: data)
    }
}

/// The workdir picker sheet: server directory completion (api.md §13.5),
/// one level per tap; "Use this directory" hands the normalized path back.
struct WorkdirPickerView: View {
    let server: ServerConnection
    let credential: PodiumCredential
    let recentPaths: [String]
    let onChoose: (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @StateObject private var browser: WorkdirBrowserModel
    @State private var pathText: String
    @FocusState private var pathFocused: Bool

    @Environment(\.skinPalette) private var palette

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        initialPath: String,
        recentPaths: [String],
        onChoose: @escaping (String) -> Void
    ) {
        self.server = server
        self.credential = credential
        self.recentPaths = recentPaths
        self.onChoose = onChoose
        _pathText = State(initialValue: initialPath)
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        _browser = StateObject(wrappedValue: WorkdirBrowserModel(
            repository: SessionRepository(client: PodiumClient(baseURL: base, auth: credential, timeout: 10))
        ))
    }

    var body: some View {
        NavigationStack {
            VStack(alignment: .leading, spacing: 0) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Path")
                        .font(.system(size: 11))
                        .foregroundStyle(palette.color(.secondaryText))
                    HStack(spacing: 8) {
                        TextField("~/projects/conductor", text: $pathText)
                            .font(.system(size: 14, design: .monospaced))
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($pathFocused)
                            .submitLabel(.done)
                        Image(systemName: "chevron.up.chevron.down")
                            .font(.system(size: 10))
                            .foregroundStyle(palette.color(.secondaryText))
                    }
                    .padding(.horizontal, 12)
                    .frame(minHeight: 48)
                    .background(
                        palette.color(.fieldBackground),
                        in: RoundedRectangle(cornerRadius: 10)
                    )
                    .overlay {
                        RoundedRectangle(cornerRadius: 10)
                            .stroke(palette.color(.borderStrong), lineWidth: 1)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 22)

                Text("Suggested directories")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(palette.color(.primaryText))
                    .padding(.horizontal, 16)
                    .padding(.top, 46)
                    .padding(.bottom, 14)

                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(visibleSuggestions, id: \.self) { path in
                            Button {
                                pathText = path
                                pathFocused = true
                            } label: {
                                HStack(spacing: 10) {
                                    Image(systemName: "folder")
                                        .font(.system(size: 12))
                                        .foregroundStyle(palette.color(.secondaryText))
                                    Text(path)
                                        .font(.system(size: 13, weight: .medium, design: .monospaced))
                                        .foregroundStyle(palette.color(.primaryText))
                                        .lineLimit(1)
                                        .truncationMode(.middle)
                                    Spacer()
                                    Image(systemName: "chevron.right")
                                        .font(.system(size: 10))
                                        .foregroundStyle(palette.color(.secondaryText))
                                }
                                .frame(minHeight: 48)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                        if visibleSuggestions.isEmpty, !browser.isLoading, browser.error == nil {
                            Text(pathText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                ? "Enter a path to see directory suggestions."
                                : "No matching directories.")
                                .font(.system(size: 12))
                                .foregroundStyle(palette.color(.secondaryText))
                                .frame(maxWidth: .infinity, minHeight: 64, alignment: .leading)
                        }
                        if let error = browser.error {
                            Label(error, systemImage: "exclamationmark.triangle")
                                .font(.system(size: 12))
                                .foregroundStyle(palette.color(.failure))
                                .frame(maxWidth: .infinity, minHeight: 64, alignment: .leading)
                        }
                    }
                    .padding(.horizontal, 16)
                }
                .scrollIndicators(.hidden)
            }
            .overlay {
                if browser.isLoading {
                    ProgressView()
                }
            }
            .navigationTitle("Working directory")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
            }
            .safeAreaInset(edge: .bottom) {
                Button {
                    onChoose(pathText.trimmingCharacters(in: .whitespacesAndNewlines))
                    dismiss()
                } label: {
                    Label("Use this directory", systemImage: "folder")
                        .font(.system(size: 15, weight: .medium))
                        .frame(maxWidth: .infinity, minHeight: 48)
                        .background(
                            palette.color(.fieldBackground),
                            in: RoundedRectangle(cornerRadius: 24)
                        )
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.color(.primaryText))
                .disabled(pathText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .opacity(pathText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? 0.5 : 1)
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .background(palette.color(.contentBackground))
            }
            .task(id: pathText) {
                do {
                    try await Task.sleep(nanoseconds: 180_000_000)
                } catch {
                    return
                }
                await browser.complete(input: pathText)
            }
        }
    }

    private var visibleSuggestions: [String] {
        let typed = pathText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard typed.isEmpty else { return browser.suggestions }
        return Array((recentPaths + browser.suggestions).uniqued().prefix(RecentWorkdirStore.limit))
    }
}

private extension Sequence where Element: Hashable {
    func uniqued() -> [Element] {
        var seen: Set<Element> = []
        return filter { seen.insert($0).inserted }
    }
}

extension Notification.Name {
    /// Fired when a new session was created from the blank draft; the home
    /// screen opens its console and closes the draft page.
    static let openCreatedSession = Notification.Name("cmajor.openCreatedSession")
}
