import Foundation

/// Shared empty request body for endpoints that take no fields.
private struct EmptyBody: Codable {}

/// Typed wrappers over the podium endpoints the console and its input area
/// use (api.md §4–§7, §13, §15). Server data is only assembled here; views
/// and models consume the decoded values. Errors carry the explained
/// `PodiumAPIError` cases from the shared request module.
struct SessionRepository: Sendable {
    let client: PodiumClient
    /// Turn page size for the windowed history (issue #315: on-demand
    /// loading). The server lists turns newest-first (store.py
    /// `ORDER BY rowid DESC`), so offset 0 is the page the reader lands on
    /// and older pages arrive only when the reader scrolls up. Twenty turns
    /// is several screens of content — enough to fill the view, small
    /// enough to stay instant on a phone connection.
    static let turnPageSize = 20
    /// Page size for one turn's own messages and jobs. A turn's aggregated
    /// messages are bounded and cannot be windowed mid-turn (a half-loaded
    /// turn would render truncated), so this page is read to the end.
    static let turnDetailPageSize = 200

    // MARK: - Sessions

    /// `GET /api/sessions/{sid}` — detail including `queued_count`.
    func sessionDetail(sessionID: String) async throws -> SessionItem {
        try await client.get("/api/sessions/\(sessionID)")
    }

    /// `GET /api/sessions?limit=&offset=&q=` — paged list with the server
    /// side search (api.md §4.3).
    func listSessions(limit: Int, offset: Int, query: String?) async throws -> (items: [SessionItem], total: Int) {
        struct Paged: Codable {
            let items: [SessionItem]
            let total: Int
        }
        var queryItems = [
            "limit": String(limit),
            "offset": String(offset),
        ]
        let trimmed = query?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if !trimmed.isEmpty {
            queryItems["q"] = trimmed
        }
        let page = try await client.get("/api/sessions", query: queryItems) as Paged
        return (page.items, page.total)
    }

    /// `PATCH /api/sessions/{sid}` — rename (api.md §4.3).
    func renameSession(sessionID: String, title: String) async throws -> SessionItem {
        struct Body: Codable {
            let title: String
        }
        return try await client.patch("/api/sessions/\(sessionID)", body: Body(title: title))
    }

    /// `DELETE /api/sessions/{sid}` (api.md §4.4). The design requires a
    /// confirmation dialog in the view layer before calling this.
    func deleteSession(sessionID: String) async throws {
        try await client.delete("/api/sessions/\(sessionID)")
    }

    /// `GET /api/opened-sessions` — the server-side opened list (api.md §4.6).
    func openedSessions() async throws -> OpenedSessionsResponse {
        try await client.get("/api/opened-sessions")
    }

    /// `POST /api/opened-sessions` — register as opened. Re-registering does
    /// not move the entry (INSERT OR IGNORE).
    func markOpened(sessionID: String) async throws {
        struct Body: Codable {
            let sessionID: String
            enum CodingKeys: String, CodingKey {
                case sessionID = "session_id"
            }
        }
        struct Ack: Decodable {
            let sessionID: String
            enum CodingKeys: String, CodingKey {
                case sessionID = "session_id"
            }
        }
        _ = try await client.post("/api/opened-sessions", body: Body(sessionID: sessionID)) as Ack
    }

    /// `DELETE /api/opened-sessions/{sid}` — remove from the opened list
    /// without deleting the session.
    func removeOpened(sessionID: String) async throws {
        try await client.delete("/api/opened-sessions/\(sessionID)")
    }

    /// `GET /api/last-selected` (api.md §4.7).
    func lastSelected() async throws -> LastSelected {
        try await client.get("/api/last-selected")
    }

    // MARK: - Timeline

    /// `GET /api/sessions/{sid}/turns` — one page of turns (creation desc on
    /// the wire; the console sorts ascending for display).
    func turnPage(sessionID: String, limit: Int, offset: Int) async throws -> (items: [Turn], total: Int) {
        struct Paged: Codable {
            let items: [Turn]
            let total: Int
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns",
            query: ["limit": String(limit), "offset": String(offset)]
        ) as Paged
        return (page.items, page.total)
    }

    /// `GET /api/sessions/{sid}/turns/{tid}` — the current turn fields,
    /// including its human-wait state when one is active.
    func turn(sessionID: String, turnID: String) async throws -> Turn {
        try await client.get("/api/sessions/\(sessionID)/turns/\(turnID)")
    }

    /// `GET /api/sessions/{sid}/messages` — one page of the session's
    /// message history across turns, ordered by message id.
    func messagePage(sessionID: String, limit: Int, offset: Int) async throws -> (items: [MessageItem], total: Int) {
        struct Paged: Codable {
            let items: [MessageItem]
            let total: Int
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/messages",
            query: ["limit": String(limit), "offset": String(offset)]
        ) as Paged
        return (page.items, page.total)
    }

    /// Reads backward from the end of a session's message history and
    /// returns the most recent input written by a person. Agent prompt
    /// echoes can also carry `role=user`, so their origin is excluded.
    func latestUserMessage(sessionID: String, pageSize: Int = 50) async throws -> MessageItem? {
        let effectivePageSize = max(1, pageSize)
        let probe = try await messagePage(sessionID: sessionID, limit: 1, offset: 0)
        guard probe.total > 0 else { return nil }

        var offset = max(0, probe.total - effectivePageSize)
        while true {
            let page = try await messagePage(
                sessionID: sessionID,
                limit: effectivePageSize,
                offset: offset
            )
            if let message = page.items.last(where: { item in
                item.role == "user" && (item.origin == "podium" || item.origin == "human")
            }) {
                return message
            }
            guard offset > 0 else { return nil }
            offset = max(0, offset - effectivePageSize)
        }
    }

    /// `GET /api/sessions/{sid}/turns/{tid}/jobs` — one page of the turn's
    /// step jobs.
    func jobPage(sessionID: String, turnID: String, limit: Int, offset: Int) async throws -> (items: [Job], total: Int) {
        struct Paged: Decodable {
            let items: [Job]
            let total: Int
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns/\(turnID)/jobs",
            query: ["limit": String(limit), "offset": String(offset)]
        ) as Paged
        return (page.items, page.total)
    }

    /// `GET /api/sessions/{sid}/turns/{tid}/snapshot` — structured final
    /// state (api.md §5).
    func snapshot(sessionID: String, turnID: String) async throws -> TurnSnapshotResponse {
        try await client.get("/api/sessions/\(sessionID)/turns/\(turnID)/snapshot")
    }

    /// `GET /api/sessions/{sid}/turns/{tid}/messages` — one page of the
    /// turn's own messages (api.md §4.2). After a timed-out send the
    /// console reads the first page of every turn that appeared during the
    /// timeout window, so the user can see its actual text and attachments
    /// when deciding whether to send again.
    func turnMessagesPage(
        sessionID: String, turnID: String, limit: Int, offset: Int
    ) async throws -> (items: [MessageItem], total: Int) {
        struct Paged: Codable {
            let items: [MessageItem]
            let total: Int
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns/\(turnID)/messages",
            query: ["limit": String(limit), "offset": String(offset)]
        ) as Paged
        return (page.items, page.total)
    }

    /// One page of raw events after `afterSeq` (api.md §5). Returns the
    /// items; the caller advances its cursor. The REST items wrap the baton
    /// envelope under `payload`, so they flatten into the shared shape here.
    func events(sessionID: String, turnID: String, afterSeq: Int, limit: Int = 500) async throws -> [StoredEvent] {
        struct Paged: Codable {
            let items: [StoredEventItem]
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns/\(turnID)/events",
            query: [
                "after_seq": String(afterSeq),
                "limit": String(limit),
            ]
        ) as Paged
        return page.items.map { $0.storedEvent }
    }

    // MARK: - Publish and control

    /// `POST /api/sessions` — create a session with its first turn
    /// (api.md §4.1).
    func createSession(_ body: PublishModels.TurnPublishBody) async throws -> PublishModels.PublishResponse {
        try await client.post("/api/sessions", body: body)
    }

    /// `POST /api/sessions/{sid}/turns` — append a turn; busy sessions
    /// queue instead (api.md §4.2).
    func appendTurn(sessionID: String, _ body: PublishModels.TurnPublishBody) async throws -> PublishModels.PublishResponse {
        try await client.post("/api/sessions/\(sessionID)/turns", body: body)
    }

    /// `POST /api/sessions/{sid}/turns/{tid}/cancel` (api.md §5).
    func cancelTurn(sessionID: String, turnID: String) async throws -> PublishModels.CancelResponse {
        try await client.post("/api/sessions/\(sessionID)/turns/\(turnID)/cancel", body: EmptyBody())
    }

    /// `POST /api/sessions/{sid}/turns/{tid}/human-input` (api.md §5).
    func submitHumanInput(
        sessionID: String,
        turnID: String,
        body: PublishModels.HumanInputBody
    ) async throws -> PublishModels.HumanInputResponse {
        try await client.post(
            "/api/sessions/\(sessionID)/turns/\(turnID)/human-input", body: body
        )
    }

    /// `GET /api/sessions/{sid}/queue` — full list, no pagination (api.md §4.2h).
    func queue(sessionID: String) async throws -> [QueueItem] {
        struct Paged: Codable {
            let items: [QueueItem]
        }
        let page = try await client.get("/api/sessions/\(sessionID)/queue") as Paged
        return page.items
    }

    /// `POST /api/sessions/{sid}/queue/{queue_id}/run` — run now or
    /// preempt (api.md §4.2h).
    func runQueued(sessionID: String, queueID: String) async throws -> PublishModels.PublishResponse {
        try await client.post(
            "/api/sessions/\(sessionID)/queue/\(queueID)/run", body: EmptyBody()
        )
    }

    /// `DELETE /api/sessions/{sid}/queue/{queue_id}` — withdraw (api.md §4.2h).
    func withdrawQueued(sessionID: String, queueID: String) async throws {
        try await client.delete("/api/sessions/\(sessionID)/queue/\(queueID)")
    }

    // MARK: - Pickers

    /// `GET /api/templates` — the template list for the composer picker
    /// (api.md §11.2).
    func templates() async throws -> [TemplateSummary] {
        struct Paged: Codable {
            let items: [TemplateSummary]
        }
        let page = try await client.get("/api/templates", query: ["limit": "200"]) as Paged
        return page.items
    }

    /// `GET /api/providers/metadata` — the provider capability envelope
    /// (api.md §6).
    func providersMetadata() async throws -> ProvidersMetadataResponse {
        try await client.get("/api/providers/metadata")
    }

    /// `GET /api/fs?path=` — server directory listing for workdir completion
    /// (api.md §13.5). Empty path means the server user's home directory.
    func listDirectory(path: String) async throws -> FSDirectoryResponse {
        try await client.get("/api/fs", query: ["path": path])
    }

    // MARK: - Files (api.md §13, §15)

    /// Session endpoints when the request's root is the session's workdir;
    /// workdir-level endpoints otherwise (api.md §13.4). The workdir string
    /// travels verbatim — `~` spellings are expanded on the server, never on
    /// the phone (§13.6).
    private func fsParts(_ request: FileRequest) -> (sessionID: String?, workdir: String?) {
        switch request.source {
        case .workdir(let sessionID, let root):
            return (sessionID, sessionID == nil ? root : nil)
        case .attachment:
            return (nil, nil)
        }
    }

    /// One directory level under the request root (§13.1 / §13.6).
    func browseFiles(_ request: FileRequest, path: String) async throws -> FSBrowseResponse {
        let parts = fsParts(request)
        if let sessionID = parts.sessionID {
            return try await client.get(
                "/api/sessions/\(sessionID)/fs", query: ["path": path]
            )
        }
        return try await client.get(
            "/api/fs/browse",
            query: ["workdir": parts.workdir ?? "", "path": path]
        )
    }

    /// One text file's content (§13.2 / §13.6). Binary files come back with
    /// `binary=true` and null content; images then go through `rawImageData`.
    func fileContent(_ request: FileRequest) async throws -> FSContentResponse {
        let parts = fsParts(request)
        if let sessionID = parts.sessionID {
            return try await client.get(
                "/api/sessions/\(sessionID)/fs/content", query: ["path": request.relativePath]
            )
        }
        return try await client.get(
            "/api/fs/content",
            query: ["workdir": parts.workdir ?? "", "path": request.relativePath]
        )
    }

    /// Raw bytes of an image file (§13.7), served only for the extension
    /// whitelist; the view renders them as an image.
    func rawImageData(_ request: FileRequest) async throws -> Data {
        let parts = fsParts(request)
        if let sessionID = parts.sessionID {
            return try await client.getRawData(
                "/api/sessions/\(sessionID)/fs/raw", query: ["path": request.relativePath]
            )
        }
        return try await client.getRawData(
            "/api/fs/raw", query: ["workdir": parts.workdir ?? "", "path": request.relativePath]
        )
    }

    /// The download request for a file (§13.8). The native client sends the
    /// same authentication headers as every other request — no download
    /// ticket, and credentials never enter the URL. Attachments download
    /// through the upload directory endpoint (§15.1).
    func downloadRequest(_ request: FileRequest) -> URLRequest? {
        switch request.source {
        case .workdir(let sessionID, let root):
            if let sessionID {
                return client.authorizedGetRequest(
                    path: "/api/sessions/\(sessionID)/fs/download",
                    query: ["path": request.relativePath]
                )
            }
            return client.authorizedGetRequest(
                path: "/api/fs/download",
                query: ["workdir": root, "path": request.relativePath]
            )
        case .attachment(let sessionID, let name):
            return client.authorizedGetRequest(
                path: "/api/sessions/\(sessionID)/attachments/\(name)"
            )
        }
    }

    /// Raw bytes of an uploaded attachment (§15.1). `name` must be a single
    /// path segment — the request builder guarantees that by construction.
    func attachmentData(sessionID: String, name: String) async throws -> Data {
        try await client.getRawData("/api/sessions/\(sessionID)/attachments/\(name)")
    }

    // MARK: - Artifacts (api.md §4.2c)

    /// `GET /api/sessions/{sid}/turns/{tid}/artifacts` — the turn's
    /// artifacts, sorted by name. Preview only; artifacts have no download
    /// or share path by design.
    func artifacts(sessionID: String, turnID: String) async throws -> [ArtifactItem] {
        struct Paged: Decodable {
            let items: [ArtifactItem]
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns/\(turnID)/artifacts"
        ) as Paged
        return page.items
    }

    /// `GET /api/sessions/{sid}/turns/{tid}/artifacts/{name}` — one
    /// artifact. A 404 means the step has not written the value yet. The
    /// name travels raw; the client's URL composition percent-encodes it
    /// exactly like every other path.
    func artifact(sessionID: String, turnID: String, name: String) async throws -> ArtifactItem {
        try await client.get(
            "/api/sessions/\(sessionID)/turns/\(turnID)/artifacts/\(name)"
        )
    }

    /// `GET /api/sessions/{sid}/turns/{tid}/transitions` — saved routing
    /// results in evaluation order.
    func transitions(sessionID: String, turnID: String) async throws -> [TransitionRecord] {
        struct Paged: Decodable {
            let items: [TransitionRecord]
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns/\(turnID)/transitions"
        ) as Paged
        return page.items
    }
}

/// Multipart/form-data encoding for `POST /api/uploads` (api.md §15). The
/// server reads any field name and takes the file name from the disposition.
enum MultipartBody {
    static func contentType(boundary: String) -> String {
        "multipart/form-data; boundary=\(boundary)"
    }

    static func singleFile(
        name: String, data: Data, contentType: String?, boundary: String
    ) -> Data {
        var body = Data()
        body.append(Data("--\(boundary)\r\n".utf8))
        let disposition = "Content-Disposition: form-data; name=\"file\"; filename=\"\(escaped(name))\"\r\n"
        body.append(Data(disposition.utf8))
        if let contentType, !contentType.isEmpty {
            body.append(Data("Content-Type: \(contentType)\r\n".utf8))
        }
        body.append(Data("\r\n".utf8))
        body.append(data)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        return body
    }

    /// Quotes inside the file name must not break the disposition header.
    private static func escaped(_ name: String) -> String {
        name
            .replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\r", with: " ")
            .replacingOccurrences(of: "\n", with: " ")
    }
}
