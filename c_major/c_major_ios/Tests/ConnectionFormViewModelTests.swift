import XCTest
@testable import c_major_ios

@MainActor
final class ConnectionFormViewModelTests: XCTestCase {
    private var directory: URL!
    private var manager: ConnectionManager!

    override func setUp() async throws {
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-form-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        MockURLProtocol.reset()
        manager = ConnectionManager(
            store: ConnectionStore(directory: directory),
            credentials: CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)")
        )
    }

    override func tearDown() async throws {
        try? FileManager.default.removeItem(at: directory)
    }

    /// A tester whose REST runs through MockURLProtocol (scripted per test)
    /// and whose WebSocket handshake succeeds against a scripted transport.
    private func makeTester() -> ConnectionTester {
        ConnectionTester(
            stepTimeout: 2,
            makeRESTClient: { url, auth in
                PodiumClient(baseURL: url, auth: auth, timeout: 2, session: MockURLProtocol.makeSession())
            },
            makeTransport: { _, _, _ in
                ScriptedWebSocketTransport(incoming: [
                    #"{"frame":"hello","version":"podium/0.1.0","protocol":1}"#,
                    #"{"frame":"sub_ack","sub_id":"sub_x","scope":{"server":true}}"#,
                ])
            }
        )
    }

    /// REST answers that satisfy steps 1 and 2.
    private func serveHealthyREST() {
        MockURLProtocol.handler = { request in
            let body: String
            let status: Int
            switch request.url?.path {
            case "/api/health":
                status = 200
                body = #"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#
            case "/api/opened-sessions":
                status = 200
                body = #"{"items": [], "total": 0}"#
            default:
                throw URLError(.unsupportedURL)
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(body.utf8))
        }
    }

    private func makeFields(
        name: String = "Lab",
        address: String = "http://192.168.1.5:4099/",
        authKind: AuthKind = .token,
        token: String = "tok",
        username: String = "",
        password: String = ""
    ) -> ConnectionFormFields {
        ConnectionFormFields(
            name: name, address: address, authKind: authKind,
            token: token, username: username, password: password
        )
    }

    private func makeTokenRecord() -> ServerConnection {
        ServerConnection(
            id: UUID(), name: "Old", baseURL: "http://192.168.1.5:4099",
            authKind: .token, username: "", createdAt: Date(timeIntervalSince1970: 100)
        )
    }

    func testSuccessfulSaveAddsRecordStoresCredentialAndNotifies() async throws {
        serveHealthyREST()
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        model.fields = makeFields()
        var savedCount = 0
        model.onSaved = { savedCount += 1 }

        await model.testAndSave()

        XCTAssertEqual(model.progress, .success)
        XCTAssertEqual(savedCount, 1)
        XCTAssertEqual(manager.servers.count, 1)
        let record = try XCTUnwrap(manager.servers.first)
        XCTAssertEqual(record.name, "Lab")
        XCTAssertEqual(record.baseURL, "http://192.168.1.5:4099", "the trailing slash from pasting is gone in the saved record")
        XCTAssertEqual(manager.credentials.read(for: record.id), "tok")
        XCTAssertEqual(manager.activeServer?.id, record.id)
    }

    func testFirstLaunchSaveMakesTheServerActiveAndFallsBackToHostName() async throws {
        serveHealthyREST()
        let model = ConnectionFormViewModel(mode: .firstLaunch, manager: manager, tester: makeTester())
        model.fields = makeFields(name: "", token: "tok")
        await model.testAndSave()
        XCTAssertEqual(manager.servers.count, 1)
        let record = try XCTUnwrap(manager.servers.first)
        XCTAssertEqual(record.name, "192.168.1.5", "a blank display name falls back to the host")
        XCTAssertEqual(manager.activeServer?.id, record.id)
    }

    func testInvalidAddressFailsWithoutNetwork() async {
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        model.fields = makeFields(address: "host:4099")
        await model.testAndSave()

        XCTAssertNotNil(model.failureText)
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty, "broken input never touches the network")
        XCTAssertTrue(manager.servers.isEmpty)
        XCTAssertEqual(model.progress, .idle)
    }

    func testMissingTokenFailsWithoutNetwork() async {
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        model.fields = makeFields(token: " ")
        await model.testAndSave()
        XCTAssertNotNil(model.failureText)
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty)
    }

    func testNetworkFailureKeepsEveryTypedField() async {
        MockURLProtocol.handler = { _ in throw URLError(.cannotConnectToHost) }
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        let typed = makeFields(address: "http://192.168.1.5:4099")
        model.fields = typed

        await model.testAndSave()

        XCTAssertNotNil(model.failureText, "the failure is shown")
        XCTAssertEqual(model.fields, typed, "a failing run keeps the input exactly as typed")
        XCTAssertTrue(manager.servers.isEmpty, "no record is written after a failed test")
        XCTAssertEqual(model.progress, .idle)
    }

    func testEditKeepsIdentityAndStoredCredentialWhenBlank() async throws {
        serveHealthyREST()
        try manager.addConnection(makeTokenRecord(), credential: "stored-tok")
        // The stored record is the base for the edit: its creation time
        // carries the store's whole-second precision.
        let stored = try XCTUnwrap(manager.servers.first)

        let model = ConnectionFormViewModel(mode: .edit(stored), manager: manager, tester: makeTester())
        XCTAssertEqual(model.fields.name, "Old", "edit mode prefills the record")
        XCTAssertEqual(model.fields.address, "http://192.168.1.5:4099")
        XCTAssertEqual(model.fields.token, "", "the stored credential is never echoed into the form")
        XCTAssertTrue(model.isEditingStoredCredential)

        model.fields.name = "Renamed"
        await model.testAndSave()

        XCTAssertEqual(model.failureText, nil, model.failureText ?? "unexpected failure")
        XCTAssertEqual(manager.servers.count, 1)
        let updated = try XCTUnwrap(manager.servers.first)
        XCTAssertEqual(updated.id, stored.id, "an edit keeps the connection id")
        XCTAssertEqual(updated.createdAt, stored.createdAt, "an edit keeps the creation time")
        XCTAssertEqual(updated.name, "Renamed")
        XCTAssertEqual(manager.credentials.read(for: stored.id), "stored-tok", "a blank credential field keeps the stored token")
    }

    func testEditWithNewTokenReplacesTheCredential() async throws {
        serveHealthyREST()
        try manager.addConnection(makeTokenRecord(), credential: "old-tok")
        let stored = try XCTUnwrap(manager.servers.first)

        let model = ConnectionFormViewModel(mode: .edit(stored), manager: manager, tester: makeTester())
        model.fields.token = "new-tok"
        await model.testAndSave()
        XCTAssertEqual(model.failureText, nil, model.failureText ?? "unexpected failure")
        XCTAssertEqual(manager.credentials.read(for: stored.id), "new-tok")
    }

    func testPlaintextTransportWarningAppearsOnlyForHTTPWithCredentials() {
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())

        model.fields = makeFields(address: "http://192.168.1.5:4099", authKind: .token, token: "tok")
        XCTAssertTrue(model.showsPlaintextTransportWarning, "a token over HTTP warns about the unencrypted transport")

        model.fields = makeFields(address: "https://192.168.1.5:4099", authKind: .token, token: "tok")
        XCTAssertFalse(model.showsPlaintextTransportWarning, "HTTPS needs no warning")

        model.fields = makeFields(address: "http://192.168.1.5:4099", authKind: .basic, username: "alice", password: "pw")
        XCTAssertTrue(model.showsPlaintextTransportWarning, "a Basic password over HTTP warns the same way")

        model.fields = makeFields(address: "http://192.168.1.5:4099", authKind: .none)
        XCTAssertFalse(model.showsPlaintextTransportWarning, "no credential sent means no warning")

        model.fields = makeFields(address: "host:4099", authKind: .token, token: "tok")
        XCTAssertFalse(model.showsPlaintextTransportWarning, "an unusable address shows no transport warning")
    }
}
