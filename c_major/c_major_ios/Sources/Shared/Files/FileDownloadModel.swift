import Foundation

/// Downloads one file through the download endpoints (api.md §13.8) with
/// progress and cancel, streaming into the app's private temporary area.
/// The finished file is shared through the system share sheet and deleted
/// as soon as the share sheet closes — nothing lingers on disk (design
/// §3.5: downloads are temporary, the credential travels in the request
/// header, never in a URL).
@MainActor
final class FileDownloadModel: ObservableObject {
    enum Phase: Equatable {
        case idle
        case downloading(fraction: Double)
        /// The downloaded file in the app's private area; valid until
        /// `cleanupAfterShare` runs.
        case finished(URL)
        case failed(String)
    }

    @Published private(set) var phase: Phase = .idle

    private let session: URLSession
    private let delegate: DownloadSessionDelegate
    private var activeTask: URLSessionDownloadTask?
    private var finishedFileURL: URL?

    init(configuration: URLSessionConfiguration = .ephemeral) {
        let newDelegate = DownloadSessionDelegate()
        self.delegate = newDelegate
        self.session = URLSession(configuration: configuration, delegate: newDelegate, delegateQueue: nil)
    }

    deinit {
        session.invalidateAndCancel()
        if let url = finishedFileURL {
            try? FileManager.default.removeItem(at: url)
        }
    }

    /// Starts one download. `request` comes from the shared request builder
    /// (`PodiumClient.authorizedGetRequest`) so the header rules stay in one
    /// place; `fallbackName` is the display name used when the server does
    /// not declare one in `Content-Disposition`.
    func start(request: URLRequest, fallbackName: String) {
        guard !isBusy else { return }
        phase = .downloading(fraction: 0)
        let task = session.downloadTask(with: request)
        activeTask = task
        let fallback = fallbackName
        Task { [delegate] in
            do {
                let result = try await delegate.waitForCompletion(task) { [weak self] fraction in
                    Task { @MainActor [weak self] in
                        if case .downloading = self?.phase {
                            self?.phase = .downloading(fraction: fraction)
                        }
                    }
                }
                // A download task does not throw for HTTP errors — the error
                // body arrives as the "file". Reject anything outside 2xx so
                // an expired credential or a missing file is never shared
                // (the review finding: 401/404 bodies must not reach the
                // share sheet).
                try Self.rejectHTTPFailures(response: result.response, location: result.location)
                let saved = try Self.storeDownloadedFile(
                    result.location, response: result.response, fallbackName: fallback
                )
                self.finishedFileURL = saved
                self.activeTask = nil
                self.phase = .finished(saved)
            } catch {
                self.activeTask = nil
                if (error as? URLError)?.code == .cancelled {
                    self.phase = .idle
                } else {
                    self.phase = .failed(
                        (error as? LocalizedError)?.errorDescription ?? "The download failed."
                    )
                }
            }
        }
    }

    /// True while a download is in flight (the share action stays locked).
    var isBusy: Bool {
        if case .downloading = phase { return true }
        return false
    }

    /// Cancels the running download; the phase falls back to idle.
    func cancel() {
        activeTask?.cancel()
    }

    /// Deletes the downloaded file once the share sheet has closed.
    func cleanupAfterShare() {
        if let url = finishedFileURL {
            try? FileManager.default.removeItem(at: url)
            let folder = url.deletingLastPathComponent()
            try? FileManager.default.removeItem(at: folder)
        }
        finishedFileURL = nil
        phase = .idle
    }

    // MARK: - Storage

    /// All downloaded files live under this private subdirectory.
    nonisolated static var storageDirectory: URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("downloads", isDirectory: true)
    }

    /// Moves the file out of URLSession's scratch location (deleted as soon
    /// as this method returns) into a fresh private folder named after the
    /// display name. Returns the file URL the share sheet reads.
    nonisolated static func storeDownloadedFile(
        _ location: URL, response: URLResponse?, fallbackName: String
    ) throws -> URL {
        let name = fileName(from: response, fallback: fallbackName)
        let folder = storageDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let destination = folder.appendingPathComponent(name)
        try FileManager.default.moveItem(at: location, to: destination)
        return destination
    }

    /// Throws when the response is an HTTP error, turning the downloaded
    /// body into the explained failure: a podium error body names its code,
    /// anything else reports the status. The error-page file is deleted —
    /// it must never reach the share sheet.
    nonisolated static func rejectHTTPFailures(response: URLResponse?, location: URL) throws {
        guard let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) else {
            return
        }
        let body = (try? Data(contentsOf: location)) ?? Data()
        try? FileManager.default.removeItem(at: location)
        if let decoded = try? JSONDecoder().decode(PodiumErrorBody.self, from: body) {
            throw PodiumAPIError.api(code: decoded.error.code, message: decoded.error.message, details: decoded.details)
        }
        throw PodiumAPIError.transport(
            "The server answered the download with HTTP \(http.statusCode)."
        )
    }

    /// The download name: the server's `Content-Disposition` filename when
    /// present (both the RFC 5987 `filename*=` and the plain `filename=`
    /// forms), otherwise the caller's display name.
    nonisolated static func fileName(from response: URLResponse?, fallback: String) -> String {
        guard let http = response as? HTTPURLResponse,
              let disposition = http.value(forHTTPHeaderField: "Content-Disposition") else {
            return fallback
        }
        if let match = disposition.range(of: #"filename\*=(?:UTF-8|utf-8)''([^;]+)"#, options: .regularExpression) {
            let encoded = String(disposition[match]).dropFirst("filename*=".count)
            let value = encoded.split(separator: "'", maxSplits: 2).last.map(String.init) ?? String(encoded)
            // RFC 5987 percent-encodes the name; decode before use.
            return decodeName(value.removingPercentEncoding ?? String(value)) ?? fallback
        }
        if let match = disposition.range(of: #"filename="?([^";]+)"?;?"#, options: .regularExpression) {
            let raw = String(disposition[match])
                .replacingOccurrences(of: "filename=", with: "")
                .trimmingCharacters(in: CharacterSet(charactersIn: "\"; "))
            return decodeName(raw) ?? fallback
        }
        return fallback
    }

    nonisolated private static func decodeName(_ value: String) -> String? {
        let trimmed = value.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { return nil }
        let safe = trimmed.replacingOccurrences(of: "/", with: "-")
        return safe.isEmpty ? nil : safe
    }
}

/// URLSession delegate bridging a download task's progress and completion
/// into the async world. URLSession deletes the scratch file right after
/// `didFinishDownloadingTo` returns, so the delegate moves it into its own
/// holding area inside that call and hands the moved copy to the model.
private final class DownloadSessionDelegate: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    struct Completion {
        let location: URL
        let response: URLResponse?
    }

    private let lock = NSLock()
    private var progressHandlers: [Int: @Sendable (Double) -> Void] = [:]
    private var continuations: [Int: CheckedContinuation<Completion, Error>] = [:]
    /// Files already moved out of URLSession's scratch area, per task.
    private var savedLocations: [Int: URL] = [:]

    func waitForCompletion(
        _ task: URLSessionDownloadTask,
        onProgress: @escaping @Sendable (Double) -> Void
    ) async throws -> Completion {
        lock.lock()
        progressHandlers[task.taskIdentifier] = onProgress
        lock.unlock()
        return try await withCheckedThrowingContinuation { continuation in
            lock.lock()
            continuations[task.taskIdentifier] = continuation
            lock.unlock()
            task.resume()
        }
    }

    func urlSession(
        _ session: URLSession,
        downloadTask: URLSessionDownloadTask,
        didWriteData bytesWritten: Int64,
        totalBytesWritten: Int64,
        totalBytesExpectedToWrite: Int64
    ) {
        let handler: (@Sendable (Double) -> Void)?
        lock.lock()
        handler = progressHandlers[downloadTask.taskIdentifier]
        lock.unlock()
        let fraction = totalBytesExpectedToWrite > 0
            ? Double(totalBytesWritten) / Double(totalBytesExpectedToWrite)
            : 0
        handler?(fraction)
    }

    func urlSession(
        _ session: URLSession,
        downloadTask: URLSessionDownloadTask,
        didFinishDownloadingTo location: URL
    ) {
        // The scratch file dies when this call returns — move it out now.
        // Response headers are needed for the name, so the move happens with
        // a neutral name here and the model renames with headers afterwards.
        let holding = FileManager.default.temporaryDirectory
            .appendingPathComponent("c-major-download-\(downloadTask.taskIdentifier)-\(UUID().uuidString)")
        try? FileManager.default.moveItem(at: location, to: holding)
        lock.lock()
        savedLocations[downloadTask.taskIdentifier] = holding
        lock.unlock()
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let continuation = continuations.removeValue(forKey: task.taskIdentifier)
        let progressHandler = progressHandlers.removeValue(forKey: task.taskIdentifier)
        let saved = savedLocations.removeValue(forKey: task.taskIdentifier)
        lock.unlock()
        guard let continuation else { return }
        _ = progressHandler
        if let error {
            if let saved {
                try? FileManager.default.removeItem(at: saved)
            }
            continuation.resume(throwing: error)
            return
        }
        continuation.resume(returning: Completion(
            location: saved ?? FileManager.default.temporaryDirectory, response: task.response
        ))
    }
}
