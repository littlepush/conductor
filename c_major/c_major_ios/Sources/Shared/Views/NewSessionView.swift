import PhotosUI
import SwiftUI

/// The blank-draft page (design §3.2 "新建会话", mobile M1/M2.4): workdir
/// picker sheet, the five selectors, attachments, and the send that creates
/// the session on first use. The last-selected memory fills the selectors
/// once when the page opens; first send creates the session.
struct NewSessionView: View {
    let server: ServerConnection
    let credential: PodiumCredential
    let draftStore: DraftStore
    let uploader: AttachmentUploader

    @Environment(\.dismiss) private var dismiss
    @StateObject private var composer: ComposerModel
    @StateObject private var model: NewSessionModel
    @State private var showingWorkdirPicker = false
    @State private var showingFilePicker = false
    @State private var photoSelection: [PhotosPickerItem] = []
    @State private var createdSessionID: String?

    @Environment(\.skinPalette) private var palette

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        draftStore: DraftStore,
        uploader: AttachmentUploader
    ) {
        self.server = server
        self.credential = credential
        self.draftStore = draftStore
        self.uploader = uploader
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
            composer: composer
        ))
    }

    var body: some View {
        Form {
            Section("Working directory") {
                Button {
                    showingWorkdirPicker = true
                } label: {
                    HStack {
                        Text(composer.draft.workdir.isEmpty ? "Pick a directory" : composer.draft.workdir)
                            .foregroundStyle(composer.draft.workdir.isEmpty ? palette.color(.textSecondary) : palette.color(.textPrimary))
                            .lineLimit(1)
                            .truncationMode(.head)
                        Spacer()
                        Image(systemName: "chevron.right")
                            .font(.caption)
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
                .buttonStyle(.plain)
            }
            Section("Input") {
                ComposerAttachmentRow(model: composer)
                attachmentMenu
                TextField("Message", text: Binding(
                    get: { composer.draft.text },
                    set: { composer.draft.text = $0 }
                ), axis: .vertical)
                .lineLimit(1...10)
            }
            Section {
                selectorRow
            } footer: {
                if composer.draft.template != nil {
                    Text("A template carries the provider and model — those pickers stay locked for this send.")
                }
            }
            if let error = model.loadError {
                Section {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.err))
                }
            }
            if let error = model.sendError {
                Section {
                    Label(error, systemImage: "exclamationmark.triangle.fill")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.err))
                }
            }
            Section {
                Button {
                    Task {
                        createdSessionID = await model.send()
                    }
                } label: {
                    if model.isSending {
                        ProgressView().frame(maxWidth: .infinity)
                    } else {
                        Label("Send", systemImage: "arrow.up.circle.fill")
                            .frame(maxWidth: .infinity)
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.isSending || !composer.draft.hasSendableContent || composer.draft.isUploading)
            } footer: {
                Text("The session is created with this first send.")
            }
        }
        .navigationTitle("New session")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .task {
            await model.loadPickers()
        }
        .onDisappear {
            composer.persistNow()
        }
        .sheet(isPresented: $showingWorkdirPicker) {
            WorkdirPickerView(server: server, credential: credential) { path in
                composer.draft.workdir = path
            }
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

    /// The five selectors in their fixed order; a selected template locks
    /// the rest (values stay in the draft but do not ride on this request).
    @ViewBuilder
    private var selectorRow: some View {
        Picker("TEMPLATE", selection: Binding(
            get: { composer.draft.template ?? "" },
            set: { composer.draft.template = $0.isEmpty ? nil : $0 }
        )) {
            Text("None").tag("")
            ForEach(composer.templates) { template in
                Text(template.name).tag(template.name)
            }
        }
        Picker("PROVIDER", selection: Binding(
            get: { composer.draft.template != nil ? "" : (composer.draft.provider ?? "") },
            set: { newValue in
                guard composer.draft.template == nil else { return }
                composer.draft.provider = newValue.isEmpty ? nil : newValue
                if newValue.isEmpty {
                    composer.draft.agent = nil
                    composer.draft.thoughtLevel = nil
                    composer.draft.model = nil
                }
            }
        )) {
            Text(composer.draft.template != nil ? "Locked" : "None").tag("")
            ForEach(composer.providers.filter { $0.ok }) { provider in
                Text(provider.provider).tag(provider.provider)
            }
        }
        .disabled(composer.draft.template != nil)
        Picker("AGENT", selection: Binding(
            get: { composer.draft.agent ?? "" },
            set: { composer.draft.agent = $0.isEmpty ? nil : $0 }
        )) {
            Text("Auto").tag("")
            ForEach(selectedProviderAgents) { agent in
                Text(agent.id).tag(agent.id)
            }
        }
        .disabled(composer.draft.provider == nil || composer.draft.template != nil)
        Picker("THOUGHT", selection: Binding(
            get: { composer.draft.thoughtLevel ?? "" },
            set: { composer.draft.thoughtLevel = $0.isEmpty ? nil : $0 }
        )) {
            Text("Default").tag("")
            ForEach(selectedProviderThoughtLevels) { level in
                Text(level.value).tag(level.value)
            }
        }
        .disabled(composer.draft.provider == nil || composer.draft.template != nil)
        Picker("MODEL", selection: Binding(
            get: { composer.draft.model ?? "" },
            set: { composer.draft.model = $0.isEmpty ? nil : $0 }
        )) {
            Text("Default").tag("")
            ForEach(selectedProviderModels) { entry in
                Text(entry.id).tag(entry.id)
            }
        }
        .disabled(composer.draft.provider == nil || composer.draft.template != nil)
        if composer.draft.template != nil {
            Toggle("AUTO CHOOSE", isOn: Binding(
                get: { composer.draft.autoChooseEnabled },
                set: { composer.draft.autoChooseEnabled = $0 }
            ))
        }
    }

    private var selectedProviderAgents: [ProviderMetadata.AgentEntry] {
        composer.providers.first { $0.provider == composer.draft.provider }?.primaryAgents ?? []
    }

    private var selectedProviderThoughtLevels: [ProviderMetadata.ThoughtLevelEntry] {
        composer.providers.first { $0.provider == composer.draft.provider }?.thoughtLevels ?? []
    }

    private var selectedProviderModels: [ProviderMetadata.ModelEntry] {
        composer.providers.first { $0.provider == composer.draft.provider }?.models ?? []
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
        } label: {
            Label("Add attachment", systemImage: "plus.circle")
                .font(.footnote)
        }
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
    let onChoose: (String) -> Void

    @Environment(\.dismiss) private var dismiss
    @StateObject private var browser: WorkdirBrowserModel

    @Environment(\.skinPalette) private var palette

    init(server: ServerConnection, credential: PodiumCredential, onChoose: @escaping (String) -> Void) {
        self.server = server
        self.credential = credential
        self.onChoose = onChoose
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        _browser = StateObject(wrappedValue: WorkdirBrowserModel(
            repository: SessionRepository(client: PodiumClient(baseURL: base, auth: credential, timeout: 10))
        ))
    }

    var body: some View {
        NavigationStack {
            List {
                if let parent = browser.parentPath {
                    Button {
                        Task { await browser.load(path: parent) }
                    } label: {
                        Label("Parent directory", systemImage: "arrow.up")
                            .font(.footnote)
                    }
                }
                ForEach(browser.entries) { entry in
                    Button {
                        Task { await browser.load(path: browser.path(forChild: entry)) }
                    } label: {
                        Label(entry.name, systemImage: "folder")
                    }
                }
                if browser.entries.isEmpty && !browser.isLoading {
                    Text("No sub-directories here.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
                if let error = browser.error {
                    Label(error, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.err))
                }
            }
            .overlay {
                if browser.isLoading {
                    ProgressView()
                }
            }
            .navigationTitle(
                browser.currentPath.isEmpty
                    ? "Home"
                    : ((browser.currentPath as NSString).lastPathComponent.isEmpty
                        ? browser.currentPath
                        : (browser.currentPath as NSString).lastPathComponent)
            )
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Use this directory") {
                        onChoose(browser.currentPath)
                        dismiss()
                    }
                    .disabled(browser.currentPath.isEmpty)
                }
            }
            .task {
                await browser.load(path: "")
            }
        }
    }
}

extension Notification.Name {
    /// Fired when a new session was created from the blank draft; the home
    /// screen opens its console and closes the draft page.
    static let openCreatedSession = Notification.Name("cmajor.openCreatedSession")
}
