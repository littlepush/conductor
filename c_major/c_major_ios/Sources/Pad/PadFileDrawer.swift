import SwiftUI

/// One file the shell's drawer should show: the target plus the diff text
/// when the entry was an edit tool call.
struct PadFileDrawerTarget: Equatable {
    let request: FileRequest
    let diffText: String?
}

/// The file drawer (web S2.6): a full-height panel that covers from the
/// right edge at 720 pt over a soft scrim, with the file tree and the
/// content on the same screen. Opening or closing leaves the three columns
/// and their reading positions untouched — the drawer is an overlay, not a
/// layout column.
struct PadFileDrawer: View {
    let server: ServerConnection
    let credential: PodiumCredential
    let target: PadFileDrawerTarget
    let shellWidth: CGFloat
    let onClose: () -> Void

    /// The target the content pane shows; the tree hands picked files here.
    @State private var contentTarget: PadFileDrawerTarget
    @State private var treeRoot: FileRequest
    /// The active skin, handed over explicitly by the shell — the drawer is
    /// an overlay created outside the shell's subtree, so it cannot rely on
    /// an environment value (web S2.6: the drawer paints with the skin).
    let palette: SkinPalette

    init(
        server: ServerConnection,
        credential: PodiumCredential,
        target: PadFileDrawerTarget,
        palette: SkinPalette,
        shellWidth: CGFloat,
        onClose: @escaping () -> Void
    ) {
        self.server = server
        self.credential = credential
        self.target = target
        self.palette = palette
        self.shellWidth = shellWidth
        self.onClose = onClose
        _contentTarget = State(initialValue: target)
        _treeRoot = State(initialValue: FileDrawerTreeRoot.root(for: target.request))
    }

    var body: some View {
        ZStack(alignment: .trailing) {
            // Soft scrim (web: scrim-soft); tapping it closes.
            Color.black.opacity(0.18)
                .ignoresSafeArea()
                .onTapGesture {
                    onClose()
                }
                .accessibilityLabel("Close the file drawer")
            panel
        }
    }

    private var panel: some View {
        let width = PadShellMetrics.fileDrawerWidth(shellWidth: shellWidth)
        return HStack(spacing: 0) {
            if showTree {
                treeColumn
                Divider()
            }
            contentColumn
        }
        .frame(width: width)
        .background(palette.color(.bgElevated))
        .transition(.move(edge: .trailing))
    }

    /// Attachments have no directory to browse; workdir targets show the
    /// tree rooted at the target's root (web: Explorer beside the content).
    private var showTree: Bool {
        if case .attachment = treeRoot.source {
            return false
        }
        return true
    }

    /// Explorer column: the session/workdir tree. Browsing never goes above
    /// the drawer root (api.md §13.3/§13.6 containment).
    private var treeColumn: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Files")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
                .padding(.horizontal, 12)
                .frame(minHeight: PadShellMetrics.columnHeaderHeight, alignment: .center)
            Divider()
            FileTreeListView(
                repository: SessionRepository(
                    client: PodiumClient(baseURL: drawerBaseURL, auth: credential, timeout: 30)
                ),
                request: treeRoot,
                onSelect: { picked in
                    contentTarget = PadFileDrawerTarget(request: picked, diffText: nil)
                },
                onOpenAbsolutePath: { path, workdir in
                    // A directory listing handing a file over (api.md §13.4).
                    contentTarget = PadFileDrawerTarget(
                        request: FileRequest.path(path, workdir: workdir ?? "", sessionID: sessionIDForEndpoints ?? ""),
                        diffText: nil
                    )
                }
            )
        }
        .frame(width: PadShellMetrics.fileDrawerTreeWidth)
    }

    /// The content pane: the same page the iPhone pushes, with the tree
    /// beside it so the browse button hides (design §3.3).
    private var contentColumn: some View {
        VStack(spacing: 0) {
            HStack(alignment: .top, spacing: 8) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(contentTarget.request.displayDirectory)
                        .font(.caption2.monospaced())
                        .foregroundStyle(palette.color(.textSecondary))
                        .lineLimit(1)
                        .truncationMode(.head)
                    Text(contentTarget.request.displayName)
                        .font(.title3.monospaced().weight(.semibold))
                        .lineLimit(1)
                        .truncationMode(.head)
                }
                Spacer()
                Button {
                    onClose()
                } label: {
                    Image(systemName: "xmark")
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Close")
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 12)
            .frame(minHeight: 76)
            Divider()
            FileContentView(
                server: server,
                credential: credential,
                request: contentTarget.request,
                diffText: contentTarget.diffText,
                onOpenAbsolutePath: { path, workdir in
                    contentTarget = PadFileDrawerTarget(
                        request: FileRequest.path(path, workdir: workdir ?? "", sessionID: sessionIDForEndpoints ?? ""),
                        diffText: nil
                    )
                },
                browseButtonStyle: .hidden
            )
        }
    }

    private var drawerBaseURL: URL {
        URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
    }

    /// The session id for endpoint selection — present when the current
    /// target binds to session-level endpoints.
    private var sessionIDForEndpoints: String? {
        contentTarget.request.sessionID
    }
}

/// The tree root for one drawer target: session attachments have no
/// directory, workdir targets browse their root.
enum FileDrawerTreeRoot {
    static func root(for request: FileRequest) -> FileRequest {
        switch request.source {
        case .attachment:
            return request
        case .workdir(let sessionID, let root):
            return .directoryRoot(workdir: root, sessionID: sessionID)
        }
    }
}

