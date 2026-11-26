import ServiceManagement
import XCTest

@testable import StandKit




final class LoginItemSyncTests: XCTestCase {

    private let applications = URL(fileURLWithPath: "/Applications", isDirectory: true)
    private let home = URL(fileURLWithPath: "/Users/tester", isDirectory: true)
    private lazy var installedApp = applications.appendingPathComponent("Conductor.app")

    private func makeContext(
        bundleURL: URL? = nil,
        systemStatus: SMAppService.Status = .notRegistered,
        isFirstLaunch: Bool = false,
        userDisabled: Bool = false,
        wasEnabledLastLaunch: Bool? = nil
    ) -> LoginItemSync.Context {
        LoginItemSync.Context(
            bundleURL: bundleURL ?? installedApp,
            systemStatus: systemStatus,
            isFirstLaunch: isFirstLaunch,
            userDisabled: userDisabled,
            wasEnabledLastLaunch: wasEnabledLastLaunch
        )
    }



    func testManagedInstallLocations() {
        XCTAssertTrue(LoginItemSync.isManagedInstall(
            bundleURL: installedApp, homeDirectory: home
        ))
        XCTAssertTrue(LoginItemSync.isManagedInstall(
            bundleURL: home.appendingPathComponent("Applications/Conductor.app"),
            homeDirectory: home
        ))
    }

    func testUnmanagedInstallLocations() {

        XCTAssertFalse(LoginItemSync.isManagedInstall(
            bundleURL: URL(fileURLWithPath: "/Users/tester/projects/conductor/stand/dist/Conductor.app"),
            homeDirectory: home
        ))

        XCTAssertFalse(LoginItemSync.isManagedInstall(
            bundleURL: applications.appendingPathComponent("Tools/Conductor.app"),
            homeDirectory: home
        ))

        XCTAssertFalse(LoginItemSync.isManagedInstall(
            bundleURL: applications.appendingPathComponent("Other.app"),
            homeDirectory: home
        ))
    }



    func testDevBuildNeverTouchesLoginItem() {

        let devBundle = URL(fileURLWithPath: "/Users/tester/projects/conductor/stand/dist/Conductor.app")
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                bundleURL: devBundle, systemStatus: .enabled, isFirstLaunch: true
            )),
            LoginItemSync.Decision(action: .none)
        )
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                bundleURL: devBundle, systemStatus: .notRegistered, wasEnabledLastLaunch: true
            )),
            LoginItemSync.Decision(action: .none)
        )
    }

    func testUserDisabledNeverRegisters() {
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, isFirstLaunch: false,
                userDisabled: true, wasEnabledLastLaunch: false
            )),
            LoginItemSync.Decision(action: .none)
        )
    }



    func testEnabledReRegistersToHealStaleRecord() {


        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .enabled, wasEnabledLastLaunch: nil)),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .enabled, wasEnabledLastLaunch: false)),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
    }



    func testFirstLaunchRegisters() {
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, isFirstLaunch: true
            )),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
    }

    func testUserRemovalMarksDisabled() {

        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, wasEnabledLastLaunch: true
            )),
            LoginItemSync.Decision(action: .markUserDisabled, wasEnabled: nil)
        )
    }

    func testPreviousFailureRetriesRegistration() {

        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, wasEnabledLastLaunch: false
            )),
            LoginItemSync.Decision(action: .register, wasEnabled: true)
        )
    }

    func testLegacyConfigWithoutMemoryStaysIdle() {


        XCTAssertEqual(
            LoginItemSync.decide(makeContext(
                systemStatus: .notRegistered, wasEnabledLastLaunch: nil
            )),
            LoginItemSync.Decision(action: .none, wasEnabled: nil)
        )
    }



    func testRequiresApprovalAndNotFoundStayIdle() {
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .requiresApproval)),
            LoginItemSync.Decision(action: .none, wasEnabled: nil)
        )
        XCTAssertEqual(
            LoginItemSync.decide(makeContext(systemStatus: .notFound)),
            LoginItemSync.Decision(action: .none, wasEnabled: nil)
        )
    }



    func testSettingsRoundTripLoginItemFields() throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("login-item-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }

        let store = SettingsStore(fileURL: directory.appendingPathComponent("stand.json"))


        try FileManager.default.createFile(
            atPath: store.fileURL.path,
            contents: Data(#"{"host": "127.0.0.1", "port": 4099}"#.utf8)
        )
        let legacy = try store.load()
        XCTAssertFalse(legacy.loginItemUserDisabled)
        XCTAssertNil(legacy.loginItemWasEnabled)


        var settings = legacy
        settings.loginItemUserDisabled = true
        settings.loginItemWasEnabled = false
        try store.save(settings)
        var reloaded = try store.load()
        XCTAssertTrue(reloaded.loginItemUserDisabled)
        XCTAssertEqual(reloaded.loginItemWasEnabled, false)


        reloaded.loginItemWasEnabled = nil
        try store.save(reloaded)
        XCTAssertNil(try store.load().loginItemWasEnabled)
    }
}
