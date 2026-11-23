import Combine
import XCTest
@testable import c_major_ios

@MainActor
final class ConnectionManagerTests: XCTestCase {
    private var directory: URL!
    private var manager: ConnectionManager!

    override func setUp() async throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-manager-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        manager = makeManager()
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: directory)
    }

    private func makeManager() -> ConnectionManager {
        ConnectionManager(
            store: ConnectionStore(directory: directory),
            credentials: CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)")
        )
    }

    private func makeRecord(authKind: AuthKind = .none) -> ServerConnection {
        ServerConnection(
            id: UUID(),
            name: "Test",
            baseURL: "http://192.168.1.5:4099",
            authKind: authKind,
            username: authKind == .basic ? "alice" : "",
            createdAt: Date()
        )
    }

    func testAddWithoutCredentialSavesRecordAndSelectsIt() throws {
        let record = makeRecord()
        try manager.addConnection(record, credential: nil)
        let stored = manager.servers.first
        XCTAssertNotNil(stored)
        // The stored record is the normalized one (the store also truncates
        // the creation time to the whole seconds the file holds), so the
        // field values — not object identity — are what the test checks.
        XCTAssertEqual(stored?.name, "Test")
        XCTAssertEqual(stored?.baseURL, "http://192.168.1.5:4099")
        XCTAssertEqual(stored?.authKind, AuthKind.none)
        XCTAssertEqual(manager.activeServer?.id, record.id, "a new connection becomes the active server")
        XCTAssertNil(manager.credentials.read(for: record.id))
    }

    func testAddWithTokenStoresCredential() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")
        XCTAssertEqual(manager.credentials.read(for: record.id), "tok")
    }

    func testAddWithoutRequiredCredentialFailsCleanly() throws {
        let record = makeRecord(authKind: .basic)
        XCTAssertThrowsError(try manager.addConnection(record, credential: nil)) { error in
            guard error is ConnectionManager.ConnectionManagerError else {
                return XCTFail("expected missingCredential, got \(error)")
            }
        }
        XCTAssertTrue(manager.servers.isEmpty, "no half-written record is left behind")
        XCTAssertNil(manager.credentials.read(for: record.id))
    }

    func testUpdateDropsCredentialWhenAuthKindChangesToNone() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        var edited = record
        edited.authKind = .none
        try manager.updateConnection(edited, credential: nil)
        XCTAssertNil(manager.credentials.read(for: record.id), "the stored token is deleted when the kind no longer needs one")
    }

    func testUpdateKeepsStoredCredentialWhenBlank() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        var edited = record
        edited.name = "Renamed"
        try manager.updateConnection(edited, credential: nil)
        XCTAssertEqual(manager.credentials.read(for: record.id), "tok", "a blank credential field on edit keeps the stored token")
    }

    func testDeleteRemovesCredentialAndRecord() throws {
        let first = makeRecord(authKind: .token)
        try manager.addConnection(first, credential: "tok-1")
        let second = makeRecord(authKind: .basic)
        try manager.addConnection(second, credential: "pass-1")
        XCTAssertEqual(manager.activeServer?.id, second.id)

        try manager.deleteConnection(id: second.id)
        XCTAssertNil(manager.credentials.read(for: second.id))
        XCTAssertEqual(manager.activeServer?.id, first.id, "the selection falls back to the first remaining connection")
    }

    func testStoreChangesAreForwardedToObservers() throws {
        // Views observe the manager, so a store change must reach the
        // manager's objectWillChange — otherwise a first successful save
        // would leave the first-launch form on screen.
        var changeCount = 0
        let cancellable = manager.objectWillChange.sink { _ in changeCount += 1 }
        defer { cancellable.cancel() }

        let record = makeRecord()
        try manager.addConnection(record, credential: nil)
        XCTAssertGreaterThanOrEqual(changeCount, 1, "saving a connection publishes a change")

        changeCount = 0
        try manager.deleteConnection(id: record.id)
        XCTAssertGreaterThanOrEqual(changeCount, 1, "deleting a connection publishes a change")

        changeCount = 0
        try manager.addConnection(makeRecord(), credential: nil)
        let activeID = try XCTUnwrap(manager.activeServer?.id)
        try manager.selectActive(id: activeID)
        XCTAssertGreaterThanOrEqual(changeCount, 1, "selecting the active server publishes a change")
    }

    func testAddConnectionReportsPersistenceFailureAndWritesNothing() throws {
        // Block the store file path so the record write fails; the
        // credential must not survive either.
        let storeFile = directory.appendingPathComponent("connections.json")
        try FileManager.default.createDirectory(at: storeFile, withIntermediateDirectories: true)

        let record = makeRecord(authKind: .token)
        XCTAssertThrowsError(try manager.addConnection(record, credential: "tok"))
        XCTAssertTrue(manager.servers.isEmpty, "no record is left behind when the store cannot be written")
        XCTAssertNil(manager.credentials.read(for: record.id), "no credential is left behind either")
    }

    func testDeleteFailureRestoresCredentialAndKeepsRecord() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        // Block the store file so the record delete fails after the
        // credential was already removed.
        let storeFile = directory.appendingPathComponent("connections.json")
        try FileManager.default.removeItem(at: storeFile)
        try FileManager.default.createDirectory(at: storeFile, withIntermediateDirectories: true)

        XCTAssertThrowsError(try manager.deleteConnection(id: record.id))
        XCTAssertEqual(manager.servers.count, 1, "the original record stays when the delete fails")
        XCTAssertEqual(manager.servers[0].id, record.id)
        XCTAssertEqual(
            manager.credentials.read(for: record.id),
            "tok",
            "the stored credential is restored, leaving the original connection usable"
        )
    }
}

/// Remote service records (conductor, design §6/§8): adding selects them,
/// the bearer token resolves from the account store at request time, and
/// sign-out removes them while local records stay.
extension ConnectionManagerTests {
    /// A manager wired to a conductor account store in the same scratch
    /// directory (unique Keychain service, mock-routed session).
    private func makeWiredManager() -> (ConnectionManager, ConductorAccountStore, CredentialStore) {
        let credentials = CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)")
        let account = ConductorAccountStore(
            directory: directory,
            credentials: credentials,
            session: MockURLProtocol.makeSession()
        )
        let manager = ConnectionManager(
            store: ConnectionStore(directory: directory),
            credentials: credentials,
            conductorAccount: account
        )
        return (manager, account, credentials)
    }

    /// Signs the wired account in against `server` through the mock
    /// transport, so the store holds a usable account record.
    private func signInForTest(
        _ account: ConductorAccountStore,
        server: String,
        userID: String = "u1"
    ) async throws {
        MockURLProtocol.reset()
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 201, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            let body = #"{"token": "issued-token", "expires_at": "2030-01-01T00:00:00.000Z", "user": {"id": "\#(userID)", "email": "ada@example.com"}}"#
            return (response, Data(body.utf8))
        }
        try await account.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: server)
        MockURLProtocol.reset()
    }

    private func makeService(online: Bool = true) -> ConductorService {
        ConductorService(
            id: "5ef50000-0000-4000-8000-000000000001",
            deviceID: "d0000000-0000-4000-8000-000000000002",
            name: "Studio",
            online: online,
            lastSeenAt: "2026-11-22T14:02:00.000Z",
            webURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001/web/",
            appBaseURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001"
        )
    }

    func testAddRemoteServiceStoresRecordSelectsItAndNeedsNoSecret() throws {
        let (manager, _, credentials) = makeWiredManager()
        let saved = try manager.addRemoteService(makeService())

        XCTAssertEqual(manager.activeServer?.id, saved.id, "adding a service makes it the active server")
        XCTAssertEqual(saved.baseURL, "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001")
        XCTAssertEqual(saved.remoteServiceID, "5ef50000-0000-4000-8000-000000000001")
        XCTAssertEqual(saved.authKind, .token)
        XCTAssertNil(credentials.read(for: saved.id), "no secret is copied into the record")
        XCTAssertNotNil(manager.remoteServiceRecord(id: saved.remoteServiceID ?? ""), "the Added state resolves")
    }

    func testRemoteCredentialResolvesTheAccountToken() async throws {
        let (manager, account, credentials) = makeWiredManager()
        try await signInForTest(account, server: "https://conductor.example.com")
        _ = try manager.addRemoteService(makeService())

        // The record lives on the signed-in account's own server: the
        // account token resolves.
        XCTAssertEqual(
            manager.credential(for: manager.servers[0]).authorizationHeader,
            "Bearer issued-token",
            "the remote record sends the account token"
        )

        // Without a stored token nothing attaches: 401 is the visible
        // sign-in-again path.
        try credentials.delete(account: ConductorAccountStore.tokenKey)
        XCTAssertNil(manager.credential(for: manager.servers[0]).authorizationHeader)
    }

    func testRecordFromAnotherServerNeverReceivesTheAccountToken() async throws {
        let (manager, account, credentials) = makeWiredManager()
        try await signInForTest(account, server: "https://conductor.example.com")
        _ = try manager.addRemoteService(makeService())

        // A record left over from a previous account points at another
        // conductor server. Even with the new token present, it must not
        // travel there.
        let stale = ServerConnection(
            id: UUID(),
            name: "Old",
            baseURL: "https://old.example.com/p/5ef50000-0000-4000-8000-000000000009",
            authKind: .token,
            username: "",
            createdAt: Date(),
            remoteServiceID: "5ef50000-0000-4000-8000-000000000009"
        )
        _ = try manager.store.add(stale)
        try credentials.save("account-token", account: ConductorAccountStore.tokenKey)

        XCTAssertNil(
            manager.credential(for: stale).authorizationHeader,
            "the new token must not be sent to the old server"
        )
        XCTAssertEqual(
            manager.credential(for: manager.servers[0]).authorizationHeader,
            "Bearer account-token",
            "records on the account's own server keep working"
        )
    }

    func testLocalRecordCredentialIsUnaffectedByTheAccountToken() throws {
        let (manager, _, credentials) = makeWiredManager()
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "local-tok")
        try credentials.save("account-token", account: ConductorAccountStore.tokenKey)
        XCTAssertEqual(
            manager.credential(for: record).authorizationHeader,
            "Bearer local-tok",
            "a local record keeps using its own stored credential"
        )
    }

    func testDeleteRemoteServicesKeepsLocalRecords() throws {
        let (manager, _, _) = makeWiredManager()
        let local = makeRecord(authKind: .none)
        try manager.addConnection(local, credential: nil)
        let remoteA = try manager.addRemoteService(makeService())
        let remoteB = try manager.addRemoteService(ConductorService(
            id: "5ef50000-0000-4000-8000-000000000009",
            deviceID: "d9",
            name: "build-box",
            online: false,
            lastSeenAt: nil,
            webURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000009/web/",
            appBaseURL: "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000009"
        ))

        try manager.deleteRemoteServices()

        XCTAssertEqual(manager.servers.map(\.id), [local.id], "only the remote records go away")
        XCTAssertNil(manager.remoteServiceRecord(id: remoteA.remoteServiceID ?? ""))
        XCTAssertNil(manager.remoteServiceRecord(id: remoteB.remoteServiceID ?? ""))
    }

    func testAddRemoteServiceWithBrokenBaseFailsCleanly() throws {
        let (manager, _, _) = makeWiredManager()
        let good = makeService()
        let broken = ConductorService(
            id: good.id,
            deviceID: good.deviceID,
            name: good.name,
            online: true,
            lastSeenAt: nil,
            webURL: good.webURL,
            appBaseURL: "https://conductor.example.com/other/path"
        )
        XCTAssertThrowsError(try manager.addRemoteService(broken))
        XCTAssertTrue(manager.servers.isEmpty, "a rejected service record leaves nothing behind")
    }
}
