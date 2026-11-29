import Combine
import XCTest
@testable import c_major_ios

/// The session list holder: it creates the list model for the active
/// server, follows server switches on the manager's own notifications (on
/// the next tick — objectWillChange fires before the properties land),
/// forwards the model's updates to the views, and starts plus reloads
/// every model it binds.
@MainActor
final class SessionListModelHolderTests: XCTestCase {
    private var directory: URL!
    private var manager: ConnectionManager!
    private var holder: SessionListModelHolder!

    override func setUpWithError() throws {
        MockURLProtocol.reset()
        directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("cmajor-list-holder-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let store = ConnectionStore(directory: directory)
        manager = ConnectionManager(
            store: store,
            credentials: CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
        )
        holder = SessionListModelHolder(session: MockURLProtocol.makeSession())
    }

    override func tearDownWithError() throws {
        holder?.model?.stop()
        holder = nil
        manager = nil
        try? FileManager.default.removeItem(at: directory)
        MockURLProtocol.reset()
        super.tearDown()
    }

    private func makeServer(name: String) -> ServerConnection {
        ServerConnection(
            id: UUID(), name: name, baseURL: "http://127.0.0.1:4099",
            authKind: .none, username: "", createdAt: Date()
        )
    }

    private func installSessionListHandler() {
        MockURLProtocol.handler = { request in
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"items": [], "total": 0}"#.utf8))
        }
    }

    /// Polls a main-actor condition with a deadline.
    private func waitUntil(
        timeout: TimeInterval = 5,
        _ condition: @escaping @MainActor () -> Bool
    ) async throws {
        let start = Date()
        while !condition() {
            if Date().timeIntervalSince(start) > timeout {
                XCTFail("condition not met within \(timeout)s")
                return
            }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
    }

    func testBindWithoutAServerLeavesTheModelEmpty() {
        holder.bind(manager: manager)
        XCTAssertNil(holder.model, "no active server — nothing to bind")
    }

    func testFirstConnectionRebindsAndLoadsTheList() async throws {
        var sessionListRequests = 0
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions" {
                sessionListRequests += 1
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"items": [], "total": 0}"#.utf8))
        }
        holder.bind(manager: manager)
        XCTAssertNil(holder.model)

        // Saving the first connection is the exact first-launch flow: the
        // manager's notifications fire mid-write, and the holder's rebind
        // runs after the properties land.
        try manager.addConnection(makeServer(name: "first"), credential: nil)
        try await waitUntil { self.holder.model != nil }
        try await waitUntil { sessionListRequests > 0 }
        XCTAssertGreaterThan(sessionListRequests, 0, "the bound model starts and reloads on its own")
    }

    func testReturningToSessionsReloadsTheExistingModel() async throws {
        var sessionListRequests = 0
        MockURLProtocol.handler = { request in
            if request.url?.path == "/api/sessions" {
                sessionListRequests += 1
            }
            let response = HTTPURLResponse(
                url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"]
            )!
            return (response, Data(#"{"items": [], "total": 0}"#.utf8))
        }
        try manager.addConnection(makeServer(name: "first"), credential: nil)
        holder.bind(manager: manager)
        try await waitUntil { sessionListRequests > 0 }
        let firstCount = sessionListRequests

        holder.stop()
        holder.bind(manager: manager)
        try await waitUntil { sessionListRequests > firstCount }
    }

    func testModelUpdatesReachTheHolderViews() async throws {
        installSessionListHandler()
        try manager.addConnection(makeServer(name: "first"), credential: nil)
        holder.bind(manager: manager)
        try await waitUntil { self.holder.model != nil }
        try await waitUntil { !MockURLProtocol.recordedRequests.isEmpty }

        // The list model is nested: without forwarding, its row and error
        // updates never reach the observing views.
        var holderNotifications = 0
        let subscription = holder.objectWillChange.sink { _ in
            holderNotifications += 1
        }
        let model = try XCTUnwrap(holder.model)
        await model.reload()
        XCTAssertGreaterThan(holderNotifications, 0, "the model's update reaches the holder's views")
        subscription.cancel()
    }

    func testSwitchingServersRebindsToANewModel() async throws {
        installSessionListHandler()
        let first = makeServer(name: "first")
        try manager.addConnection(first, credential: nil)
        holder.bind(manager: manager)
        try await waitUntil { self.holder.model != nil }
        let firstModel = try XCTUnwrap(holder.model)

        let second = makeServer(name: "second")
        try manager.addConnection(second, credential: nil)
        try manager.selectActive(id: second.id)
        try await waitUntil {
            guard let model = self.holder.model else { return false }
            return model !== firstModel
        }
        // The rebound model points at the new server: its reloads hit the
        // same mock, and the old model is stopped.
        firstModel.stop()
    }

    func testReturningToThePageRestartsTheStoppedModel() async throws {
        // The home page stops its model on disappear. Returning to the
        // same server must restart the subscription and refresh the rows —
        // list changes made while away have to show up.
        installSessionListHandler()
        try manager.addConnection(makeServer(name: "first"), credential: nil)
        holder.bind(manager: manager)
        try await waitUntil { self.holder.model != nil }
        try await waitUntil { !MockURLProtocol.recordedRequests.isEmpty }

        let model = try XCTUnwrap(holder.model)
        // The first bind reloads twice (sessions + opened list); wait for
        // both and let any stray tail settle before snapshotting the count.
        try await waitUntil { MockURLProtocol.recordedRequests.count >= 2 }
        try await Task.sleep(nanoseconds: 150_000_000)
        model.stop()
        let requestsAfterStop = MockURLProtocol.recordedRequests.count

        // The return: onAppear binds again to the same server.
        holder.bind(manager: manager)
        try await waitUntil { MockURLProtocol.recordedRequests.count > requestsAfterStop }
        // The restarted model still works for a manual pull-to-refresh.
        await model.reload()
        XCTAssertNil(model.error)
    }

    func testSearchBindingWritesIntoTheBoundModel() async throws {
        installSessionListHandler()
        try manager.addConnection(makeServer(name: "first"), credential: nil)
        holder.bind(manager: manager)
        try await waitUntil { self.holder.model != nil }

        holder.searchBinding.wrappedValue = "build"
        XCTAssertEqual(holder.model?.searchText, "build", "the search flows into the list model")

        holder.clearSearch()
        XCTAssertEqual(holder.search, "")
        XCTAssertEqual(holder.model?.searchText, "", "leaving the search page clears its model query")
    }
}
