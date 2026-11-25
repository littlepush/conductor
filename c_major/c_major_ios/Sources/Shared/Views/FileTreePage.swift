import SwiftUI

/// The standalone file tree page (design §3.5): pushed from the content
/// page's "Browse files" action. The tree never shares the screen with the
/// content — picking a file hands it back to the content page, which
/// replaces its file and pops this page. Browsing cannot go above the
/// request's root (api.md §13.3/§13.6 containment), matching the design's
/// "outside roots cannot go up a level".
struct FileTreePage: View {
    let repository: SessionRepository
    /// The browsing root: session-level requests browse the session workdir,
    /// workdir-level requests browse that directory (no upward navigation).
    let request: FileRequest
    let onSelect: (FileRequest) -> Void

    var body: some View {
        FileTreeListView(
            repository: repository,
            request: request,
            initialPath: FileTreePath.startingDirectory(for: request),
            onSelect: onSelect,
            onOpenAbsolutePath: { _, _ in }
        )
        .navigationTitle(title)
        .navigationBarTitleDisplayModeOnPhone(.inline)
    }

    private var title: String {
        switch request.source {
        case .workdir(_, let root):
            let rootName = FileTargets.basename(root)
            return rootName.isEmpty ? "Files" : rootName
        case .attachment:
            return "Attachments"
        }
    }
}

/// The directory listing engine shared by the standalone tree page and the
/// content page's directory view. Shows one directory level; directories
/// descend in place, files call `onSelect`, and the parent chip walks back
/// up toward the root (never above it).
struct FileTreeListView: View {
    let repository: SessionRepository
    let request: FileRequest
    let onSelect: (FileRequest) -> Void
    /// Absolute-path opener for markdown directory listings; unused by the
    /// plain tree but kept so both hosts render identically.
    let onOpenAbsolutePath: (String, String?) -> Void

    @State private var currentPath: String
    @State private var listing: FSBrowseResponse?
    @State private var loadError: String?
    @State private var loading = false

    @Environment(\.skinPalette) private var palette

    init(
        repository: SessionRepository,
        request: FileRequest,
        initialPath: String = "",
        onSelect: @escaping (FileRequest) -> Void,
        onOpenAbsolutePath: @escaping (String, String?) -> Void
    ) {
        self.repository = repository
        self.request = request
        self.onSelect = onSelect
        self.onOpenAbsolutePath = onOpenAbsolutePath
        _currentPath = State(initialValue: initialPath)
    }

    var body: some View {
        List {
            if !currentPath.isEmpty {
                parentRow
            }
            if let listing {
                if listing.entries.isEmpty {
                    Text("This directory is empty.")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.textSecondary))
                }
                ForEach(listing.entries) { entry in
                    row(entry)
                }
                if listing.truncated {
                    Label("This directory has more entries than the server lists (2000 limit).", systemImage: "tray.full")
                        .font(.caption)
                        .foregroundStyle(palette.color(.warn))
                }
            } else if let loadError {
                // The load stays failed until the user retries — the retry
                // keeps the current path so the failure is repeatable in
                // place (design: failures keep the page and the action).
                VStack(alignment: .leading, spacing: 8) {
                    Label(loadError, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(palette.color(.err))
                    Button("Retry") {
                        Task { await load() }
                    }
                    .buttonStyle(.bordered)
                }
            } else if loading {
                HStack {
                    Spacer()
                    ProgressView()
                    Spacer()
                }
            }
        }
        .listStyle(.plain)
        .task(id: currentPath) {
            await load()
        }
        .overlay(alignment: .bottom) {
            pathChip
        }
    }

    /// The current path relative to the root, for orientation under long
    /// paths.
    private var pathChip: some View {
        Group {
            if !currentPath.isEmpty {
                Text(currentPath)
                    .font(.caption2.monospaced())
                    .lineLimit(1)
                    .truncationMode(.head)
                    .foregroundStyle(palette.color(.textSecondary))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 6)
                    .background(.thinMaterial, in: Capsule())
                    .padding(.bottom, 8)
            }
        }
    }

    private var parentRow: some View {
        Button {
            currentPath = listing?.parent ?? parentPath(currentPath)
        } label: {
            Label("Parent directory", systemImage: "arrow.turn.up.left")
                .font(.subheadline)
        }
    }

    @ViewBuilder
    private func row(_ entry: FSBrowseResponse.Entry) -> some View {
        if entry.isDirectory {
            Button {
                currentPath = currentPath.isEmpty ? entry.name : "\(currentPath)/\(entry.name)"
            } label: {
                Label(entry.name, systemImage: "folder")
                    .font(.subheadline)
            }
        } else {
            Button {
                onSelect(pick(entry))
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: icon(for: entry.name))
                        .foregroundStyle(palette.color(.textSecondary))
                        .font(.subheadline)
                    Text(entry.name)
                        .font(.subheadline)
                    Spacer()
                    if let size = entry.size {
                        Text(ByteCountFormatter.string(fromByteCount: Int64(size), countStyle: .file))
                            .font(.caption)
                            .foregroundStyle(palette.color(.textSecondary))
                    }
                }
            }
        }
    }

    /// The picked file request: same root, the file's path relative to it.
    private func pick(_ entry: FSBrowseResponse.Entry) -> FileRequest {
        let relative = currentPath.isEmpty ? entry.name : "\(currentPath)/\(entry.name)"
        switch request.source {
        case .workdir(let sessionID, let root):
            return FileRequest(
                source: .workdir(sessionID: sessionID, root: root),
                relativePath: relative,
                displayName: entry.name
            )
        case .attachment:
            return request
        }
    }

    private func icon(for name: String) -> String {
        if FSImages.isImageFile(name) { return "photo" }
        if FSImages.isMarkdownFile(name) { return "doc.richtext" }
        return "doc.text"
    }

    private func parentPath(_ path: String) -> String {
        guard let slash = path.lastIndex(of: "/") else { return "" }
        return String(path[..<slash])
    }

    private func load() async {
        loading = true
        loadError = nil
        do {
            listing = try await repository.browseFiles(request, path: currentPath)
        } catch {
            listing = nil
            loadError = (error as? LocalizedError)?.errorDescription ?? "Listing the directory failed."
        }
        loading = false
    }
}

enum FileTreePath {
    static func startingDirectory(for request: FileRequest) -> String {
        var path = request.relativePath
        guard !path.isEmpty else { return "" }

        let targetsDirectory = path.hasSuffix("/")
        while path.hasSuffix("/") {
            path.removeLast()
        }
        guard !path.isEmpty else { return "" }
        if targetsDirectory { return path }

        let directory = (path as NSString).deletingLastPathComponent
        return directory == "." ? "" : directory
    }
}
