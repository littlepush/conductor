import Foundation

/// Local storage for connection records and the active server choice
/// (design §4.1). One JSON file in Application Support; credentials are
/// never written here.
///
/// This store is the single write entry for connection records: `save`
/// applies the record rules (address normalization, display-name fallback,
/// username only for Basic) before anything touches disk. Read paths only
/// consume what has been saved.
@MainActor
final class ConnectionStore: ObservableObject {
    enum ConnectionStoreError: LocalizedError, Equatable {
        case invalidRecord(String)
        case unknownServer

        var errorDescription: String? {
            switch self {
            case .invalidRecord(let reason): return reason
            case .unknownServer: return "That connection no longer exists on this device."
            }
        }
    }

    /// On-disk shape of the store file.
    private struct StoreFile: Codable {
        var servers: [ServerConnection] = []
        var activeServerID: UUID?
    }

    @Published private(set) var servers: [ServerConnection]
    @Published private(set) var activeServerID: UUID?

    private let fileURL: URL

    /// - Parameter directory: Where the store file lives. Defaults to
    ///   `Application Support/CMajor`; tests pass a scratch directory.
    init(directory: URL? = nil) {
        let base = directory ?? Self.defaultDirectory()
        self.fileURL = base.appendingPathComponent("connections.json")
        let loaded = Self.load(from: fileURL)
        self.servers = loaded.servers
        self.activeServerID = loaded.activeServerID
        // Selection repair, not validation: the invariant "a non-empty list
        // has an active server" belongs to this store, so a file that lost
        // its selection (older format, hand edit) gets the first server.
        if activeServerID == nil, let first = servers.first {
            activeServerID = first.id
            persist(file: StoreFile(servers: servers, activeServerID: activeServerID))
        }
    }

    private static func defaultDirectory() -> URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("CMajor", isDirectory: true)
    }

    /// One configured coder pair, shared by load and persist, so the ISO
    /// 8601 date shape matches on both sides (the design stores `createdAt`
    /// as UTC ISO 8601).
    private static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        return encoder
    }()

    private static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }()

    private static func load(from fileURL: URL) -> (servers: [ServerConnection], activeServerID: UUID?) {
        guard let data = try? Data(contentsOf: fileURL) else {
            return ([], nil)
        }
        do {
            let file = try decoder.decode(StoreFile.self, from: data)
            return (file.servers, file.activeServerID)
        } catch {
            // A file we cannot read is kept aside instead of being silently
            // overwritten, so nothing is lost; the store starts empty.
            let backup = fileURL.deletingPathExtension().appendingPathExtension("corrupt.json")
            try? FileManager.default.removeItem(at: backup)
            try? FileManager.default.moveItem(at: fileURL, to: backup)
            return ([], nil)
        }
    }

    /// The active connection, when one is selected.
    var activeServer: ServerConnection? {
        guard let id = activeServerID else { return nil }
        return servers.first { $0.id == id }
    }

    /// Look up one connection by id.
    func server(id: UUID) -> ServerConnection? {
        servers.first { $0.id == id }
    }

    /// Inserts or updates a connection record. This is the authoritative
    /// write entry: the returned record is the normalized one that was
    /// persisted. Updates keep list position, id and `createdAt` as passed
    /// in by the caller.
    /// - Throws: `ConnectionStoreError.invalidRecord` when the record breaks
    ///   the address or name rules.
    func save(_ record: ServerConnection) throws -> ServerConnection {
        let normalizedBase: String
        do {
            normalizedBase = try BaseURLNormalizer.normalize(record.baseURL)
        } catch {
            throw ConnectionStoreError.invalidRecord(error.localizedDescription)
        }
        guard let host = URL(string: normalizedBase)?.host, !host.isEmpty else {
            throw ConnectionStoreError.invalidRecord("The saved address has no host.")
        }
        var cleaned = record
        cleaned.baseURL = normalizedBase
        cleaned.name = ServerConnection.resolvedName(record.name, host: host)
        if cleaned.authKind != .basic {
            cleaned.username = ""
        }
        // The creation time is stored at whole-second precision — the same
        // shape the ISO 8601 file holds — so a record compares equal after
        // being reloaded from disk.
        cleaned.createdAt = Date(timeIntervalSince1970: record.createdAt.timeIntervalSince1970.rounded(.down))

        if let index = servers.firstIndex(where: { $0.id == cleaned.id }) {
            servers[index] = cleaned
        } else {
            servers.append(cleaned)
        }
        persist(file: StoreFile(servers: servers, activeServerID: activeServerID))
        return cleaned
    }

    /// Deletes a connection record. Deleting the active connection selects
    /// the first remaining one; deleting the last one leaves no selection,
    /// which returns the app to the first-launch form.
    func delete(id: UUID) throws {
        guard servers.contains(where: { $0.id == id }) else {
            throw ConnectionStoreError.unknownServer
        }
        servers.removeAll { $0.id == id }
        if activeServerID == id {
            activeServerID = servers.first?.id
        }
        persist(file: StoreFile(servers: servers, activeServerID: activeServerID))
    }

    /// Selects the active server. The id must point at an existing record.
    func setActive(id: UUID) throws {
        guard servers.contains(where: { $0.id == id }) else {
            throw ConnectionStoreError.unknownServer
        }
        activeServerID = id
        persist(file: StoreFile(servers: servers, activeServerID: activeServerID))
    }

    /// Writes the store file atomically. The file is tiny, so the write
    /// happens inline on the calling (main) thread.
    private func persist(file: StoreFile) {
        do {
            let directory = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let data = try Self.encoder.encode(file)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            // Losing the last mutation is better than losing the app state:
            // the in-memory lists stay correct, and the next mutation retries
            // the write. Nothing is logged with credentials because none of
            // this data contains secrets.
        }
    }
}
