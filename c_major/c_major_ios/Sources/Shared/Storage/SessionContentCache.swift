import Foundation

/// On-disk cache of one session's console content (issue #315: a reopen
/// renders instantly from disk and only then refreshes from the server).
///
/// The cached value is the decoded `TimelineState` verbatim — the reducer's
/// upserts make a cached state merge cleanly with fresh pages and frames.
/// A schema version guards format drift: a file written by another build is
/// discarded and rebuilt from the network, never crashed on.
struct SessionContentCache: Sendable {
    /// The list format is independent of turn content.
    static let schemaVersion = 2
    /// Discard content written before tool event ordering was fixed.
    static let contentSchemaVersion = 3
    /// Sessions kept per server; a save evicts beyond this by oldest write.
    static let sessionCapacity = 40

    /// What one cached session holds: the state plus the event-replay
    /// cursors, so a reopened running turn resumes from where it stopped
    /// instead of replaying from zero.
    struct Entry: Codable, Sendable {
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
              entry.schema == Self.contentSchemaVersion else {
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
    fileprivate static func pathComponent(_ raw: String) -> String {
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

/// Complete terminal turns are stored individually in the system caches
/// directory. Reads refresh the file's modification date; the 500 most
/// recently used entries are retained across all servers and sessions.
actor TerminalTurnCache {
    static let capacity = 500
    static let shared = TerminalTurnCache(
        directory: FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("conductor", isDirectory: true)
    )

    private struct Record: Codable {
        let schema: Int
        let entry: TurnEntry
    }

    private let directory: URL
    private let files: FileManager

    init(directory: URL, files: FileManager = .default) {
        self.directory = directory.appendingPathComponent("terminal-turns", isDirectory: true)
        self.files = files
    }

    func load(serverID: String, sessionID: String, turnID: String) -> TurnEntry? {
        let url = fileURL(serverID: serverID, sessionID: sessionID, turnID: turnID)
        guard let data = try? Data(contentsOf: url),
              let record = try? JSONDecoder().decode(Record.self, from: data),
              record.schema == SessionContentCache.contentSchemaVersion,
              record.entry.turn.isTerminal,
              record.entry.turn.turnID == turnID else { return nil }
        try? files.setAttributes([.modificationDate: Date()], ofItemAtPath: url.path)
        return record.entry
    }

    func save(_ entry: TurnEntry, serverID: String, sessionID: String) {
        guard entry.turn.isTerminal else { return }
        let url = fileURL(
            serverID: serverID, sessionID: sessionID, turnID: entry.turn.turnID
        )
        try? files.createDirectory(
            at: url.deletingLastPathComponent(), withIntermediateDirectories: true
        )
        guard let data = try? JSONEncoder().encode(Record(
            schema: SessionContentCache.contentSchemaVersion, entry: entry
        )) else { return }
        guard (try? data.write(to: url, options: .atomic)) != nil else { return }
        evictIfNeeded()
    }

    private func fileURL(serverID: String, sessionID: String, turnID: String) -> URL {
        directory
            .appendingPathComponent(SessionContentCache.pathComponent(serverID), isDirectory: true)
            .appendingPathComponent(SessionContentCache.pathComponent(sessionID), isDirectory: true)
            .appendingPathComponent("\(SessionContentCache.pathComponent(turnID)).json")
    }

    private func evictIfNeeded() {
        guard let enumerator = files.enumerator(
            at: directory, includingPropertiesForKeys: [.contentModificationDateKey]
        ) else { return }
        let entries = enumerator.compactMap { item -> (URL, Date)? in
            guard let url = item as? URL, url.pathExtension == "json",
                  let date = try? url.resourceValues(forKeys: [.contentModificationDateKey])
                    .contentModificationDate else { return nil }
            return (url, date)
        }.sorted { a, b in
            a.1 == b.1 ? a.0.path < b.0.path : a.1 < b.1
        }
        guard entries.count > Self.capacity else { return }
        for (url, _) in entries.prefix(entries.count - Self.capacity) {
            try? files.removeItem(at: url)
        }
    }
}

/// Serializes cache writes away from the main actor. A late scheduled task
/// cannot replace a newer snapshot of the same session.
actor SessionCacheWriter {
    private let cache: SessionContentCache
    private var latestRevision = 0

    init(cache: SessionContentCache) {
        self.cache = cache
    }

    func save(
        _ entry: SessionContentCache.Entry,
        revision: Int,
        serverID: String,
        sessionID: String
    ) {
        guard revision > latestRevision else { return }
        latestRevision = revision
        cache.save(entry, serverID: serverID, sessionID: sessionID)
    }
}

/// Keeps a few recently viewed timelines in memory while the app is open.
/// Unlike the disk cache, these snapshots include the current running turn;
/// the next subscription fills any events missed while its page was closed.
@MainActor
enum RecentSessionStateStore {
    private struct Key: Hashable {
        let serverID: String
        let sessionID: String
    }

    private static let capacity = 8
    private static var entries: [Key: SessionContentCache.Entry] = [:]
    private static var order: [Key] = []

    static func load(serverID: String, sessionID: String) -> SessionContentCache.Entry? {
        let key = Key(serverID: serverID, sessionID: sessionID)
        guard let entry = entries[key] else { return nil }
        order.removeAll { $0 == key }
        order.append(key)
        return entry
    }

    static func save(_ entry: SessionContentCache.Entry, serverID: String, sessionID: String) {
        let key = Key(serverID: serverID, sessionID: sessionID)
        entries[key] = entry
        order.removeAll { $0 == key }
        order.append(key)
        if order.count > capacity {
            entries.removeValue(forKey: order.removeFirst())
        }
    }

    static func remove(serverID: String, sessionID: String) {
        let key = Key(serverID: serverID, sessionID: sessionID)
        entries.removeValue(forKey: key)
        order.removeAll { $0 == key }
    }
}
