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
            credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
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

    /// The reserved `accountToken` kind (for the future `kind=conductor`
    /// records) flows through the same manager: credential stored, dropped
    /// when the kind changes away.
    func testAccountTokenKindStoresAndDropsItsCredential() throws {
        var record = makeRecord(authKind: .accountToken)
        record.kind = .conductor
        record.baseURL = "https://relay.example.com/p/abc123"
        try manager.addConnection(record, credential: "acc")
        XCTAssertEqual(manager.credentials.read(for: record.id), "acc")
        let stored = try XCTUnwrap(manager.servers.first { $0.id == record.id })
        let credential = manager.credential(for: stored)
        XCTAssertEqual(credential.authorizationHeader, "Bearer acc")

        record.authKind = .none
        try manager.updateConnection(record, credential: nil)
        XCTAssertNil(manager.credentials.read(for: record.id), "leaving the credential kinds drops the stored secret")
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

    /// The write entry refuses an update that would leave a
    /// credential-needing record without a credential: switching from
    /// `none` with a blank credential field is rejected before anything is
    /// written (review round 2).
    func testUpdateRefusesSwitchToCredentialKindWithoutExplicitCredential() throws {
        let record = makeRecord(authKind: .none)
        try manager.addConnection(record, credential: nil)

        var switched = try XCTUnwrap(manager.servers.first { $0.id == record.id })
        switched.authKind = .token
        XCTAssertThrowsError(try manager.updateConnection(switched, credential: "")) { error in
            guard error is ConnectionManager.ConnectionManagerError else {
                return XCTFail("expected missingCredential, got \(error)")
            }
        }
        XCTAssertEqual(try XCTUnwrap(manager.servers.first { $0.id == record.id }).authKind, .none)
        XCTAssertNil(manager.credentials.read(for: record.id))
    }

    /// A stored secret belongs to its own kind: switching between two
    /// credential kinds with a blank credential field is refused, and both
    /// the record and the stored secret stay untouched.
    func testUpdateRefusesSwitchBetweenCredentialKindsWithBlankCredential() throws {
        let record = makeRecord(authKind: .token)
        try manager.addConnection(record, credential: "tok")

        var switched = try XCTUnwrap(manager.servers.first { $0.id == record.id })
        switched.authKind = .basic
        switched.username = "alice"
        XCTAssertThrowsError(try manager.updateConnection(switched, credential: "")) { error in
            guard error is ConnectionManager.ConnectionManagerError else {
                return XCTFail("expected missingCredential, got \(error)")
            }
        }
        XCTAssertEqual(try XCTUnwrap(manager.servers.first { $0.id == record.id }).authKind, .token)
        XCTAssertEqual(manager.credentials.read(for: record.id), "tok")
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
        let credentials = CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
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
            kind: .conductor,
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

/// The conductor sign-in switch: atomic record removal, commit, and the
/// rollback that keeps the previous account complete on every failure
/// path.
extension ConnectionManagerTests {
    /// Like `makeWiredManager`, but the account store and the record
    /// store live in separate directories, so a test can make only the
    /// account commit fail while record writes keep working. The scratch
    /// directory lives under $HOME/.agents/tmp/ (the project's temp-file
    /// rule); the caller removes it in a defer after restoring access.
    private func makeSplitWiredManager() throws -> (ConnectionManager, ConductorAccountStore, CredentialStore, URL) {
        // The project temp area under the process home ($HOME/.agents/tmp;
        // the simulator maps HOME to its own container).
        let home = ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory()
        let accountDirectory = URL(fileURLWithPath: home, isDirectory: true)
            .appendingPathComponent(".agents/tmp/cmajor-acct-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: accountDirectory, withIntermediateDirectories: true)
        let credentials = CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
        let account = ConductorAccountStore(
            directory: accountDirectory,
            credentials: credentials,
            session: MockURLProtocol.makeSession()
        )
        let manager = ConnectionManager(
            store: ConnectionStore(directory: directory),
            credentials: credentials,
            conductorAccount: account
        )
        return (manager, account, credentials, accountDirectory)
    }

    private func setWritable(_ path: String, _ writable: Bool) throws {
        try FileManager.default.setAttributes(
            [.posixPermissions: writable ? 0o755 : 0o555],
            ofItemAtPath: path
        )
    }

    /// Stubs the exchange for a switch to a different account (u2/bob).
    private func stubSwitchExchange() {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 201, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            let body = #"{"token": "tok-B", "expires_at": "2031-01-01T00:00:00.000Z", "user": {"id": "u2", "email": "bob@example.com"}}"#
            return (response, Data(body.utf8))
        }
    }

    func testConductorSignInSwitchSucceedsAndRemovesTheOldRecords() async throws {
        let (manager, account, credentials) = makeWiredManager()
        try await signInForTest(account, server: "https://conductor.example.com")
        let local = makeRecord(authKind: .none)
        try manager.addConnection(local, credential: nil)
        _ = try manager.addRemoteService(makeService())

        stubSwitchExchange()
        try await manager.conductorSignIn(
            email: "bob@example.com", password: "another-pass-1", serverBaseURL: "https://conductor.example.com"
        )
        MockURLProtocol.reset()

        XCTAssertEqual(account.account?.email, "bob@example.com", "the new account is committed")
        XCTAssertEqual(credentials.read(account: ConductorAccountStore.tokenKey), "tok-B", "the new token is active")
        XCTAssertEqual(manager.servers.map(\.id), [local.id], "the previous account's remote records are gone")
        XCTAssertEqual(manager.activeServer?.id, local.id)
    }

    func testConductorSignInAbortsWhenTheRecordRemovalFails() async throws {
        let (manager, account, credentials) = makeWiredManager()
        try await signInForTest(account, server: "https://conductor.example.com")
        let local = makeRecord(authKind: .none)
        try manager.addConnection(local, credential: nil)
        let remote = try manager.addRemoteService(makeService())

        try setWritable(directory.path, false)
        defer { try? setWritable(directory.path, true) }
        stubSwitchExchange()
        do {
            try await manager.conductorSignIn(
                email: "bob@example.com", password: "another-pass-1", serverBaseURL: "https://conductor.example.com"
            )
            XCTFail("the unwritable record store must fail the removal")
        } catch {
            // Expected: the flow aborts before anything changed.
        }
        try setWritable(directory.path, true)
        MockURLProtocol.reset()

        XCTAssertEqual(account.account?.email, "ada@example.com", "the previous account is still committed")
        XCTAssertEqual(credentials.read(account: ConductorAccountStore.tokenKey), "issued-token", "the previous token is untouched")
        XCTAssertEqual(manager.servers.map(\.id), [local.id, remote.id], "nothing was removed (atomic write)")
        XCTAssertEqual(manager.activeServer?.id, remote.id, "the selection is unchanged")
    }

    func testConductorSignInRollsBackRecordsWhenTheCommitFails() async throws {
        let (manager, account, credentials, accountDirectory) = try makeSplitWiredManager()
        defer {
            try? setWritable(accountDirectory.path, true)
            try? FileManager.default.removeItem(at: accountDirectory)
        }
        try await signInForTest(account, server: "https://conductor.example.com")
        let local = makeRecord(authKind: .none)
        try manager.addConnection(local, credential: nil)
        let remote = try manager.addRemoteService(makeService())
        let snapshot = manager.remoteServiceRecordsSnapshot()

        // The account store's directory becomes unwritable: the removal
        // (record store) succeeds, the commit (account store) fails, and
        // the flow must put the records — and the selection — back.
        try setWritable(accountDirectory.path, false)
        stubSwitchExchange()
        do {
            try await manager.conductorSignIn(
                email: "bob@example.com", password: "another-pass-1", serverBaseURL: "https://conductor.example.com"
            )
            XCTFail("the unwritable account store must fail the commit")
        } catch {
            // Expected: the removal rolled back, the old account stays.
        }
        try setWritable(accountDirectory.path, true)
        MockURLProtocol.reset()

        XCTAssertEqual(manager.servers.map(\.id), [local.id, remote.id], "the removed records were rolled back")
        XCTAssertEqual(manager.servers.last, remote, "the rolled-back record matches the snapshot")
        XCTAssertEqual(snapshot.records.map(\.id), [remote.id])
        XCTAssertEqual(snapshot.activeServerID, remote.id)
        XCTAssertEqual(account.account?.email, "ada@example.com", "the previous account is still committed")
        XCTAssertEqual(credentials.read(account: ConductorAccountStore.tokenKey), "issued-token", "the commit restored the previous token")
        XCTAssertEqual(manager.activeServer?.id, remote.id, "the selection the snapshot was taken with is restored")
    }

    /// The rollback wrapper is where the two failures combine: a rollback
    /// that itself fails must not mask the commit error, and the combined
    /// message must point at the recovery path.
    func testRollbackFailureCombinesBothErrorsWithoutMaskingTheCommit() throws {
        let manager = makeManager()
        let commitError = PodiumAPIError.timeout

        // A record the store rejects on write (its base does not point at
        // the service's own /p path) makes the rollback write fail, the
        // way an unwritable directory would.
        let brokenRecord = ServerConnection(
            id: UUID(),
            kind: .conductor,
            name: "Broken",
            baseURL: "https://conductor.example.com",
            authKind: .token,
            username: "",
            createdAt: Date(),
            remoteServiceID: "5ef50000-0000-4000-8000-000000000001"
        )
        let failingSnapshot = ConnectionManager.RemoteServicesSnapshot(
            records: [brokenRecord],
            activeServerID: brokenRecord.id
        )
        let thrownRollback = manager.rollbackAfterFailedCommit(failingSnapshot, commitError: commitError)
        guard let thrownError = thrownRollback as? ConnectionManager.ConnectionManagerError,
              case .signInRollbackFailed(let commit, let restore) = thrownError
        else {
            return XCTFail("expected signInRollbackFailed when the rollback write fails, got \(thrownRollback)")
        }
        XCTAssertEqual(commit, commitError.requestMessage, "the commit error stays the headline")
        XCTAssertFalse(restore.isEmpty)
        XCTAssertTrue(
            ConnectionManager.ConnectionManagerError.signInRollbackFailed(commit: commit, restore: restore)
                .errorDescription?.contains("still signed in") ?? false,
            "the message points at the recovery path"
        )

        // A rollback that succeeds (an empty snapshot touches nothing)
        // returns the commit error unchanged.
        let emptySnapshot = ConnectionManager.RemoteServicesSnapshot(records: [], activeServerID: nil)
        XCTAssertEqual(
            manager.rollbackAfterFailedCommit(emptySnapshot, commitError: commitError) as? PodiumAPIError,
            commitError,
            "a working rollback does not mask or wrap the commit error"
        )
    }

    func testConductorSignInWithoutAnAccountStoreThrows() async throws {
        let manager = makeManager()
        do {
            try await manager.conductorSignIn(email: "a@b.c", password: "password-12", serverBaseURL: "https://conductor.example.com")
            XCTFail("a manager without an account store cannot sign in")
        } catch let error as ConnectionManager.ConnectionManagerError {
            XCTAssertEqual(error, .conductorAccountMissing, "\(error)")
        }
    }
}
