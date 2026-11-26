import XCTest
@testable import c_major_ios

/// The conductor account store: token exchange, persistence (record file
/// without secrets + Keychain token), service list handling and sign-out
/// rules (design §6: server failure keeps the full state for a retry).
@MainActor
final class ConductorAccountStoreTests: XCTestCase {
    private var directory: URL!
    private var credentials: CredentialStore!

    override func setUp() async throws {
        MockURLProtocol.reset()
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-conductor-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        credentials = CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
    }

    private func makeStore() -> ConductorAccountStore {
        ConductorAccountStore(
            directory: directory,
            credentials: credentials,
            session: MockURLProtocol.makeSession()
        )
    }

    private static let serviceItem = """
    {
      "id": "5ef50000-0000-4000-8000-000000000001",
      "device_id": "d0000000-0000-4000-8000-000000000002",
      "name": "Studio",
      "online": true,
      "last_seen_at": "2026-11-22T14:02:00.000Z",
      "web_url": "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001/web/",
      "app_base_url": "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001"
    }
    """

    private func tokenResponse(expiresAt: String = "2030-01-01T00:00:00.000Z") -> String {
        """
    {"token": "issued-token", "expires_at": "\(expiresAt)", "user": {"id": "u1", "email": "ada@example.com"}}
    """
    }

    private func stubTokenExchange(status: Int, body: String) {
        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/api/conductor/app-tokens")
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
            let payload = try XCTUnwrap(String(data: MockURLProtocol.body(of: request), encoding: .utf8))
            XCTAssertTrue(payload.contains(#""email":"ada@example.com""#), "the exchange posts the typed email: \(payload)")
            return try Self.response(for: request, status: status, body: body)
        }
    }

    private static func response(for request: URLRequest, status: Int, body: String) throws -> (HTTPURLResponse, Data) {
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: status,
            httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": "application/json"]
        )!
        return (response, Data(body.utf8))
    }

    func testSignInStoresAccountRecordAndKeychainToken() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "  ada@example.com  ", password: "password-12", serverBaseURL: "https://conductor.example.com/")

        XCTAssertEqual(store.account?.email, "ada@example.com", "the email is trimmed and stored as typed by the account")
        XCTAssertEqual(store.account?.serverBaseURL, "https://conductor.example.com", "the origin is normalized (trailing slash removed)")
        XCTAssertEqual(store.account?.tokenExpiresAt, ConductorDate.parse("2030-01-01T00:00:00.000Z"))
        XCTAssertEqual(store.token, "issued-token", "the token lives in the Keychain")
        XCTAssertFalse(store.isExpired)

        // The record survives a fresh store instance; the token does not
        // travel in the file.
        let reopened = makeStore()
        XCTAssertEqual(reopened.account, store.account)
        XCTAssertTrue(reopened.isSignedIn)
    }

    func testSignInWrongPasswordThrowsAndStoresNothing() async throws {
        stubTokenExchange(status: 401, body: #"{"error": {"code": "unauthorized", "message": "email or password is incorrect"}}"#)
        let store = makeStore()

        do {
            try await store.signIn(email: "ada@example.com", password: "wrong-password", serverBaseURL: "https://conductor.example.com")
            XCTFail("a 401 exchange must throw")
        } catch let error as ConductorAccountStore.ConductorAccountError {
            XCTAssertEqual(error, .invalidCredentials)
        }
        XCTAssertNil(store.account)
        XCTAssertNil(store.token)
    }

    func testSignInWithUnusableAddressThrowsBeforeAnyRequest() async throws {
        let store = makeStore()
        do {
            try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "conductor.example.com")
            XCTFail("a scheme-less address must be rejected")
        } catch {
            XCTAssertTrue(error.requestMessage.contains("scheme"), "the address rule error surfaces: \(error)")
        }
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty, "no request goes out for an invalid address")
    }

    func testLoadServicesDecodesTheAccountList() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")

        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/conductor/services",
            status: 200,
            body: #"{"items": [\#(Self.serviceItem)]}"#
        )
        await store.loadServices()

        XCTAssertEqual(store.services.count, 1)
        let service = try XCTUnwrap(store.services.first)
        XCTAssertEqual(service.id, "5ef50000-0000-4000-8000-000000000001")
        XCTAssertEqual(service.name, "Studio")
        XCTAssertTrue(service.online)
        XCTAssertEqual(service.appBaseURL, "https://conductor.example.com/p/5ef50000-0000-4000-8000-000000000001")
        XCTAssertEqual(service.lastSeenDate, ConductorDate.parse("2026-11-22T14:02:00.000Z"))
        XCTAssertNil(store.loadError)
        XCTAssertFalse(store.isExpired)

        let sent = try XCTUnwrap(MockURLProtocol.recordedRequests.last)
        XCTAssertEqual(sent.value(forHTTPHeaderField: "Authorization"), "Bearer issued-token")
    }

    func testLoadServicesMarksSessionExpiredOn401AndKeepsRows() async throws {
        stubTokenExchange(status: 201, body: tokenResponse(expiresAt: "2020-01-01T00:00:00.000Z"))
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")

        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/conductor/services",
            status: 200,
            body: #"{"items": [\#(Self.serviceItem)]}"#
        )
        await store.loadServices()
        XCTAssertEqual(store.services.count, 1)

        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/conductor/services",
            status: 401,
            body: #"{"error": {"code": "unauthorized", "message": "the token is no longer valid"}}"#
        )
        await store.loadServices()

        XCTAssertTrue(store.sessionExpired)
        XCTAssertTrue(store.isExpired)
        XCTAssertTrue(store.needsSignIn)
        XCTAssertEqual(store.services.count, 1, "the rows stay so the page can show them dimmed")
    }

    func testLoadServicesKeepsRowsOnTransportFailure() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")

        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/conductor/services",
            status: 200,
            body: #"{"items": [\#(Self.serviceItem)]}"#
        )
        await store.loadServices()

        MockURLProtocol.handler = { _ in throw URLError(.notConnectedToInternet) }
        await store.loadServices()

        XCTAssertFalse(store.isExpired)
        XCTAssertNotNil(store.loadError, "the failure text is shown on the services page")
        XCTAssertEqual(store.services.count, 1, "the last fetched list is kept")
    }

    func testLoadServicesWithoutTokenMarksExpired() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")
        try credentials.delete(account: ConductorAccountStore.tokenKey)

        await store.loadServices()
        XCTAssertTrue(store.isExpired, "a missing token cannot recover; the page shows the sign-in path")
    }

    func testSignOutRevokesTheTokenAndClearsEverything() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")

        MockURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/api/conductor/app-tokens/current")
            XCTAssertEqual(request.httpMethod, "DELETE")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer issued-token")
            return try Self.response(for: request, status: 204, body: "")
        }
        try await store.signOut()

        XCTAssertNil(store.account)
        XCTAssertNil(store.token)
        XCTAssertNil(store.services.first)
        let accountFile = directory.appendingPathComponent("conductor-account.json")
        XCTAssertFalse(FileManager.default.fileExists(atPath: accountFile.path))
    }

    func testSignOutWithExpiredTokenStillClearsLocally() async throws {
        stubTokenExchange(status: 201, body: tokenResponse(expiresAt: "2020-01-01T00:00:00.000Z"))
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")

        MockURLProtocol.handler = MockURLProtocol.jsonHandler(
            for: "/api/conductor/app-tokens/current",
            status: 401,
            body: #"{"error": {"code": "unauthorized", "message": "the token is no longer valid"}}"#
        )
        try await store.signOut()

        XCTAssertNil(store.account, "a 401 on revoke means the token is already gone server-side")
        XCTAssertNil(store.token)
    }

    func testSignOutKeepsEverythingWhenTheServerIsUnreachable() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")

        MockURLProtocol.handler = { _ in throw URLError(.notConnectedToInternet) }
        do {
            try await store.signOut()
            XCTFail("an unreachable conductor must surface as an error")
        } catch {
            // Expected: the caller shows the message and the state stays.
        }
        XCTAssertTrue(store.isSignedIn, "nothing is lost: the account stays for a retry")
        XCTAssertEqual(store.token, "issued-token")
    }

    func testSignInReplacesAPreviousAccount() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")

        MockURLProtocol.handler = { request in
            let payload = try XCTUnwrap(String(data: MockURLProtocol.body(of: request), encoding: .utf8))
            XCTAssertTrue(payload.contains(#""email":"bob@example.com""#))
            let response = """
            {"token": "second-token", "expires_at": "2031-02-02T00:00:00.000Z", "user": {"id": "u2", "email": "bob@example.com"}}
            """
            return try Self.response(for: request, status: 201, body: response)
        }
        try await store.signIn(email: "bob@example.com", password: "another-pass-1", serverBaseURL: "https://other.example.com")

        XCTAssertEqual(store.account?.email, "bob@example.com")
        XCTAssertEqual(store.account?.serverBaseURL, "https://other.example.com")
        XCTAssertEqual(store.token, "second-token")
    }

    func testIsExpiredByStoredDate() async throws {
        stubTokenExchange(status: 201, body: tokenResponse(expiresAt: "2020-01-01T00:00:00.000Z"))
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")
        XCTAssertTrue(store.isExpired, "a token whose expiry date passed cannot be used")
        XCTAssertTrue(store.needsSignIn)
    }
}

final class ConductorServicesBottomActionTests: XCTestCase {
    func testEmptyServiceListUsesNavigationOnly() {
        XCTAssertEqual(
            ConductorServicesBottomAction.resolve(isExpired: false, hasServices: false),
            .none
        )
    }

    func testLoadedServiceListShowsDoneAction() {
        XCTAssertEqual(
            ConductorServicesBottomAction.resolve(isExpired: false, hasServices: true),
            .done
        )
    }

    func testExpiredAccountAlwaysShowsSignInAgain() {
        XCTAssertEqual(
            ConductorServicesBottomAction.resolve(isExpired: true, hasServices: false),
            .signInAgain
        )
        XCTAssertEqual(
            ConductorServicesBottomAction.resolve(isExpired: true, hasServices: true),
            .signInAgain
        )
    }
}

/// Account switching: records saved under a previous account must be
/// dropped when the account or the server changes (their address points
/// elsewhere, and the new token must never be sent there), while the same
/// account re-signing in keeps them (N3.2).
extension ConductorAccountStoreTests {
    func testDropsRecordsOnlyWhenTheAccountOrServerChanges() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        XCTAssertFalse(store.dropsRecords(from: nil), "a first sign-in replaces nothing")

        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")
        let first = try XCTUnwrap(store.account)
        XCTAssertFalse(store.dropsRecords(from: first), "the same account signing in again keeps its records")

        // Same user id, different server: records on the old server go.
        MockURLProtocol.handler = { request in
            let body = #"{"token": "t2", "expires_at": "2030-01-01T00:00:00.000Z", "user": {"id": "u1", "email": "ada@example.com"}}"#
            return try Self.response(for: request, status: 201, body: body)
        }
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://other.example.com")
        XCTAssertTrue(store.dropsRecords(from: first), "records saved on the old server must be dropped")

        // Different user id, same server: the previous account's records go.
        let second = try XCTUnwrap(store.account)
        MockURLProtocol.handler = { request in
            let body = #"{"token": "t3", "expires_at": "2030-01-01T00:00:00.000Z", "user": {"id": "u2", "email": "bob@example.com"}}"#
            return try Self.response(for: request, status: 201, body: body)
        }
        try await store.signIn(email: "bob@example.com", password: "another-pass-1", serverBaseURL: "https://other.example.com")
        XCTAssertTrue(store.dropsRecords(from: second), "records saved under the previous account must be dropped")
    }

    func testSignInRejectsPlainHTTPOnRemoteHosts() async throws {
        let store = makeStore()
        do {
            try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "http://conductor.example.com")
            XCTFail("the password must not travel over plain HTTP to a remote host")
        } catch let error as BaseURLNormalizer.InvalidAddressError {
            XCTAssertTrue(error.reason.lowercased().contains("https"), error.reason)
        }
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty, "no request goes out for an insecure address")
    }

    func testSignInRejectsPlainHTTPOnLoopbackToo() async throws {
        // Design §3 is unconditional: every remote entry uses HTTPS/WSS.
        let store = makeStore()
        do {
            try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "http://127.0.0.1:8443")
            XCTFail("loopback does not exempt the password exchange from HTTPS")
        } catch let error as BaseURLNormalizer.InvalidAddressError {
            XCTAssertTrue(error.reason.lowercased().contains("https"), error.reason)
        }
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty, "no request goes out for an insecure address")
        XCTAssertNil(store.account)
    }

    func testExchangeWritesNothingUntilCommit() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        let grant = try await store.exchangeCredentials(
            email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com"
        )
        XCTAssertEqual(grant.account.email, "ada@example.com")
        XCTAssertEqual(grant.account.serverBaseURL, "https://conductor.example.com")
        XCTAssertEqual(grant.token, "issued-token")
        // Nothing was stored: the old state stays fully intact for a
        // retry until the caller commits.
        XCTAssertNil(store.account)
        XCTAssertNil(store.token)
        let accountFile = directory.appendingPathComponent("conductor-account.json")
        XCTAssertFalse(FileManager.default.fileExists(atPath: accountFile.path))

        try store.commitSignIn(grant)
        XCTAssertEqual(store.account, grant.account)
        XCTAssertEqual(store.token, "issued-token")
        XCTAssertTrue(FileManager.default.fileExists(atPath: accountFile.path))
    }

    func testDropDecisionComparesGrantAgainstPreviousAccount() {
        let previous = ConductorAccount(
            userID: "u1",
            email: "ada@example.com",
            serverBaseURL: "https://conductor.example.com",
            tokenExpiresAt: ConductorDate.parse("2030-01-01T00:00:00.000Z")!
        )
        let sameAccount = previous
        let sameUserOtherServer = ConductorAccount(
            userID: "u1",
            email: "ada@example.com",
            serverBaseURL: "https://other.example.com",
            tokenExpiresAt: previous.tokenExpiresAt
        )
        let otherUser = ConductorAccount(
            userID: "u2",
            email: "bob@example.com",
            serverBaseURL: "https://conductor.example.com",
            tokenExpiresAt: previous.tokenExpiresAt
        )
        XCTAssertFalse(ConductorAccountStore.dropsRecords(previous: nil, next: previous), "a first sign-in replaces nothing")
        XCTAssertFalse(ConductorAccountStore.dropsRecords(previous: previous, next: sameAccount), "re-sign-in keeps records")
        XCTAssertTrue(ConductorAccountStore.dropsRecords(previous: previous, next: sameUserOtherServer), "records on the old server go")
        XCTAssertTrue(ConductorAccountStore.dropsRecords(previous: previous, next: otherUser), "the previous account's records go")
    }
}

/// The commit step is rollback-safe: when the account file write fails
/// after the Keychain was overwritten, the previous token goes back, so
/// the still-active previous account keeps working.
extension ConductorAccountStoreTests {
    func testCommitSignInFailureKeepsThePreviousAccountUsable() async throws {
        stubTokenExchange(status: 201, body: tokenResponse())
        let store = makeStore()
        try await store.signIn(email: "ada@example.com", password: "password-12", serverBaseURL: "https://conductor.example.com")
        let first = try XCTUnwrap(store.account)

        func setWritable(_ writable: Bool) throws {
            try FileManager.default.setAttributes(
                [.posixPermissions: writable ? 0o755 : 0o555],
                ofItemAtPath: directory.path
            )
        }
        try setWritable(false)
        defer { try? setWritable(true) }

        let secondGrant = ConductorAccountStore.ConductorTokenGrant(
            token: "tok-B",
            account: ConductorAccount(
                userID: "u2",
                email: "bob@example.com",
                serverBaseURL: "https://conductor.example.com",
                tokenExpiresAt: ConductorDate.parse("2031-01-01T00:00:00.000Z")!
            )
        )
        XCTAssertThrowsError(try store.commitSignIn(secondGrant), "the unwritable directory fails the account file write")
        try setWritable(true)

        XCTAssertEqual(store.account, first, "the previous account record is unchanged")
        XCTAssertEqual(store.token, "issued-token", "the previous token was restored, so the old account keeps working")

        // After the disk recovers a retry commits cleanly.
        try store.commitSignIn(secondGrant)
        XCTAssertEqual(store.account?.email, "bob@example.com")
        XCTAssertEqual(store.token, "tok-B")
    }
}
