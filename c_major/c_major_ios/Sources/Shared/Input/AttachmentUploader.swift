import Combine
import Foundation

/// Uploads draft attachments to `POST /api/uploads` (api.md §15), with
/// per-item progress and cancel. Each upload is one multipart request; the
/// response's `uri` and `name` are written back into the draft by the
/// caller. Credentials ride the `Authorization` header like every other
/// request.
@MainActor
final class AttachmentUploader: ObservableObject {
    /// Fraction (0…1) per attachment id, updated from the session delegate.
    @Published private(set) var progress: [UUID: Double] = [:]

    private let session: URLSession
    private let delegate: UploadSessionDelegate
    private var tasks: [UUID: URLSessionUploadTask] = [:]

    /// Per-file size limit; larger files are rejected before any request
    /// starts (api.md §15 documents the server-side 50 MiB limit — failing
    /// locally avoids uploading data the server would refuse whole).
    static let maxUploadBytes = 50 * 1024 * 1024

    /// The uploader always owns its session so the progress/completion
    /// delegate is guaranteed to be attached; tests inject a configuration
    /// (for example one routed through a mock URL protocol).
    init(configuration: URLSessionConfiguration = .ephemeral) {
        let newDelegate = UploadSessionDelegate()
        self.delegate = newDelegate
        self.session = URLSession(configuration: configuration, delegate: newDelegate, delegateQueue: nil)
    }

    deinit {
        session.invalidateAndCancel()
    }

    /// Uploads one attachment's bytes. Throws `PodiumAPIError` mapped like
    /// every other request; `cancelled` when `cancel(id:)` was called.
    /// - Returns: the server's item (`uri` and `name`).
    @discardableResult
    func upload(
        id: UUID,
        server: ServerConnection,
        credential: PodiumCredential,
        name: String,
        data: Data,
        contentType: String? = nil
    ) async throws -> PublishModels.UploadResponse.Item {
        guard data.count <= Self.maxUploadBytes else {
            throw PodiumAPIError.transport(
                "\(name) exceeds the 50 MiB upload limit."
            )
        }
        progress[id] = 0
        defer { progress[id] = nil }
        guard let base = URL(string: server.baseURL) else {
            throw PodiumAPIError.invalidAddress("The server address is not usable.")
        }
        var components = URLComponents(url: base, resolvingAgainstBaseURL: false)
        // Same join rule as every other request: a conductor service base
        // keeps its /p/{service_id} prefix on the upload endpoint too.
        components?.path = PodiumURLJoin.joinedPath(baseURL: base, path: "/api/uploads")
        components?.query = nil
        guard let url = components?.url else {
            throw PodiumAPIError.invalidAddress("The server address is not usable.")
        }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 120
        let boundary = "c-major-upload-\(UUID().uuidString)"
        request.setValue(
            MultipartBody.contentType(boundary: boundary), forHTTPHeaderField: "Content-Type"
        )
        if let header = credential.authorizationHeader {
            request.setValue(header, forHTTPHeaderField: "Authorization")
        }
        let body = MultipartBody.singleFile(
            name: name, data: data, contentType: contentType, boundary: boundary
        )

        let task = session.uploadTask(with: request, from: body)
        tasks[id] = task
        defer { tasks[id] = nil }
        do {
            let completion = try await delegate.waitForCompletion(task) { [weak self] fraction in
                Task { @MainActor [weak self] in
                    self?.progress[id] = fraction
                }
            }
            if let http = completion.response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
                if let decoded = try? JSONDecoder().decode(PodiumErrorBody.self, from: completion.data) {
                    throw PodiumAPIError.api(code: decoded.error.code, message: decoded.error.message, details: decoded.details)
                }
                throw PodiumAPIError.transport("The server answered the upload with HTTP \(http.statusCode).")
            }
            let response = try JSONDecoder().decode(PublishModels.UploadResponse.self, from: completion.data)
            guard let first = response.items.first else {
                throw PodiumAPIError.decoding("The upload response carried no file entry.")
            }
            return first
        } catch let error as PodiumAPIError {
            throw error
        } catch {
            throw PodiumAPIError.map(error)
        }
    }

    /// Cancels one upload. The awaiting call throws `PodiumAPIError.cancelled`.
    func cancel(id: UUID) {
        tasks[id]?.cancel()
    }

    /// True when an upload with this id is in flight.
    func isUploading(id: UUID) -> Bool {
        tasks[id] != nil
    }
}

/// URLSession delegate bridging upload progress and completion into the
/// async world. Upload tasks are data tasks underneath, so the response
/// body arrives through the data-delegate methods; tasks are told apart by
/// their identifiers.
final class UploadSessionDelegate: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    struct Completion {
        let data: Data
        let response: URLResponse?
    }

    private let lock = NSLock()
    private var progressHandlers: [Int: @Sendable (Double) -> Void] = [:]
    private var continuations: [Int: CheckedContinuation<Completion, Error>] = [:]
    private var bodies: [Int: Data] = [:]

    func waitForCompletion(
        _ task: URLSessionUploadTask,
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
        task: URLSessionTask,
        didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64,
        totalBytesExpectedToSend: Int64
    ) {
        let handler: (@Sendable (Double) -> Void)?
        lock.lock()
        handler = progressHandlers[task.taskIdentifier]
        lock.unlock()
        let fraction = totalBytesExpectedToSend > 0
            ? Double(totalBytesSent) / Double(totalBytesExpectedToSend)
            : 0
        handler?(fraction)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        lock.lock()
        bodies[dataTask.taskIdentifier, default: Data()].append(data)
        lock.unlock()
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let continuation = continuations.removeValue(forKey: task.taskIdentifier)
        let progressHandler = progressHandlers.removeValue(forKey: task.taskIdentifier)
        let body = bodies.removeValue(forKey: task.taskIdentifier) ?? Data()
        lock.unlock()
        guard let continuation else { return }
        _ = progressHandler
        if let error {
            continuation.resume(throwing: error)
            return
        }
        continuation.resume(returning: Completion(data: body, response: task.response))
    }
}
