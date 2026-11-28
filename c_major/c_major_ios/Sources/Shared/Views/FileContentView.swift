import SwiftUI

struct FileContentPageInput: Equatable, Hashable {
    let request: FileRequest
    let diffText: String?
}

struct FileContentInputTracker: Equatable {
    private(set) var receivedInput: FileContentPageInput?

    mutating func receive(_ input: FileContentPageInput) -> Bool {
        guard receivedInput != input else { return false }
        receivedInput = input
        return true
    }
}

/// The file content page (design §3.5): the content fills the available
/// width, the "Browse files" action pushes the standalone tree page, and the
/// bottom switch offers SOURCE / DIFF / PREVIEW for the modes the file
/// supports. Images render with native pinch zoom; downloads run with
/// progress and cancel, then hand the file to the system share sheet and
/// delete the temporary copy when the sheet closes.
struct FileContentView: View {
    /// How the "Browse files" action behaves (design §3.5 vs §3.3): the
    /// pushed page keeps the button (iPhone); the iPad file drawer already
    /// shows the tree beside the content, so it hides the button and the
    /// push destination.
    enum BrowseButtonStyle {
        case push
        case hidden
    }

    let server: ServerConnection
    let credential: PodiumCredential
    /// The target this page instance was created for. A re-created page
    /// (the iPad drawer handing over another file) carries a new value here;
    /// the load task below follows it and reconfigures the model.
    let request: FileRequest
    /// The unified diff shown in DIFF mode when opened from an edit tool.
    let diffText: String?
    /// Pushes another content page (markdown preview links, directory
    /// listings handing a file over). The absolute server path and an
    /// optional workdir context.
    let onOpenAbsolutePath: (String, String?) -> Void
    private let browseButtonStyle: BrowseButtonStyle

    @StateObject private var download: FileDownloadModel
    /// The page observes the model, so a finished load (or a mode switch)
    /// reaches the body. The model instance survives view re-creations of
    /// this identity; a changed target goes through `reconfigure`.
    @StateObject private var model: FileContentModel
    @State private var inputTracker = FileContentInputTracker()
    @State private var showingTree = false
    @State private var showingShare = false

    @Environment(\.skinPalette) private var palette

    private let client: PodiumClient

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        request: FileRequest,
        diffText: String?,
        onOpenAbsolutePath: @escaping (String, String?) -> Void,
        browseButtonStyle: BrowseButtonStyle = .push
    ) {
        self.server = server
        self.credential = credential
        self.request = request
        self.diffText = diffText
        self.onOpenAbsolutePath = onOpenAbsolutePath
        self.browseButtonStyle = browseButtonStyle
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let client = PodiumClient(baseURL: base, auth: credential, timeout: 30)
        self.client = client
        _model = StateObject(wrappedValue: FileContentModel(
            request: request, diffText: diffText, repository: SessionRepository(client: client)
        ))
        _download = StateObject(wrappedValue: FileDownloadModel())
    }

    var body: some View {
        VStack(spacing: 0) {
            if usesPushedLayout {
                Text(model.request.displayName)
                    .font(.title3.monospaced().weight(.semibold))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16)
                    .padding(.bottom, 20)
            }
            if !model.isDirectoryTarget, usesPushedLayout {
                Text(model.request.displayDirectory)
                    .font(.caption2.monospaced())
                    .foregroundStyle(palette.color(.textSecondary))
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            if usesPushedLayout, model.supportedModes.count > 1 {
                modeSwitch
            } else if !usesPushedLayout, !model.isDirectoryTarget {
                drawerControls
            }
            content
        }
        .navigationTitle(usesPushedLayout ? "" : model.request.displayName)
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbar {
            if browseButtonStyle == .push {
                ToolbarItem(placement: .topBarTrailing) {
                    // Attachments do not have a directory tree. Files opened
                    // from a tool row or file summary keep this route back to
                    // nearby files.
                    if !model.isAttachment {
                        Button {
                            showingTree = true
                        } label: {
                            Image(systemName: "folder")
                        }
                        .accessibilityLabel("Browse files")
                    }
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    startDownload()
                } label: {
                    Image(systemName: "square.and.arrow.up")
                }
                .disabled(download.isBusy || model.isDirectoryTarget)
                .accessibilityLabel("Download and share the file")
            }
        }
        .task(id: pageInput) {
            // A task can start again when the tree page is popped. Only a
            // changed input from the parent replaces the file picked inside
            // this page.
            let changedInput = inputTracker.receive(pageInput)
            if changedInput {
                model.reconfigure(to: request, newDiffText: diffText)
            }
            if changedInput || model.phase == .loading {
                await model.load()
            }
        }
        .modifier(TreeDestinationModifier(
            showingTree: $showingTree,
            enabled: browseButtonStyle == .push,
            client: client,
            request: model.request,
            onSelect: { picked in
                showingTree = false
                switchTo(picked, diffText: nil)
            }
        ))
        .sheet(isPresented: $showingShare) {
            if case .finished(let url) = download.phase {
                ShareSheet(items: [url]) {
                    download.cleanupAfterShare()
                }
            }
        }
        .onChange(of: download.phase) { phase in
            if case .finished = phase {
                showingShare = true
            }
        }
    }

    /// Shows another target in this page: the tree picker and the directory
    /// listing hand files over directly (the task id cannot see these —
    /// they are not init parameters), so the reload runs here.
    private func switchTo(_ picked: FileRequest, diffText: String?) {
        model.reconfigure(to: picked, newDiffText: diffText)
        Task { await model.load() }
    }

    private var pageInput: FileContentPageInput {
        FileContentPageInput(request: request, diffText: diffText)
    }

    // MARK: - Content

    @ViewBuilder
    private var content: some View {
        switch model.phase {
        case .loading:
            VStack(spacing: 10) {
                ProgressView()
                Text("Loading the file")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        case .failed(let message):
            failedView(message)
        case .loaded:
            loadedContent
        }
    }

    private var loadedContent: some View {
        Group {
            if model.isDirectoryTarget {
                FileTreeListView(
                    repository: SessionRepository(client: client),
                    request: model.request,
                    onSelect: { picked in
                        switchTo(picked, diffText: nil)
                    },
                    onOpenAbsolutePath: onOpenAbsolutePath
                )
            } else if model.isImage {
                if let image = model.image {
                    ZoomableImageView(image: image)
                        .ignoresSafeArea(edges: .bottom)
                } else {
                    Text("This file cannot be shown as a picture.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            } else if case .attachment = model.request.source {
                attachmentCard
            } else {
                textContent
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .overlay(alignment: .bottom) {
            downloadBar
        }
    }

    /// Attachment cards: the upload directory endpoint serves raw bytes but
    /// no text preview, so non-image attachments show a download card.
    private var attachmentCard: some View {
        VStack(spacing: 12) {
            Image(systemName: "paperclip")
                .font(.largeTitle)
                .foregroundStyle(palette.color(.textSecondary))
            Text(model.request.displayName)
                .font(.subheadline.weight(.medium))
                .multilineTextAlignment(.center)
            Button {
                startDownload()
            } label: {
                Label("Download", systemImage: "square.and.arrow.down")
            }
            .buttonStyle(.borderedProminent)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    @ViewBuilder
    private var textContent: some View {
        switch model.mode {
        case .source:
            sourceView
        case .diff:
            DiffTextView(diffText: model.diffText ?? "")
        case .preview:
            MarkdownPreviewView(text: model.textContent?.content ?? "", onOpenLink: handlePreviewLink)
        }
    }

    private var sourceView: some View {
        Group {
            if let content = model.textContent {
                if content.binary {
                    VStack(spacing: 12) {
                        Image(systemName: "doc")
                            .font(.largeTitle)
                            .foregroundStyle(palette.color(.textSecondary))
                        Text("Binary file — no text preview. Download to open it elsewhere.")
                            .font(.footnote)
                            .foregroundStyle(palette.color(.textSecondary))
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    NumberedSourceView(text: content.content ?? "")
                    if content.truncated {
                        Label("The file is longer than the preview limit (2 MiB). Download for the full content.", systemImage: "scissors")
                            .font(.caption)
                            .foregroundStyle(palette.color(.warn))
                            .padding(.horizontal)
                            .padding(.bottom, 6)
                    }
                }
            } else {
                Text("This file has no readable text.")
                    .font(.footnote)
                    .foregroundStyle(palette.color(.textSecondary))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    /// Markdown preview links: file-shaped hrefs push another content page;
    /// everything else keeps the system behavior.
    private func handlePreviewLink(_ url: URL) {
        if let path = FileTargets.filePathFromHref(url.absoluteString) {
            onOpenAbsolutePath(path, workdirForLinks)
        }
    }

    /// The workdir context handed to link-opened pages, so a link into the
    /// session workdir still binds to the session endpoints.
    private var workdirForLinks: String? {
        if case .workdir(let sessionID, let root) = model.request.source {
            return sessionID != nil ? root : nil
        }
        return nil
    }

    private func failedView(_ message: String) -> some View {
        VStack(spacing: 10) {
            Label(message, systemImage: "exclamationmark.triangle")
                .font(.footnote)
                .foregroundStyle(palette.color(.err))
                .multilineTextAlignment(.center)
            CampusButton(title: "Retry", systemImage: "arrow.clockwise") {
                Task { await model.load() }
            }
        }
        .padding()
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    // MARK: - Modes and download

    private var modeSwitch: some View {
        Picker("View", selection: $model.mode) {
            ForEach(model.supportedModes, id: \.self) { mode in
                Text(mode.rawValue).tag(mode)
            }
        }
        .pickerStyle(.segmented)
        .frame(maxWidth: 360)
        .padding(.horizontal, 20)
        .padding(.top, 12)
        .padding(.bottom, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(palette.color(.contentBackground))
    }

    private var drawerControls: some View {
        HStack(spacing: 12) {
            if model.supportedModes.count > 1 {
                Picker("View", selection: $model.mode) {
                    ForEach(model.supportedModes, id: \.self) { mode in
                        Text(mode.rawValue).tag(mode)
                    }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 230)
            }
            Spacer()
            Button {
                startDownload()
            } label: {
                Image(systemName: "square.and.arrow.down")
                    .frame(width: 44, height: 44)
            }
            .disabled(download.isBusy)
            .accessibilityLabel("Download and share the file")
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(palette.color(.contentBackground))
    }

    private var usesPushedLayout: Bool {
        if case .push = browseButtonStyle { return true }
        return false
    }

    /// The download controls: progress while running, cancel while running,
    /// a share-triggering download button otherwise. Failures surface right
    /// above the bar; the original page and the retry stay available.
    @ViewBuilder
    private var downloadBar: some View {
        switch download.phase {
        case .idle, .finished:
            EmptyView()
        case .failed(let message):
            VStack(spacing: 6) {
                Label(message, systemImage: "exclamationmark.triangle")
                    .font(.caption)
                    .foregroundStyle(palette.color(.err))
                    .fixedSize(horizontal: false, vertical: true)
                CampusButton(title: "Retry", systemImage: "arrow.clockwise") {
                    startDownload()
                }
            }
            .padding(.horizontal)
            .padding(.vertical, 8)
            .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 12))
            .padding(.horizontal)
            .padding(.bottom, 8)
        case .downloading(let fraction):
            HStack(spacing: 12) {
                ProgressView(value: min(max(fraction, 0), 1))
                CampusButton(title: "Cancel", systemImage: "xmark", style: .quiet) {
                    download.cancel()
                }
            }
            .padding(.horizontal)
            .padding(.vertical, 8)
            .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 12))
            .padding(.horizontal)
            .padding(.bottom, 8)
        }
    }

    private func startDownload() {
        guard let request = SessionRepository(client: client).downloadRequest(model.request) else {
            return
        }
        download.start(request: request, fallbackName: model.request.displayName)
    }
}
/// Monospaced source with a stable line-number column. The text scrolls in
/// both directions as one unit, so numbers and source never drift apart.
///
/// Render caps (issue #315): the server serves text previews up to 2 MiB,
/// and a minified JSON or a one-line log of that size freezes text shaping
/// on the main thread. Lines beyond the cap and over-long single lines are
/// cut for display; the download keeps serving the full file.
struct NumberedSourceView: View {
    static let renderedLineLimit = 2_000
    static let renderedLineLengthLimit = 2_000

    let text: String

    /// The capped, display-ready rows (visible to tests).
    private(set) var displayLines: [String]
    private let totalLineCount: Int
    private let truncatedLineCount: Int

    @Environment(\.skinPalette) private var palette

    init(text: String) {
        self.text = text
        let all = text.components(separatedBy: "\n")
        totalLineCount = all.count
        var truncated = 0
        displayLines = all.prefix(Self.renderedLineLimit).map { line in
            guard line.count > Self.renderedLineLengthLimit else { return line }
            truncated += 1
            return String(line.prefix(Self.renderedLineLengthLimit))
                + " … line cut for display (\(line.count) characters total)"
        }
        truncatedLineCount = truncated
    }

    var body: some View {
        GeometryReader { geometry in
            ScrollView([.horizontal, .vertical]) {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(displayLines.enumerated()), id: \.offset) { index, line in
                        HStack(alignment: .top, spacing: 12) {
                            Text("\(index + 1)")
                                .foregroundStyle(palette.color(.textDim))
                                .frame(minWidth: numberWidth, alignment: .trailing)
                            Text(line.isEmpty ? " " : line)
                                .foregroundStyle(palette.color(.textPrimary))
                                .textSelection(.enabled)
                        }
                        .font(.system(size: 12, weight: .regular, design: .monospaced))
                        .frame(minHeight: 26, alignment: .leading)
                    }
                    if totalLineCount > Self.renderedLineLimit || truncatedLineCount > 0 {
                        VStack(alignment: .leading, spacing: 4) {
                            if totalLineCount > Self.renderedLineLimit {
                                Label(
                                    "Showing the first \(Self.renderedLineLimit) of \(totalLineCount) lines. Download for the full file.",
                                    systemImage: "scissors"
                                )
                            }
                            if truncatedLineCount > 0 {
                                Label(
                                    "\(truncatedLineCount) line(s) longer than \(Self.renderedLineLengthLimit) characters were cut for display.",
                                    systemImage: "scissors"
                                )
                            }
                        }
                        .font(.caption)
                        .foregroundStyle(palette.color(.warn))
                        .padding(.top, 8)
                    }
                }
                .frame(
                    minWidth: max(0, geometry.size.width - 32),
                    alignment: .leading
                )
                .padding(16)
            }
        }
        .background(palette.color(.bgInset), in: RoundedRectangle(cornerRadius: 8))
        .padding(.horizontal, 16)
        .padding(.bottom, 16)
    }

    private var numberWidth: CGFloat {
        CGFloat(max(2, String(totalLineCount).count) * 8)
    }
}

/// Adds the standalone tree only to pushed file pages. The iPad drawer
/// already displays the tree beside the file content.
private struct TreeDestinationModifier: ViewModifier {
    @Binding var showingTree: Bool
    let enabled: Bool
    let client: PodiumClient
    let request: FileRequest
    let onSelect: (FileRequest) -> Void

    func body(content: Content) -> some View {
        if enabled {
            content.navigationDestination(isPresented: $showingTree) {
                FileTreePage(
                    repository: SessionRepository(client: client),
                    request: request,
                    onSelect: onSelect
                )
            }
        } else {
            content
        }
    }
}
