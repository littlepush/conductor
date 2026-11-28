import Foundation

/// On-disk cache of one session's console content (issue #315: a reopen
/// renders instantly from disk and only then refreshes from the server).
///
/// The cached value is the decoded `TimelineState` verbatim — the reducer's
/// upserts make a cached state merge cleanly with fresh pages and frames.
/// A schema version guards format drift: a file written by another build is
/// discarded and rebuilt from the network, never crashed on.
struct SessionContentCache: Sendable {
    /// Bump when TimelineState's coding shape changes.
    static let schemaVersion = 1
    /// Sessions kept per server; a save evicts beyond this by oldest write.
    static let sessionCapacity = 40

    /// What one cached session holds: the state plus the event-replay
    /// cursors, so a reopened running turn resumes from where it stopped
    /// instead of replaying from zero.
    struct Entry: Codable {
        var schema: Int
        var savedAt: Date
        var state: TimelineState
        var seqCursors: [String: Int]
    }

    /// The cached home list for one server — the model's own paging fields,
    /// stored so a reopen rebuilds the exact rows without any request.
    /// Search-result states are never cached (only the unfiltered list is).
    struct ListEntry: Codable {
        var schema: Int
        var savedAt: Date
        var pagedSessions: [SessionItem]
        var extraSessions: [SessionItem]
        var openedAtByID: [String: String]
        var openedOrder: [String]
        var loadedFromPages: Int
        var total: Int
    }

    /// Storage root; tests pass a scratch directory.
    let directory: URL

    init(directory: URL? = nil) {
        self.directory = directory ?? Self.defaultDirectory()
    }

    static func defaultDirectory() -> URL {
        let support = FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask
        )[0]
        return support.appendingPathComponent("conductor-session-cache", isDirectory: true)
    }

    func load(serverID: String, sessionID: String) -> Entry? {
        guard let data = try? Data(contentsOf: fileURL(serverID: serverID, sessionID: sessionID)),
              let entry = try? JSONDecoder().decode(Entry.self, from: data),
              entry.schema == Self.schemaVersion else {
            return nil
        }
        return entry
    }

    func save(_ entry: Entry, serverID: String, sessionID: String) {
        let url = fileURL(serverID: serverID, sessionID: sessionID)
        try? FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        guard let data = try? JSONEncoder().encode(entry) else { return }
        try? data.write(to: url, options: .atomic)
        evictIfNeeded(serverID: serverID)
    }

    func removeAll(serverID: String, sessionID: String) {
        try? FileManager.default.removeItem(at: fileURL(serverID: serverID, sessionID: sessionID))
    }

    // MARK: - Home list

    private static let listFileName = "_session-list"

    func loadList(serverID: String) -> ListEntry? {
        let url = directory
            .appendingPathComponent(Self.pathComponent(serverID), isDirectory: true)
            .appendingPathComponent("\(Self.listFileName).json")
        guard let data = try? Data(contentsOf: url),
              let entry = try? JSONDecoder().decode(ListEntry.self, from: data),
              entry.schema == Self.schemaVersion else {
            return nil
        }
        return entry
    }

    func saveList(_ entry: ListEntry, serverID: String) {
        let url = directory
            .appendingPathComponent(Self.pathComponent(serverID), isDirectory: true)
            .appendingPathComponent("\(Self.listFileName).json")
        try? FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        guard let data = try? JSONEncoder().encode(entry) else { return }
        try? data.write(to: url, options: .atomic)
    }

    private func fileURL(serverID: String, sessionID: String) -> URL {
        directory
            .appendingPathComponent(Self.pathComponent(serverID), isDirectory: true)
            .appendingPathComponent("\(Self.pathComponent(sessionID)).json")
    }

    /// Server and session ids are server-assigned slugs; anything outside a
    /// conservative filename alphabet is escaped so the id can never escape
    /// the cache directory.
    private static func pathComponent(_ raw: String) -> String {
        raw.map { character -> String in
            if let ascii = character.asciiValue,
               (0x41...0x5A).contains(Int(ascii))
                || (0x61...0x7A).contains(Int(ascii))
                || (0x30...0x39).contains(Int(ascii))
                || "._-".contains(character) {
                return String(character)
            }
            return "_\(character.asciiValue.map(String.init) ?? "x")_"
        }.joined()
    }

    /// Capacity enforcement by modification date — the least recently
    /// written session files go first.
    private func evictIfNeeded(serverID: String) {
        let serverDirectory = directory.appendingPathComponent(
            Self.pathComponent(serverID), isDirectory: true
        )
        guard let children = try? FileManager.default.contentsOfDirectory(
            at: serverDirectory, includingPropertiesForKeys: [.contentModificationDateKey]
        ) else { return }
        let dated = children.compactMap { url -> (URL, Date)? in
            guard url.pathExtension == "json",
                  let date = try? url.resourceValues(forKeys: [.contentModificationDateKey])
                    .contentModificationDate else { return nil }
            return (url, date)
        }.sorted { $0.1 < $1.1 }
        guard dated.count > Self.sessionCapacity else { return }
        for (url, _) in dated.prefix(dated.count - Self.sessionCapacity) {
            try? FileManager.default.removeItem(at: url)
        }
    }
}
