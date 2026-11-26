import XCTest
@testable import c_major_ios

/// Exercises the real Keychain inside the simulator's hosted test run.
final class CredentialStoreTests: XCTestCase {
    private var store: CredentialStore!

    override func setUp() async throws {
        // A unique service name per test keeps items isolated and lets
        // teardown clean everything it created.
        store = CredentialStore(service: "org.example.conductor.cmajor.tests.\(UUID().uuidString)")
    }

    func testRoundTrip() throws {
        let id = UUID()
        XCTAssertNil(store.read(for: id), "nothing stored yet")

        try store.save("secret-token", for: id)
        XCTAssertEqual(store.read(for: id), "secret-token")
    }

    func testUpdateReplacesValue() throws {
        let id = UUID()
        try store.save("first", for: id)
        try store.save("second", for: id)
        XCTAssertEqual(store.read(for: id), "second", "saving twice must not duplicate the item")
    }

    func testDeleteRemovesItem() throws {
        let id = UUID()
        try store.save("secret", for: id)
        try store.delete(for: id)
        XCTAssertNil(store.read(for: id))
        XCTAssertNoThrow(try store.delete(for: id), "deleting an absent item is not an error")
    }

    func testItemsAreScopedByConnectionID() throws {
        let first = UUID()
        let second = UUID()
        try store.save("alpha", for: first)
        try store.save("beta", for: second)
        XCTAssertEqual(store.read(for: first), "alpha")
        XCTAssertEqual(store.read(for: second), "beta")
    }
}
