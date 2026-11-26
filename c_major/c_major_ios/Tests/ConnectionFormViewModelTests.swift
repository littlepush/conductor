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
            credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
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
        XCTAssertEqual(model.failedStep, .health)
    }

    func testUnauthorizedRequestRecordsTheCredentialStepForTheResultList() async {
        MockURLProtocol.handler = { request in
            let status: Int
            let body: String
            switch request.url?.path {
            case "/api/health":
                status = 200
                body = #"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#
            case "/api/opened-sessions":
                status = 401
                body = #"{"error":{"code":"unauthorized","message":"invalid credential"}}"#
            default:
                throw URLError(.unsupportedURL)
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(body.utf8))
        }
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        model.fields = makeFields()

        await model.testAndSave()

        XCTAssertEqual(model.progress, .idle)
        XCTAssertEqual(model.failedStep, .credentials)
        XCTAssertNotNil(model.failureText)
        XCTAssertTrue(manager.servers.isEmpty)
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

    /// Switching the authentication kind from `none` to one that needs a
    /// credential is refused while the credential field is blank: the old
    /// record never had a stored secret to keep, so the blank field must
    /// not be read as "keep the stored one" (review round 2).
    func testEditFromNoneToTokenWithBlankCredentialFailsBeforeNetwork() async throws {
        serveHealthyREST()
        let openRecord = ServerConnection(
            id: UUID(), name: "Open", baseURL: "http://192.168.1.5:4099",
            authKind: .none, username: "", createdAt: Date(timeIntervalSince1970: 100)
        )
        try manager.addConnection(openRecord, credential: nil)
        let stored = try XCTUnwrap(manager.servers.first)

        let model = ConnectionFormViewModel(mode: .edit(stored), manager: manager, tester: makeTester())
        model.fields.authKind = .token
        model.fields.token = ""
        XCTAssertFalse(
            model.isEditingStoredCredential,
            "the keep-stored hint does not apply to a switched kind"
        )

        await model.testAndSave()

        XCTAssertNotNil(model.failureText, "a switched kind needs an explicit credential")
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty, "refused before any request was sent")
        XCTAssertEqual(try XCTUnwrap(manager.servers.first).authKind, .none, "the record stays untouched")
        XCTAssertNil(manager.credentials.read(for: stored.id), "no credential was stored either")
    }

    /// A stored secret belongs to the kind it was entered for: switching
    /// kinds with a blank credential form is refused, and neither the
    /// record nor the stored secret changes.
    func testEditSwitchingKindCannotReuseTheStoredSecretOfTheOldKind() async throws {
        serveHealthyREST()
        try manager.addConnection(makeTokenRecord(), credential: "stored-tok")
        let stored = try XCTUnwrap(manager.servers.first)

        let model = ConnectionFormViewModel(mode: .edit(stored), manager: manager, tester: makeTester())
        model.fields.authKind = .basic
        model.fields.username = ""
        model.fields.password = ""
        XCTAssertFalse(model.isEditingStoredCredential)

        await model.testAndSave()

        XCTAssertNotNil(model.failureText, "a switched kind needs its own credentials")
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty)
        XCTAssertEqual(try XCTUnwrap(manager.servers.first).authKind, .token, "the record stays on its old kind")
        XCTAssertEqual(manager.credentials.read(for: stored.id), "stored-tok", "the stored secret is untouched")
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

    func testSuccessfulSaveRecordsTheDirectKind() async throws {
        serveHealthyREST()
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        model.fields = makeFields()
        await model.testAndSave()
        XCTAssertEqual(model.progress, .success)
        XCTAssertEqual(
            try XCTUnwrap(manager.servers.first).kind, .direct,
            "the first version only creates direct connections (design §6.1)"
        )
    }

    /// The direct form offers the three podium authentication kinds only;
    /// the relay-only account token and the conductor kind stay reserved
    /// (design §6.1, §6.3).
    func testDirectFormOffersOnlyTheDirectKinds() {
        XCTAssertEqual(AuthKind.directChoices, [.none, .token, .basic])
        XCTAssertFalse(AuthKind.directChoices.contains(.accountToken))
        XCTAssertEqual(ConnectionKind.creatable, [.direct])
    }

    /// A cancel before the flow task starts running stops everything at the
    /// first step boundary: no request is sent, nothing is written, and no
    /// failure is shown.
    func testCancelBeforeStartWritesNothingAndShowsNoFailure() async {
        serveHealthyREST()
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        let typed = makeFields()
        model.fields = typed

        model.startTestAndSave()
        // The task body is enqueued behind this MainActor continuation, so
        // this cancel lands before the first request.
        model.cancel()
        await waitUntil(!model.flowInFlight)

        XCTAssertEqual(model.progress, .idle)
        XCTAssertNil(model.failureText, "a cancellation is not a failure")
        XCTAssertEqual(model.fields, typed, "cancelling keeps the input exactly as typed")
        XCTAssertTrue(MockURLProtocol.recordedRequests.isEmpty, "no request left the device")
        XCTAssertTrue(manager.servers.isEmpty, "a cancelled test never saves")
    }

    /// A cancel while a request is in flight unwinds quietly: whatever the
    /// in-flight request answers, nothing is written and no failure shows.
    func testCancelDuringARequestStopsQuietlyWithoutSaving() async throws {
        // Health answers only after the gate opens, so the run is provably
        // in flight when the cancel lands.
        let gate = DispatchSemaphore(value: 0)
        MockURLProtocol.handler = { request in
            gate.wait()
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#.utf8))
        }
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        let typed = makeFields()
        model.fields = typed

        model.startTestAndSave()
        await waitUntil(MockURLProtocol.recordedRequests.count == 1)
        XCTAssertEqual(model.progress, .running(.health), "the run is parked inside the first step")

        model.cancel()
        gate.signal()
        await waitUntil(!model.flowInFlight)

        XCTAssertEqual(model.progress, .idle)
        XCTAssertNil(model.failureText, "a cancellation is not a failure")
        XCTAssertEqual(model.fields, typed, "cancelling keeps the input exactly as typed")
        XCTAssertTrue(manager.servers.isEmpty, "a cancelled test never saves")
    }

    /// A cancelled flow keeps its slot until it has fully unwound: a start
    /// attempt during that window is refused, so the finishing flow can
    /// never write into a newer flow's progress or failure state.
    func testStartDuringTheCancelUnwindIsRefusedUntilTheFlowFinishes() async {
        let gate = DispatchSemaphore(value: 0)
        MockURLProtocol.handler = { request in
            gate.wait()
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}"#.utf8))
        }
        let model = ConnectionFormViewModel(mode: .create, manager: manager, tester: makeTester())
        model.fields = makeFields()

        model.startTestAndSave()
        await waitUntil(MockURLProtocol.recordedRequests.count == 1)
        model.cancel()
        // The cancelled flow still owns the slot: this start is refused and
        // sends nothing.
        model.startTestAndSave()
        XCTAssertTrue(model.flowInFlight, "the cancelled flow keeps its slot while unwinding")

        gate.signal()
        await waitUntil(!model.flowInFlight)
        XCTAssertEqual(MockURLProtocol.recordedRequests.count, 1, "the refused start sent no request")
        XCTAssertTrue(manager.servers.isEmpty, "no record was written by either flow")
        XCTAssertNil(model.failureText)
        XCTAssertEqual(model.progress, .idle)

        // After the unwind the form accepts a full new run.
        serveHealthyREST()
        model.startTestAndSave()
        await waitUntil(!model.flowInFlight)
        XCTAssertEqual(model.progress, .success, model.failureText ?? "unexpected failure")
        XCTAssertEqual(manager.servers.count, 1)
    }

    // MARK: - Helpers

    /// Whether the form still has a step in flight.
    private func isRunning(_ model: ConnectionFormViewModel) -> Bool {
        if case .running = model.progress { return true }
        return false
    }

    /// Polls until `condition` holds or fails the test after a generous
    /// timeout (the flows under test finish in milliseconds).
    private func waitUntil(
        _ condition: @autoclosure @escaping () -> Bool,
        file: StaticString = #filePath,
        line: UInt = #line
    ) async {
        for _ in 0..<500 {
            if condition() { return }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTFail("timed out waiting for a condition", file: file, line: line)
    }

    /// Waits until the form stopped running (idle or success), so the
    /// assertions below see the settled state.
    private func waitUntilIdle(
        _ model: ConnectionFormViewModel,
        file: StaticString = #filePath,
        line: UInt = #line
    ) async {
        await waitUntil(!self.isRunning(model), file: file, line: line)
    }
}
