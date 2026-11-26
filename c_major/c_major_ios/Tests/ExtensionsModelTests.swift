import XCTest
@testable import c_major_ios

@MainActor
final class ExtensionsModelTests: XCTestCase {
    private var directory: URL!
    private var manager: ConnectionManager!

    override func setUpWithError() throws {
        MockURLProtocol.reset()
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("extensions-model-\(UUID().uuidString)", isDirectory: true)
        let store = ConnectionStore(directory: directory)
        _ = try store.add(ServerConnection(
            id: UUID(),
            name: "test",
            baseURL: "http://127.0.0.1:4099",
            authKind: .none,
            username: "",
            createdAt: Date()
        ))
        manager = ConnectionManager(
            store: store,
            credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
        )
    }

    override func tearDownWithError() throws {
        MockURLProtocol.reset()
        try? FileManager.default.removeItem(at: directory)
    }

    func testTriggerSyncReadsStatusUntilTheRunFinishes() async throws {
        var statusReads = 0
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!,
                statusCode: request.httpMethod == "POST" ? 202 : 200,
                httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if request.httpMethod == "POST" {
                return (response, Data(#"{"run_id":"sy_9","status":"running"}"#.utf8))
            }
            statusReads += 1
            if statusReads < 3 {
                return (response, Data(
                    #"{"running":true,"current_run_id":"sy_9","last_run":null,"history":[]}"#.utf8
                ))
            }
            return (response, Data(
                #"{"running":false,"current_run_id":null,"last_run":{"id":"sy_9","trigger":"manual","status":"failed","started_at":"t1","finished_at":"t2","result":{"providers":[{"provider":"zcode","ok":false,"targets":[{"kind":"skills","action":"failed","detail":"Provider unavailable"}]}]}},"history":[]}"#.utf8
            ))
        }
        let model = ExtensionsModel(
            manager: manager,
            session: MockURLProtocol.makeSession(),
            syncPollIntervalNanoseconds: 1_000_000
        )

        await model.triggerSync()

        XCTAssertEqual(statusReads, 3)
        XCTAssertFalse(model.syncBusy)
        XCTAssertEqual(model.sync?.lastRun?.status, "failed")
        XCTAssertEqual(
            SettingsSyncPresentation.providers(in: model.sync?.lastRun),
            [SettingsSyncProvider(name: "zcode", succeeded: false, detail: "Provider unavailable")]
        )
    }
}
