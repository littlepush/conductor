import XCTest
@testable import c_major_ios

private final class ProviderRequestCounts: @unchecked Sendable {
    private let lock = NSLock()
    private var metadata = 0
    private var providers = 0

    func record(path: String) {
        lock.lock()
        defer { lock.unlock() }
        if path == "/api/providers/metadata" {
            metadata += 1
        } else if path == "/api/providers" {
            providers += 1
        }
    }

    func values() -> (metadata: Int, providers: Int) {
        lock.lock()
        defer { lock.unlock() }
        return (metadata, providers)
    }
}

private actor ControlledProviderLoader {
    private var requestCount = 0
    private var firstRequestReleased = false
    private var completedRequests = 0

    func firstRequestStarted() -> Bool {
        requestCount >= 1
    }

    func completedRequestCount() -> Int {
        completedRequests
    }

    func releaseFirstRequest() {
        firstRequestReleased = true
    }

    func load() async throws -> ProvidersLoadResult {
        requestCount += 1
        let requestNumber = requestCount
        if requestNumber == 1 {
            while !firstRequestReleased {
                try await Task.sleep(nanoseconds: 5_000_000)
            }
            completedRequests += 1
            return Self.result(
                provider: "old",
                timestamp: "2026-11-26T14:00:00Z",
                collecting: ["old"]
            )
        }
        completedRequests += 1
        return Self.result(
            provider: "new",
            timestamp: "2026-11-26T14:05:00Z",
            collecting: []
        )
    }

    private static func result(
        provider: String,
        timestamp: String,
        collecting: [String]
    ) -> ProvidersLoadResult {
        ProvidersLoadResult(
            metadata: ProvidersMetadataResponse(
                providers: [ProviderMetadata(
                    provider: provider,
                    ok: true,
                    agents: [],
                    thoughtLevels: [],
                    models: [],
                    skills: []
                )],
                generatedAt: timestamp,
                collecting: collecting
            ),
            providerList: ProviderListResponse(items: [
                ProviderListResponse.Item(
                    provider: provider,
                    ok: true,
                    collectedAt: timestamp
                )
            ])
        )
    }
}

/// Providers settings data and the server notification that requests fresh
/// metadata after an asynchronous collection finishes.
@MainActor
final class ProvidersModelTests: XCTestCase {
    private var directory: URL!
    private var manager: ConnectionManager!
    private var server: ServerConnection!

    override func setUpWithError() throws {
        MockURLProtocol.reset()
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-providers-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let store = ConnectionStore(directory: directory.appendingPathComponent("connections"))
        server = ServerConnection(
            id: UUID(), name: "test", baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
        _ = try store.add(server)
        manager = ConnectionManager(
            store: store,
            credentials: CredentialStore(service: "cc.impush.conductor.cmajor.tests.\(UUID().uuidString)")
        )
    }

    override func tearDownWithError() throws {
        MockURLProtocol.reset()
        try? FileManager.default.removeItem(at: directory)
    }

    func testMetadataUpdatedNotificationRefetchesBothProviderEndpoints() async {
        let counts = ProviderRequestCounts()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            counts.record(path: path)
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if path == "/api/providers/metadata" {
                return (response, Data(
                    #"{"providers":[{"provider":"opencode","ok":true,"models":[],"agents":[],"skills":[]}],"generated_at":"2026-11-26T14:03:00Z","collecting":[]}"#.utf8
                ))
            }
            return (response, Data(
                #"{"items":[{"provider":"opencode","ok":true,"collected_at":"2026-11-26T14:03:00Z"}]}"#.utf8
            ))
        }
        let channel = SessionChannel(
            server: server,
            credential: manager.credential(for: server),
            target: .server,
            transportFactory: {
                ScriptedWebSocketTransport(incoming: [
                    #"{"frame":"hello","version":"1"}"#,
                    #"{"frame":"sub_ack","sub_id":"s","scope":{"server":true}}"#,
                    #"{"frame":"metadata_updated","provider":"opencode","ok":true,"collected_at":"2026-11-26T14:03:00Z"}"#,
                ])
            }
        )
        let model = ProvidersModel(
            manager: manager,
            session: MockURLProtocol.makeSession(),
            channelFactory: { _, _ in channel }
        )

        let deadline = Date().addingTimeInterval(3)
        while Date() < deadline {
            let values = counts.values()
            let finished = values.metadata >= 2 && values.providers >= 2
            if finished { break }
            try? await Task.sleep(nanoseconds: 20_000_000)
        }

        let values = counts.values()
        XCTAssertGreaterThanOrEqual(values.metadata, 2)
        XCTAssertGreaterThanOrEqual(values.providers, 2)
        XCTAssertEqual(model.providers.map(\.provider), ["opencode"])
        XCTAssertEqual(
            model.collectedAtByProvider["opencode"] ?? nil,
            "2026-11-26T14:03:00Z"
        )
    }

    func testReconnectRefetchesDataMissedWhileDisconnected() async {
        let counts = ProviderRequestCounts()
        MockURLProtocol.handler = { request in
            let path = request.url?.path ?? ""
            counts.record(path: path)
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            if path == "/api/providers/metadata" {
                return (response, Data(
                    #"{"providers":[{"provider":"opencode","ok":true,"models":[],"agents":[],"skills":[]}],"collecting":[]}"#.utf8
                ))
            }
            return (response, Data(
                #"{"items":[{"provider":"opencode","ok":true,"collected_at":"2026-11-26T14:05:00Z"}]}"#.utf8
            ))
        }
        let transport = ReplayingWebSocketTransport(scripts: [
            [
                #"{"frame":"hello","version":"1"}"#,
                #"{"frame":"sub_ack","sub_id":"first","scope":{"server":true}}"#,
                "",
            ],
            [
                #"{"frame":"hello","version":"1"}"#,
                #"{"frame":"sub_ack","sub_id":"second","scope":{"server":true}}"#,
            ],
        ])
        let channel = SessionChannel(
            server: server,
            credential: manager.credential(for: server),
            target: .server,
            transportFactory: { transport }
        )
        let model = ProvidersModel(
            manager: manager,
            session: MockURLProtocol.makeSession(),
            channelFactory: { _, _ in channel }
        )

        let deadline = Date().addingTimeInterval(3)
        while Date() < deadline {
            if counts.values().metadata >= 2 { break }
            try? await Task.sleep(nanoseconds: 20_000_000)
        }

        XCTAssertGreaterThanOrEqual(transport.connectCount, 2)
        XCTAssertGreaterThanOrEqual(counts.values().metadata, 2)
        XCTAssertEqual(model.providers.map(\.provider), ["opencode"])
    }

    func testOlderRequestCannotReplaceTheNewestResult() async {
        let controlledLoader = ControlledProviderLoader()
        let channel = SessionChannel(
            server: server,
            credential: manager.credential(for: server),
            target: .server,
            transportFactory: {
                ScriptedWebSocketTransport(incoming: [
                    #"{"frame":"hello","version":"1"}"#,
                    #"{"frame":"sub_ack","sub_id":"s","scope":{"server":true}}"#,
                ])
            }
        )
        let model = ProvidersModel(
            manager: manager,
            session: MockURLProtocol.makeSession(),
            loader: { _, _, _ in
                try await controlledLoader.load()
            },
            channelFactory: { _, _ in channel }
        )

        let firstRequestDeadline = Date().addingTimeInterval(2)
        while Date() < firstRequestDeadline, !(await controlledLoader.firstRequestStarted()) {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let firstRequestStarted = await controlledLoader.firstRequestStarted()
        XCTAssertTrue(firstRequestStarted)

        await model.reload()
        XCTAssertEqual(model.providers.map(\.provider), ["new"])
        XCTAssertEqual(
            model.collectedAtByProvider["new"] ?? nil,
            "2026-11-26T14:05:00Z"
        )

        await controlledLoader.releaseFirstRequest()
        let completionDeadline = Date().addingTimeInterval(2)
        while Date() < completionDeadline,
              await controlledLoader.completedRequestCount() < 2 {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let completedRequestCount = await controlledLoader.completedRequestCount()
        XCTAssertEqual(completedRequestCount, 2)
        XCTAssertEqual(model.providers.map(\.provider), ["new"])
        XCTAssertNil(model.collectedAtByProvider["old"] ?? nil)
        XCTAssertFalse(model.isLoading)
    }
}
