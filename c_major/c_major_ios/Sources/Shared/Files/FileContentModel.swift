import Foundation
import UIKit

/// Loads and presents one file target for the content page (design §3.5):
/// text through the content endpoints, images through the raw byte
/// endpoints, attachments through the upload directory endpoint. Failures
/// keep the page open with a retry — the design requires the original page
/// and a repeatable action to survive errors.
@MainActor
final class FileContentModel: ObservableObject {
    enum LoadPhase: Equatable {
        case loading
        case loaded
        case failed(String)
    }

    /// The bottom view switch. The supported set depends on the file kind:
    /// images show no switch; markdown defaults to PREVIEW; text files show
    /// SOURCE, joined by DIFF when the page was opened from an edit tool
    /// call that carries a diff (web S2.8 parity).
    enum Mode: String, CaseIterable {
        case preview = "PREVIEW"
        case source = "SOURCE"
        case diff = "DIFF"
    }

    @Published private(set) var phase: LoadPhase = .loading
    @Published private(set) var textContent: FSContentResponse?
    @Published private(set) var image: UIImage?
    /// The unified diff from the edit tool the page was opened from.
    private(set) var diffText: String?
    @Published var mode: Mode = .source

    private(set) var request: FileRequest
    private let repository: SessionRepository

    init(request: FileRequest, diffText: String?, repository: SessionRepository) {
        self.request = request
        self.diffText = diffText
        self.repository = repository
        self.mode = Self.initialMode(request: request)
    }

    /// True when the target renders as an image (raw bytes, zoomable).
    /// Attachments carry their name as the relative path.
    var isImage: Bool {
        switch request.source {
        case .workdir:
            return !isDirectoryTarget && FSImages.isImageFile(request.displayName)
        case .attachment:
            return FSImages.isImageFile(request.displayName)
        }
    }

    /// Directory links (empty or trailing-slash relative path) list the
    /// directory instead of loading a file.
    var isDirectoryTarget: Bool {
        request.relativePath.isEmpty || request.relativePath.hasSuffix("/")
    }

    /// True when the target is an uploaded attachment (§15.1): bytes are
    /// readable but there is no text preview endpoint.
    var isAttachment: Bool {
        if case .attachment = request.source { return true }
        return false
    }

    /// The bottom tabs for this file: none for images, directories and
    /// attachments.
    var supportedModes: [Mode] {
        if isImage || isDirectoryTarget || isAttachment { return [] }
        if FSImages.isMarkdownFile(request.displayName) { return [.preview, .source] }
        if let diffText, !diffText.isEmpty { return [.source, .diff] }
        return [.source]
    }

    static func initialMode(request: FileRequest) -> Mode {
        if FSImages.isMarkdownFile(request.displayName) { return .preview }
        return .source
    }

    /// Points the model at a new target: resets the loaded state and sets
    /// the new file's default mode. The page reuses one model instance for
    /// the whole view identity (the drawer hands over files, the tree page
    /// hands the picked file back), and every `@Published` write here tells
    /// the page to re-render.
    func reconfigure(to newRequest: FileRequest, newDiffText: String?) {
        request = newRequest
        diffText = newDiffText
        mode = Self.initialMode(request: newRequest)
        textContent = nil
        image = nil
        phase = .loading
    }

    /// Loads the target. Called again by the page's retry button.
    func load() async {
        phase = .loading
        do {
            if isDirectoryTarget {
                phase = .loaded
                return
            }
            if isImage {
                let data: Data
                switch request.source {
                case .workdir:
                    data = try await repository.rawImageData(request)
                case .attachment(let sessionID, let name):
                    data = try await repository.attachmentData(sessionID: sessionID, name: name)
                }
                guard let image = UIImage(data: data) else {
                    throw PodiumAPIError.decoding("The picture data could not be decoded.")
                }
                self.image = image
                phase = .loaded
                return
            }
            switch request.source {
            case .workdir:
                textContent = try await repository.fileContent(request)
                phase = .loaded
            case .attachment:
                // Attachments have no text preview endpoint; the page shows
                // the download card. A missing file is the only failure.
                textContent = nil
                phase = .loaded
            }
        } catch {
            phase = .failed(
                (error as? LocalizedError)?.errorDescription ?? "Loading the file failed."
            )
        }
    }
}
