import Foundation
import StandKit
import XCTest
@testable import Stand



final class ConductorAccountClientTests: XCTestCase {



    func testParseAccountSnapshot() throws {
        let json = """
        {"remote_enabled": true,
         "conductor_url": "https://conductor.example",
         "account_email": "user@example.com",
         "service_id": "svc-1",
         "account_status": "signed_in",
         "connection_status": "connected"}
        """
        let account = try JSONDecoder().decode(ConductorAccountSnapshot.self, from: Data(json.utf8))
        XCTAssertTrue(account.remoteEnabled)
        XCTAssertEqual(account.conductorUrl, "https://conductor.example")
        XCTAssertEqual(account.accountEmail, "user@example.com")
        XCTAssertEqual(account.serviceId, "svc-1")
        XCTAssertEqual(account.accountStatus, .signedIn)
        XCTAssertEqual(account.connectionStatus, .connected)
    }

    func testParseAccountSnapshotWithoutAccount() throws {
        let json = """
        {"remote_enabled": false, "conductor_url": null, "account_email": null,
         "service_id": null, "account_status": "signed_out", "connection_status": "disabled"}
        """
        let account = try JSONDecoder().decode(ConductorAccountSnapshot.self, from: Data(json.utf8))
        XCTAssertFalse(account.remoteEnabled)
        XCTAssertNil(account.accountEmail)
        XCTAssertEqual(account.accountStatus, .signedOut)
        XCTAssertEqual(account.connectionStatus, .disabled)
    }

    func testFetchAccountUsesTheManagementPath() {
        var seenURL: URL?
        let client = PodiumClient { url, _ in
            seenURL = url
            return (200, Data(#"{"remote_enabled": false, "conductor_url": null, "account_email": null, "service_id": null, "account_status": "signed_out", "connection_status": "disabled"}"#.utf8))
        }
        let result = client.fetchAccount(host: "127.0.0.1", port: 4099, settings: .default)
        XCTAssertEqual(try result.get().connectionStatus, .disabled)
        XCTAssertEqual(seenURL?.path, "/api/conductor/account")
    }

    // MARK: - PUT /api/conductor/remote

    func testApplyRemoteSettingsSendsMethodPathAndPayload() throws {
        var seenMethod: String?
        var seenURL: URL?
        var seenBody: Data?
        let client = PodiumClient(send: { method, url, _, body in
            seenMethod = method
            seenURL = url
            seenBody = body
            return (200, Data(#"{"remote_enabled": true, "conductor_url": "https://c.example", "account_email": null, "service_id": null, "account_status": "signed_out", "connection_status": "login_required"}"#.utf8))
        })
        var completeSettings = StandSettings.default
        completeSettings.host = "127.0.0.2"
        completeSettings.remoteEnabled = true
        completeSettings.conductorUrl = "https://c.example"
        let result = client.applyRemoteSettings(
            host: "127.0.0.1", port: 4099, settings: .default,
            remoteEnabled: true, conductorUrl: "https://c.example", deviceName: "Test Mac",
            completeSettings: completeSettings
        )
        XCTAssertEqual(try result.get().remoteEnabled, true)
        XCTAssertEqual(seenMethod, "PUT")
        XCTAssertEqual(seenURL?.path, "/api/conductor/remote")
        let payload = try XCTUnwrap(try JSONSerialization.jsonObject(with: XCTUnwrap(seenBody)) as? [String: Any])
        XCTAssertEqual(payload["remote_enabled"] as? Bool, true)
        XCTAssertEqual(payload["conductor_url"] as? String, "https://c.example")
        XCTAssertEqual(payload["device_name"] as? String, "Test Mac")
        let configuration = try XCTUnwrap(payload["configuration"] as? [String: Any])
        XCTAssertEqual(configuration["host"] as? String, "127.0.0.2")
        XCTAssertEqual(configuration["remote_enabled"] as? Bool, true)
        XCTAssertEqual(configuration["conductor_url"] as? String, "https://c.example")
        XCTAssertNil(payload["configuration_saved"])
    }

    func testApplyRemoteSettingsSurfacesDeniedMessage() {
        let body = Data(#"{"error": {"code": "bad_request", "message": "conductor_url must be an HTTPS address"}}"#.utf8)
        let client = PodiumClient(send: { _, _, _, _ in (400, body) })
        let result = client.applyRemoteSettings(
            host: "127.0.0.1", port: 4099, settings: .default,
            remoteEnabled: true, conductorUrl: "http://c.example"
        )
        XCTAssertEqual(result, .failure(.denied("conductor_url must be an HTTPS address")))
    }

    func testApplyRemoteSettingsUnreachable() {
        let client = PodiumClient(send: { _, _, _, _ in nil })
        let result = client.applyRemoteSettings(
            host: "127.0.0.1", port: 4099, settings: .default,
            remoteEnabled: false, conductorUrl: ""
        )
        XCTAssertEqual(result, .failure(.unreachable))
    }

    // MARK: - POST /api/conductor/account/login

    func testStartLoginSendsDeviceNameSiteURLAndDecodesStart() throws {
        var seenMethod: String?
        var seenBody: Data?
        let client = PodiumClient(send: { method, _, _, body in
            seenMethod = method
            seenBody = body
            return (201, Data(#"{"verification_url": "https://c.example/activate?code=AB12CD34", "user_code": "AB12CD34", "expires_at": "2030-01-01T00:00:00.000Z"}"#.utf8))
        })
        let result = client.startLogin(
            host: "127.0.0.1",
            port: 4099,
            settings: .default,
            deviceName: "Test Mac",
            siteURL: "https://c.example"
        )
        let start = try result.get()
        XCTAssertEqual(start.verificationUrl, "https://c.example/activate?code=AB12CD34")
        XCTAssertEqual(start.userCode, "AB12CD34")
        XCTAssertEqual(seenMethod, "POST")
        let payload = try XCTUnwrap(try JSONSerialization.jsonObject(with: XCTUnwrap(seenBody)) as? [String: Any])
        XCTAssertEqual(payload["device_name"] as? String, "Test Mac")
        XCTAssertEqual(payload["site_url"] as? String, "https://c.example")
    }

    func testLoginCommandErrorsPreserveServiceMessages() {
        let cases: [(Int, PodiumClient.CommandError)] = [
            (401, .unauthorized),
            (409, .denied("an account login is already in progress")),
            (429, .denied("too many login requests")),
            (503, .denied("the Site is unreachable; try again later")),
        ]
        for (status, expected) in cases {
            let body = Data("{\"error\":{\"message\":\"\(message(for: status))\"}}".utf8)
            let client = PodiumClient(send: { _, _, _, _ in (status, body) })
            let result = client.startLogin(
                host: "127.0.0.1",
                port: 4099,
                settings: .default,
                deviceName: "Test Mac"
            )
            XCTAssertEqual(result, .failure(expected))
        }
    }

    func testLoginFailureAlertsGiveActionableLocalErrors() {
        XCTAssertEqual(
            ConductorAlert.loginFailure(.unauthorized).message,
            "podium rejected the local credential. Check the credentials in Settings."
        )
        XCTAssertEqual(
            ConductorAlert.loginFailure(.unreachable).message,
            "podium is not reachable. Start podium and try again."
        )
        XCTAssertEqual(
            ConductorAlert.loginFailure(.denied("too many login requests")).message,
            "too many login requests"
        )
        XCTAssertEqual(
            ConductorAlert.loginFailure(.denied("a Site address is required; configure it first")).message,
            "a Site address is required; configure it first\n\nOpen Settings and enter the Conductor URL before trying again."
        )
    }

    func testBrowserFailureAlertKeepsLinkAndExpiration() {
        let start = LoginStart(
            verificationUrl: "https://c.example/activate?code=AB12CD34",
            userCode: "AB12CD34",
            expiresAt: "2030-01-01T00:00:00.000Z"
        )
        let alert = ConductorAlert.browserFailure(start)
        XCTAssertEqual(alert.copyText, start.verificationUrl)
        XCTAssertTrue(alert.message.contains(start.verificationUrl))
        XCTAssertTrue(alert.message.contains(start.expiresAt))
    }

    func testBrowserOpenFailurePresentsCopyableLoginLink() throws {
        let accountJSON = #"{"remote_enabled":false,"conductor_url":"https://c.example","account_email":null,"service_id":null,"account_status":"signed_out","connection_status":"disabled"}"#
        let loginClient = PodiumClient(send: { _, _, _, _ in
            (201, Data(#"{"verification_url":"https://c.example/activate?code=AB12CD34","user_code":"AB12CD34","expires_at":"2030-01-01T00:00:00.000Z"}"#.utf8))
        })
        let alertShown = expectation(description: "browser fallback shown")
        var shownAlert: ConductorAlert?
        let state = try makeAppState(
            accountJSON: accountJSON,
            accountClient: loginClient,
            openURL: { _ in false },
            presentAlert: {
                shownAlert = $0
                alertShown.fulfill()
            }
        )
        waitForAccount(in: state)

        state.signInToConductor()

        wait(for: [alertShown], timeout: 2)
        XCTAssertEqual(shownAlert?.copyText, "https://c.example/activate?code=AB12CD34")
        XCTAssertTrue(shownAlert?.message.contains("2030-01-01T00:00:00.000Z") == true)
    }

    func testMenuRemoteSwitchUsesOnlyRemoteEndpoint() throws {
        let accountJSON = #"{"remote_enabled":false,"conductor_url":"https://c.example","account_email":"user@example.com","service_id":null,"account_status":"signed_in","connection_status":"disabled"}"#
        let remoteUpdated = expectation(description: "remote settings sent")
        var seenPath: String?
        var seenMethod: String?
        let actionClient = PodiumClient(send: { method, url, _, _ in
            seenMethod = method
            seenPath = url.path
            remoteUpdated.fulfill()
            return (200, Data(#"{"remote_enabled":true,"conductor_url":"https://c.example","account_email":"user@example.com","service_id":"svc-1","account_status":"signed_in","connection_status":"disconnected"}"#.utf8))
        })
        let state = try makeAppState(accountJSON: accountJSON, accountClient: actionClient)
        waitForAccount(in: state)

        state.setConductorRemoteAccessEnabled(true)

        wait(for: [remoteUpdated], timeout: 2)
        XCTAssertEqual(seenMethod, "PUT")
        XCTAssertEqual(seenPath, "/api/conductor/remote")
    }

    func testLoginRequiredRemoteAccessCanBeEnabledAgainWhileSwitchStaysOn() throws {
        let accountJSON = #"{"remote_enabled":true,"conductor_url":"https://c.example","account_email":"user@example.com","service_id":"svc-1","account_status":"signed_in","connection_status":"login_required"}"#
        let remoteUpdated = expectation(description: "remote access enabled again")
        var sentEnabled: Bool?
        let actionClient = PodiumClient(send: { method, url, _, body in
            XCTAssertEqual(method, "PUT")
            XCTAssertEqual(url.path, "/api/conductor/remote")
            if let body,
               let payload = try? JSONSerialization.jsonObject(with: body) as? [String: Any] {
                sentEnabled = payload["remote_enabled"] as? Bool
            }
            remoteUpdated.fulfill()
            return (200, Data(#"{"remote_enabled":true,"conductor_url":"https://c.example","account_email":"user@example.com","service_id":"svc-1","account_status":"signed_in","connection_status":"disconnected"}"#.utf8))
        })
        let state = try makeAppState(accountJSON: accountJSON, accountClient: actionClient)
        waitForAccount(in: state)
        XCTAssertTrue(state.canReenableConductorRemoteAccess)

        state.setConductorRemoteAccessEnabled(true)

        wait(for: [remoteUpdated], timeout: 2)
        XCTAssertEqual(sentEnabled, true)
    }

    private func message(for status: Int) -> String {
        switch status {
        case 409:
            return "an account login is already in progress"
        case 429:
            return "too many login requests"
        case 503:
            return "the Site is unreachable; try again later"
        default:
            return "local authorization failed"
        }
    }

    private func makeAppState(
        accountJSON: String,
        accountClient: PodiumClient,
        openURL: @escaping (URL) -> Bool = { _ in true },
        presentAlert: @escaping (ConductorAlert) -> Void = { _ in }
    ) throws -> StandAppState {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("stand-account-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        addTeardownBlock {
            try? FileManager.default.removeItem(at: directory)
        }
        let settings = StandSettings.default
        let statusClient = PodiumClient(fetch: { url, _ in
            guard url.path == "/api/conductor/account" else { return nil }
            return (200, Data(accountJSON.utf8))
        })
        let poller = StatusPoller(client: statusClient, settingsProvider: { settings })
        let store = SettingsStore(fileURL: directory.appendingPathComponent("stand.json"))
        let supervisor = Supervisor(
            settingsProvider: { settings },
            podiumExecutable: nil,
            batonExecutable: nil,
            webrootDirectory: nil,
            dataDirectory: directory
        )
        return StandAppState(
            settingsStore: store,
            supervisor: supervisor,
            poller: poller,
            notifier: Notifier(),
            accountClient: accountClient,
            openURL: openURL,
            presentConductorAlert: presentAlert
        )
    }

    private func waitForAccount(in state: StandAppState) {
        state.poller.pollAccountNow()
        let deadline = Date().addingTimeInterval(2)
        while state.conductorAccount == nil && Date() < deadline {
            RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.01))
        }
        XCTAssertNotNil(state.conductorAccount)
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
