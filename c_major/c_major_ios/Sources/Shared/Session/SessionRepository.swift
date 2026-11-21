import Foundation

/// Shared empty request body for endpoints that take no fields.
private struct EmptyBody: Codable {}

/// Typed wrappers over the podium endpoints the console and its input area
/// use (api.md §4–§7, §13, §15). Server data is only assembled here; views
/// and models consume the decoded values. Errors carry the explained
/// `PodiumAPIError` cases from the shared request module.
struct SessionRepository: Sendable {
    let client: PodiumClient
    /// Cap on turns fetched on entry — the console loads recent history
    /// first; older turns are out of scope for the message flow phase.
    static let turnLimit = 100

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

    /// `GET /api/sessions/{sid}/turns` — paged turns (creation desc on the
    /// wire; the console sorts ascending for display).
    func turns(sessionID: String) async throws -> [Turn] {
        struct Paged: Codable {
            let items: [Turn]
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns",
            query: ["limit": String(Self.turnLimit)]
        ) as Paged
        return page.items
    }

    /// `GET /api/sessions/{sid}/messages` — the session's full message
    /// history across turns, ordered by message id.
    func messages(sessionID: String) async throws -> [MessageItem] {
        struct Paged: Codable {
            let items: [MessageItem]
        }
        let page = try await client.get("/api/sessions/\(sessionID)/messages", query: ["limit": "2000"]) as Paged
        return page.items
    }

    /// `GET /api/sessions/{sid}/turns/{tid}/jobs`.
    func jobs(sessionID: String, turnID: String) async throws -> [Job] {
        struct Paged: Codable {
            let items: [Job]
        }
        let page = try await client.get("/api/sessions/\(sessionID)/turns/\(turnID)/jobs") as Paged
        return page.items
    }

    /// `GET /api/sessions/{sid}/turns/{tid}/snapshot` — structured final
    /// state (api.md §5).
    func snapshot(sessionID: String, turnID: String) async throws -> TurnSnapshotResponse {
        try await client.get("/api/sessions/\(sessionID)/turns/\(turnID)/snapshot")
    }

    /// One page of raw events after `afterSeq` (api.md §5). Returns the
    /// items; the caller advances its cursor.
    func events(sessionID: String, turnID: String, afterSeq: Int, limit: Int = 500) async throws -> [StoredEvent] {
        struct Paged: Codable {
            let items: [StoredEvent]
        }
        let page = try await client.get(
            "/api/sessions/\(sessionID)/turns/\(turnID)/events",
            query: [
                "after_seq": String(afterSeq),
                "limit": String(limit),
            ]
        ) as Paged
        return page.items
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
