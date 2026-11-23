import Foundation
import StandKit
import XCTest

/// conductor 账号接口（api.md 账号状态本机接口）的客户端行为：
/// 快照 JSON 解析、变更请求的路径 / 方法 / 载荷、错误分类（denied 带回 podium 的说明）。
final class ConductorAccountClientTests: XCTestCase {

    // MARK: - GET /api/conductor/account 解析

    func testParseAccountSnapshot() throws {
        let json = """
        {"remote_enabled": true,
         "conductor_url": "https://conductor.example",
         "account_email": "user@example.com",
         "service_id": "svc-1",
         "connection_status": "connected"}
        """
        let account = try JSONDecoder().decode(ConductorAccountSnapshot.self, from: Data(json.utf8))
        XCTAssertTrue(account.remoteEnabled)
        XCTAssertEqual(account.conductorUrl, "https://conductor.example")
        XCTAssertEqual(account.accountEmail, "user@example.com")
        XCTAssertEqual(account.serviceId, "svc-1")
        XCTAssertEqual(account.connectionStatus, "connected")
    }

    func testParseAccountSnapshotWithoutAccount() throws {
        let json = """
        {"remote_enabled": false, "conductor_url": null, "account_email": null,
         "service_id": null, "connection_status": "disabled"}
        """
        let account = try JSONDecoder().decode(ConductorAccountSnapshot.self, from: Data(json.utf8))
        XCTAssertFalse(account.remoteEnabled)
        XCTAssertNil(account.accountEmail)
        XCTAssertEqual(account.connectionStatus, "disabled")
    }

    func testFetchAccountUsesTheManagementPath() {
        var seenURL: URL?
        var client = PodiumClient { url, _ in
            seenURL = url
            return (200, Data(#"{"remote_enabled": false, "conductor_url": null, "account_email": null, "service_id": null, "connection_status": "disabled"}"#.utf8))
        }
        let result = client.fetchAccount(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertEqual(try result.get().connectionStatus, "disabled")
        XCTAssertEqual(seenURL?.path, "/api/conductor/account")
    }

    // MARK: - PUT /api/conductor/remote

    func testApplyRemoteSettingsSendsMethodPathAndPayload() throws {
        var seenMethod: String?
        var seenURL: URL?
        var seenBody: Data?
        var client = PodiumClient(send: { method, url, _, body in
            seenMethod = method
            seenURL = url
            seenBody = body
            return (200, Data(#"{"remote_enabled": true, "conductor_url": "https://c.example", "account_email": null, "service_id": null, "connection_status": "login_required"}"#.utf8))
        })
        let result = client.applyRemoteSettings(
            host: "127.0.0.1", port: 4099, settings: .default,
            remoteEnabled: true, conductorUrl: "https://c.example"
        )
        XCTAssertEqual(try result.get().remoteEnabled, true)
        XCTAssertEqual(seenMethod, "PUT")
        XCTAssertEqual(seenURL?.path, "/api/conductor/remote")
        let payload = try XCTUnwrap(try JSONSerialization.jsonObject(with: XCTUnwrap(seenBody)) as? [String: Any])
        XCTAssertEqual(payload["remote_enabled"] as? Bool, true)
        XCTAssertEqual(payload["conductor_url"] as? String, "https://c.example")
    }

    func testApplyRemoteSettingsSurfacesDeniedMessage() {
        let body = Data(#"{"error": {"code": "bad_request", "message": "conductor_url must be an HTTPS address"}}"#.utf8)
        var client = PodiumClient(send: { _, _, _, _ in (400, body) })
        let result = client.applyRemoteSettings(
            host: "127.0.0.1", port: 4099, settings: .default,
            remoteEnabled: true, conductorUrl: "http://c.example"
        )
        XCTAssertEqual(result, .failure(.denied("conductor_url must be an HTTPS address")))
    }

    func testApplyRemoteSettingsUnreachable() {
        var client = PodiumClient(send: { _, _, _, _ in nil })
        let result = client.applyRemoteSettings(
            host: "127.0.0.1", port: 4099, settings: .default,
            remoteEnabled: false, conductorUrl: ""
        )
        XCTAssertEqual(result, .failure(.unreachable))
    }

    // MARK: - POST /api/conductor/account/login

    func testStartLoginSendsDeviceNameAndDecodesStart() throws {
        var seenMethod: String?
        var seenBody: Data?
        var client = PodiumClient(send: { method, _, _, body in
            seenMethod = method
            seenBody = body
            return (201, Data(#"{"verification_url": "https://c.example/activate?code=AB12CD34", "user_code": "AB12CD34", "expires_at": "2030-01-01T00:00:00.000Z"}"#.utf8))
        })
        let result = client.startLogin(host: "127.0.0.1", port: 4099, settings: .default, deviceName: "Test Mac")
        let start = try result.get()
        XCTAssertEqual(start.verificationUrl, "https://c.example/activate?code=AB12CD34")
        XCTAssertEqual(start.userCode, "AB12CD34")
        XCTAssertEqual(seenMethod, "POST")
        let payload = try XCTUnwrap(try JSONSerialization.jsonObject(with: XCTUnwrap(seenBody)) as? [String: Any])
        XCTAssertEqual(payload["device_name"] as? String, "Test Mac")
    }

    // MARK: - DELETE /api/conductor/account

    func testSignOutSuccessOn204() {
        var seenMethod: String?
        let client = PodiumClient(send: { method, _, _, _ in
            seenMethod = method
            return (204, Data())
        })
        let result = client.signOut(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertNoThrow(try result.get())
        XCTAssertEqual(seenMethod, "DELETE")
    }

    func testSignOutDeniedCarriesMessage() {
        let body = Data(#"{"error": {"code": "service_offline", "message": "the conductor is unreachable"}}"#.utf8)
        let client = PodiumClient(send: { _, _, _, _ in (503, body) })
        let result = client.signOut(host: "127.0.0.1", port: 4099, settings: .default)
        guard case .failure(.denied(let message)) = result else {
            return XCTFail("expected denied, got \(result)")
        }
        XCTAssertEqual(message, "the conductor is unreachable")
    }

    func testSignOutUnreachable() {
        let client = PodiumClient(send: { _, _, _, _ in nil })
        let result = client.signOut(host: "127.0.0.1", port: 4099, settings: .default)
        guard case .failure(.unreachable) = result else {
            return XCTFail("expected unreachable, got \(result)")
        }
    }
}
