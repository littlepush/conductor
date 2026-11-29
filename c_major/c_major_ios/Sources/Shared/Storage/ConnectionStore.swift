import Foundation

/// Stable data used by screenshot UI tests. A test fixture only controls
/// data and network-result presentation; tests still navigate from the
/// regular app shell through visible product entry points.
enum SettingsVisualFixture {
    static let launchArgument = "--settings-visual-fixture"
    static let messageLaunchArgument = "--message-visual-fixture"
    static let messageWorkingDirectoryArgument = "--new-session-working-directory"
    static let sessionsOpenedArgument = "--sessions-opened"
    static let sessionsEmptyArgument = "--sessions-empty"
    static let openSessionArgument = "--open-session"
    static let phoneHeaderConnectionArgument = "--phone-header-connection"
    static let phoneHeaderSignInArgument = "--phone-header-sign-in"
    static let phoneHeaderAccountArgument = "--phone-header-account"
    static let connectionTestPassedArgument = "--connection-test-passed"
    static let conductorSignInNightArgument = "--conductor-sign-in-night"
    static let conductorAccountNightArgument = "--conductor-account-night"
    static let conductorServicesEmptyNightArgument = "--conductor-services-empty-night"
    static let conductorServicesNightArgument = "--conductor-services-night"
    static let conductorServicesExpiredNightArgument = "--conductor-services-expired-night"
    static let runningSessionArgument = "--running-session-campus"
    static let runningSessionNightArgument = "--running-session-campus-night"
    static let stopThisTurnArgument = "--stop-this-turn-campus"
    static let queueDeckArgument = "--queue-deck-campus"
    static let queueDeckLongDraftArgument = "--queue-deck-long-draft"
    static let queueDeckTallArgument = "--queue-deck-tall-campus"
    static let queueEditArgument = "--queue-edit-in-composer-campus"
    static let invalidTemplateArgument = "--settings-template-invalid-destination"

    static var isEnabled: Bool {
        let arguments = ProcessInfo.processInfo.arguments
        return arguments.contains(launchArgument)
            || arguments.contains(messageLaunchArgument)
            || arguments.contains(phoneHeaderConnectionArgument)
            || arguments.contains(phoneHeaderSignInArgument)
            || arguments.contains(phoneHeaderAccountArgument)
            || arguments.contains(connectionTestPassedArgument)
            || arguments.contains(conductorSignInNightArgument)
            || arguments.contains(conductorAccountNightArgument)
            || arguments.contains(conductorServicesEmptyNightArgument)
            || arguments.contains(conductorServicesNightArgument)
            || arguments.contains(conductorServicesExpiredNightArgument)
    }

    static var usesMessageData: Bool {
        ProcessInfo.processInfo.arguments.contains(messageLaunchArgument)
    }

    static var usesMessageWorkingDirectoryData: Bool {
        usesMessageData
            && ProcessInfo.processInfo.arguments.contains(messageWorkingDirectoryArgument)
    }

    static var usesSessionsOpenedData: Bool {
        usesMessageData
            && ProcessInfo.processInfo.arguments.contains(sessionsOpenedArgument)
    }

    static var usesSessionsEmptyData: Bool {
        usesMessageData
            && ProcessInfo.processInfo.arguments.contains(sessionsEmptyArgument)
    }

    static var usesOpenSessionData: Bool {
        usesMessageData
            && ProcessInfo.processInfo.arguments.contains(openSessionArgument)
    }

    static var usesPhoneHeaderConnectionData: Bool {
        ProcessInfo.processInfo.arguments.contains(phoneHeaderConnectionArgument)
    }

    static var usesPhoneHeaderSignInData: Bool {
        ProcessInfo.processInfo.arguments.contains(phoneHeaderSignInArgument)
    }

    static var usesPhoneHeaderAccountData: Bool {
        ProcessInfo.processInfo.arguments.contains(phoneHeaderAccountArgument)
    }

    static var usesConnectionTestPassedData: Bool {
        ProcessInfo.processInfo.arguments.contains(connectionTestPassedArgument)
    }

    static var usesConductorSignInData: Bool {
        usesPhoneHeaderSignInData
            || ProcessInfo.processInfo.arguments.contains(conductorSignInNightArgument)
    }

    static var usesConductorSignInNightData: Bool {
        ProcessInfo.processInfo.arguments.contains(conductorSignInNightArgument)
    }

    static var usesConductorAccountNightData: Bool {
        ProcessInfo.processInfo.arguments.contains(conductorAccountNightArgument)
    }

    static var usesConductorServicesEmptyNightData: Bool {
        ProcessInfo.processInfo.arguments.contains(conductorServicesEmptyNightArgument)
    }

    static var usesConductorServicesNightData: Bool {
        ProcessInfo.processInfo.arguments.contains(conductorServicesNightArgument)
    }

    static var usesConductorServicesExpiredNightData: Bool {
        ProcessInfo.processInfo.arguments.contains(conductorServicesExpiredNightArgument)
    }

    static var usesConductorServicesData: Bool {
        usesConductorServicesEmptyNightData
            || usesConductorServicesNightData
            || usesConductorServicesExpiredNightData
    }

    static var usesConductorAccountData: Bool {
        usesPhoneHeaderAccountData || usesConductorAccountNightData || usesConductorServicesData
    }

    static var usesRunningSessionData: Bool {
        let arguments = ProcessInfo.processInfo.arguments
        return arguments.contains(runningSessionArgument)
            || arguments.contains(runningSessionNightArgument)
            || arguments.contains(stopThisTurnArgument)
    }

    static var usesStopThisTurnData: Bool {
        ProcessInfo.processInfo.arguments.contains(stopThisTurnArgument)
    }

    static var usesQueueDeckData: Bool {
        let arguments = ProcessInfo.processInfo.arguments
        return arguments.contains(queueDeckArgument)
            || arguments.contains(queueDeckLongDraftArgument)
            || arguments.contains(queueDeckTallArgument)
            || arguments.contains(queueEditArgument)
    }

    static var usesQueueDeckTallData: Bool {
        ProcessInfo.processInfo.arguments.contains(queueDeckTallArgument)
    }

    static var usesQueueEditData: Bool {
        ProcessInfo.processInfo.arguments.contains(queueEditArgument)
    }

    static var usesCampusNightData: Bool {
        usesConductorSignInNightData
            || usesConductorAccountNightData
            || usesConductorServicesData
            || ProcessInfo.processInfo.arguments.contains(runningSessionNightArgument)
            || ProcessInfo.processInfo.arguments.contains(queueDeckLongDraftArgument)
    }

    static var visualSensitiveInput: String {
        ProcessInfo.processInfo.environment["CMajorVisualSensitiveInput"] ?? ""
    }

    /// The Message boards use 25 October 2026. Relative session labels in
    /// screenshot tests are calculated from this instant, never wall time.
    static let messageReferenceDate = Date(timeIntervalSince1970: 1_792_929_600)

    static var usesInvalidTemplateDestination: Bool {
        ProcessInfo.processInfo.arguments.contains(invalidTemplateArgument)
    }

    static var server: ServerConnection {
        if usesConductorAccountNightData || usesConductorServicesData {
            return conductorStudioServer
        }
        if usesSessionsOpenedData {
            return settingsServer
        }
        return usesMessageData ? messageServer : settingsServer
    }

    private static let settingsServer = ServerConnection(
        id: UUID(uuidString: "5E7719D8-54D4-4B86-AB8D-19C026C46944")!,
        kind: .direct,
        name: "Studio",
        baseURL: "https://studio.example",
        authKind: .basic,
        username: "Studio operator",
        createdAt: Date(timeIntervalSince1970: 1_798_329_600)
    )

    private static let messageServer = ServerConnection(
        id: UUID(uuidString: "C41FA4C1-C77E-4216-A6E4-B348C36E951B")!,
        kind: .direct,
        name: "Local",
        baseURL: "https://local.example",
        authKind: .none,
        username: "",
        createdAt: Date(timeIntervalSince1970: 1_798_329_600)
    )

    private static let conductorStudioServer = ServerConnection(
        id: UUID(uuidString: "ECF79309-8626-4926-8517-E9939AF15042")!,
        kind: .conductor,
        name: "Studio",
        baseURL: "https://conductor.example/p/studio",
        authKind: .token,
        username: "",
        createdAt: Date(timeIntervalSince1970: 1_795_327_320),
        remoteServiceID: "studio"
    )
}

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
        /// Writing the store file failed. The in-memory state is left
        /// unchanged, so callers never see a save that exists only in
        /// memory.
        case persistenceFailed(String)

        var errorDescription: String? {
            switch self {
            case .invalidRecord(let reason): return reason
            case .unknownServer: return "That connection no longer exists on this device."
            case .persistenceFailed(let reason):
                return "Saving the connection records on this device failed: \(reason)"
            }
        }
    }

    /// On-disk shape of the store file. The selection key is spelled
    /// `activeConnectionID` on disk, matching the design's local field
    /// table (§6.1).
    private struct StoreFile: Codable {
        var servers: [ServerConnection] = []
        var activeServerID: UUID?

        enum CodingKeys: String, CodingKey {
            case servers
            case activeServerID = "activeConnectionID"
        }
    }

    @Published private(set) var servers: [ServerConnection]
    @Published private(set) var activeServerID: UUID?

    private let fileURL: URL

    /// - Parameter directory: Where the store file lives. Defaults to
    ///   `Application Support/CMajor`; tests pass a scratch directory.
    init(directory: URL? = nil) {
        let base = directory ?? Self.defaultDirectory()
        self.fileURL = base.appendingPathComponent("connections.json")
        if directory == nil,
           SettingsVisualFixture.usesPhoneHeaderConnectionData
            || SettingsVisualFixture.usesConnectionTestPassedData {
            self.servers = []
            self.activeServerID = nil
            return
        }
        if directory == nil, SettingsVisualFixture.isEnabled {
            self.servers = [SettingsVisualFixture.server]
            self.activeServerID = SettingsVisualFixture.server.id
            return
        }
        let loaded = Self.load(from: fileURL)
        self.servers = loaded.servers
        self.activeServerID = loaded.activeServerID
        // Selection repair, not validation: the invariant "a non-empty list
        // has an active server" belongs to this store, so a file that lost
        // its selection (older format, hand edit) gets the first server.
        // No caller could receive an error here, so the write stays
        // best-effort; the next regular mutation retries it.
        if activeServerID == nil, let first = servers.first {
            activeServerID = first.id
            try? persist(file: StoreFile(servers: servers, activeServerID: activeServerID))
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

    /// The store's file, read-only for the Storage page's size line
    /// (design §6.2 — local usage comes from the local stores).
    var fileLocation: URL { fileURL }

    /// Look up one connection by id.
    func server(id: UUID) -> ServerConnection? {
        servers.first { $0.id == id }
    }

    /// Inserts or updates a connection record. This is the authoritative
    /// write entry: the returned record is the normalized one that was
    /// persisted. Updates keep list position, id and `createdAt` as passed
    /// in by the caller.
    /// - Throws: `ConnectionStoreError.invalidRecord` when the record breaks
    ///   the address or name rules, or `ConnectionStoreError.persistenceFailed`
    ///   when writing the store file fails (memory state stays unchanged).
    func save(_ record: ServerConnection) throws -> ServerConnection {
        let cleaned = try validated(record)
        var newServers = servers
        if let index = newServers.firstIndex(where: { $0.id == cleaned.id }) {
            newServers[index] = cleaned
        } else {
            newServers.append(cleaned)
        }
        // Write first, publish after: a failed write leaves the previous
        // state visible instead of a record that vanishes on next launch.
        try persist(file: StoreFile(servers: newServers, activeServerID: activeServerID))
        servers = newServers
        return cleaned
    }

    /// Inserts a record and selects it as the active server in one file
    /// write, so the pair cannot be half-committed by a failure in between
    /// (used when adding a connection). The single-write rule is why this
    /// is not `save` + `setActive`.
    /// - Throws: the same errors as `save`.
    func add(_ record: ServerConnection) throws -> ServerConnection {
        let cleaned = try validated(record)
        var newServers = servers
        if let index = newServers.firstIndex(where: { $0.id == cleaned.id }) {
            newServers[index] = cleaned
        } else {
            newServers.append(cleaned)
        }
        try persist(file: StoreFile(servers: newServers, activeServerID: cleaned.id))
        servers = newServers
        activeServerID = cleaned.id
        return cleaned
    }

    /// The record rules every write entry applies: address normalization
    /// (kind-aware — a direct base carries no path, a conductor base keeps
    /// its relay prefix), display-name fallback, username only for Basic,
    /// and creation time at whole-second precision (the same shape the
    /// ISO 8601 file holds, so a record compares equal after being
    /// reloaded from disk). A record with a `remoteServiceID` is a
    /// conductor service added from the account's service list; the id is
    /// kept as the record's identity, and its base must point at that very
    /// service's `/p/{service_id}` path.
    private func validated(_ record: ServerConnection) throws -> ServerConnection {
        // An empty marker behaves like no marker, so a half-written record
        // can never switch rule sets on reload.
        let remoteServiceID = record.remoteServiceID.flatMap {
            $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0
        }
        let normalizedBase: String
        do {
            normalizedBase = try BaseURLNormalizer.normalize(record.baseURL, kind: record.kind)
        } catch {
            throw ConnectionStoreError.invalidRecord(error.localizedDescription)
        }
        if let remoteServiceID {
            // The base of a conductor record must point at its own service:
            // the path is exactly `/p/{serviceID}` (case-insensitive on the
            // id), the shape of conductor's `app_base_url`. The kind-aware
            // rule above accepts any well-formed prefix; this check ties the
            // prefix to the record's identity.
            let path = URL(string: normalizedBase)?.path.lowercased() ?? ""
            guard path == "/p/\(remoteServiceID.lowercased())" else {
                throw ConnectionStoreError.invalidRecord(
                    "The service address must point at the /p/\(remoteServiceID) path."
                )
            }
        }
        guard let host = URL(string: normalizedBase)?.host, !host.isEmpty else {
            throw ConnectionStoreError.invalidRecord("The saved address has no host.")
        }
        var cleaned = record
        cleaned.baseURL = normalizedBase
        cleaned.remoteServiceID = remoteServiceID
        cleaned.name = ServerConnection.resolvedName(record.name, host: host)
        if cleaned.authKind != .basic {
            cleaned.username = ""
        }
        cleaned.createdAt = Date(timeIntervalSince1970: record.createdAt.timeIntervalSince1970.rounded(.down))
        return cleaned
    }

    /// Deletes a connection record. Deleting the active connection selects
    /// the first remaining one; deleting the last one leaves no selection,
    /// which returns the app to the first-launch form.
    /// - Throws: `ConnectionStoreError.unknownServer`, or
    ///   `ConnectionStoreError.persistenceFailed` (memory state unchanged).
    func delete(id: UUID) throws {
        guard servers.contains(where: { $0.id == id }) else {
            throw ConnectionStoreError.unknownServer
        }
        var newServers = servers
        newServers.removeAll { $0.id == id }
        var newActiveServerID = activeServerID
        if newActiveServerID == id {
            newActiveServerID = newServers.first?.id
        }
        try persist(file: StoreFile(servers: newServers, activeServerID: newActiveServerID))
        servers = newServers
        activeServerID = newActiveServerID
    }

    /// The all-or-nothing bulk form of `delete(id:)`: removes every given
    /// record in one file write, so a failed write leaves all records in
    /// place. Unknown ids are ignored. Used by the conductor account flows
    /// to clear the previous account's remote services — a half-deleted
    /// set is exactly the state those flows must never produce.
    /// - Throws: `ConnectionStoreError.persistenceFailed` (memory state
    ///   unchanged).
    func deleteRecords(ids: [UUID]) throws {
        let removed = Set(ids)
        let newServers = servers.filter { !removed.contains($0.id) }
        guard newServers.count != servers.count else { return }
        var newActiveServerID = activeServerID
        if let active = newActiveServerID, removed.contains(active) {
            newActiveServerID = newServers.first?.id
        }
        try persist(file: StoreFile(servers: newServers, activeServerID: newActiveServerID))
        servers = newServers
        activeServerID = newActiveServerID
    }

    /// The rollback partner of `deleteRecords`: re-inserts previously
    /// removed records in one file write. Every record passes the same
    /// write rules as `save`; a record whose id exists again replaces it
    /// in place. `previousActiveServerID` restores the selection the
    /// snapshot was taken with; it applies when that record is present
    /// after the insert (a selection pointing at a record that stayed was
    /// never changed by `deleteRecords`, and `nil` keeps the current
    /// selection). Otherwise the first record becomes active (the
    /// non-empty-list invariant).
    /// - Throws: `ConnectionStoreError.invalidRecord`, or
    ///   `ConnectionStoreError.persistenceFailed` (memory state unchanged).
    func restoreRecords(_ records: [ServerConnection], previousActiveServerID: UUID? = nil) throws {
        guard !records.isEmpty else { return }
        var newServers = servers
        for record in records {
            let cleaned = try validated(record)
            if let index = newServers.firstIndex(where: { $0.id == cleaned.id }) {
                newServers[index] = cleaned
            } else {
                newServers.append(cleaned)
            }
        }
        let requested = previousActiveServerID ?? activeServerID
        let newActiveServerID: UUID?
        if let requested, newServers.contains(where: { $0.id == requested }) {
            newActiveServerID = requested
        } else {
            newActiveServerID = newServers.first?.id
        }
        try persist(file: StoreFile(servers: newServers, activeServerID: newActiveServerID))
        servers = newServers
        activeServerID = newActiveServerID
    }

    /// Selects the active server. The id must point at an existing record.
    /// - Throws: `ConnectionStoreError.unknownServer`, or
    ///   `ConnectionStoreError.persistenceFailed` (memory state unchanged).
    func setActive(id: UUID) throws {
        guard servers.contains(where: { $0.id == id }) else {
            throw ConnectionStoreError.unknownServer
        }
        try persist(file: StoreFile(servers: servers, activeServerID: id))
        activeServerID = id
    }

    /// Writes the store file atomically. The file is tiny, so the write
    /// happens inline on the calling (main) thread. Failures propagate so
    /// the caller can report them — a silently lost mutation would look
    /// saved until the app restarts.
    private func persist(file: StoreFile) throws {
        do {
            let directory = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let data = try Self.encoder.encode(file)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            throw ConnectionStoreError.persistenceFailed(error.localizedDescription)
        }
    }
}
