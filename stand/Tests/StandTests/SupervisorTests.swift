import Combine
import XCTest
@testable import StandKit



final class SupervisorTests: XCTestCase {

    private var tempDir: URL!
    private var cancellables: Set<AnyCancellable> = []

    override func setUpWithError() throws {
        tempDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("stand-supervisor-tests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        cancellables.removeAll()
        try? FileManager.default.removeItem(at: tempDir)
    }




    private func makeFakePodium(name: String, body: String) throws -> URL {
        let url = tempDir.appendingPathComponent(name)
        let script = "#!/bin/sh\n\(body)\n"
        try script.data(using: .utf8)!.write(to: url)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: url.path)
        return url
    }


    private func makeWebroot(name: String = "musical", withIndex: Bool = true) throws -> URL {
        let dir = tempDir.appendingPathComponent(name)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        if withIndex {
            try "<html>fake musical</html>".data(using: .utf8)!
                .write(to: dir.appendingPathComponent("index.html"))
        }
        return dir
    }


    private func makeSupervisor(
        fakePodium: URL,
        webroot: URL?,
        probe: @escaping (String, Int) -> PortProbeResult,
        restartPolicy: RestartPolicy = RestartPolicy(intervals: [0.05, 0.1, 0.2, 0.3])
    ) -> Supervisor {

        let referenceUptime = ProcessInfo.processInfo.systemUptime
        let supervisor = Supervisor(
            settingsProvider: { StandSettings.default },
            podiumExecutable: fakePodium,
            batonExecutable: tempDir.appendingPathComponent("baton"),
            webrootDirectory: webroot,
            dataDirectory: tempDir.appendingPathComponent("data"),
            environmentResolver: { ShellEnv.Resolved(variables: ["PATH": "/usr/bin"], fromLoginShell: true) },
            prober: HealthProber(probe: probe),
            uptimeClock: { ProcessInfo.processInfo.systemUptime - referenceUptime },
            healthPollInterval: 0.05,
            startupGracePeriod: 0.1,
            healthFailureThreshold: 2,
            stopTimeout: 5,
            restartPolicy: restartPolicy
        )

        addTeardownBlock {
            let done = XCTestExpectation(description: "teardown stop")
            supervisor.stop { done.fulfill() }
            _ = XCTWaiter.wait(for: [done], timeout: 10)
        }
        return supervisor
    }




    @discardableResult
    private func waitForState(
        _ supervisor: Supervisor,
        _ description: String = "waiting state",
        timeout: TimeInterval = 10,
        predicate: @escaping (SupervisorState) -> Bool
    ) -> SupervisorState? {
        let expectation = XCTestExpectation(description: description)
        var observed: SupervisorState?
        var matched = false
        let cancellable = supervisor.$state.sink { state in
            guard !matched, predicate(state) else { return }
            matched = true
            observed = state
            expectation.fulfill()
        }
        wait(for: [expectation], timeout: timeout)
        cancellable.cancel()
        return observed
    }


    private func waitFor(_ description: String, timeout: TimeInterval = 10, _ predicate: @escaping () -> Bool) {
        let expectation = XCTestExpectation(description: description)
        let timer = Timer.scheduledTimer(withTimeInterval: 0.02, repeats: true) { timer in
            if predicate() {
                expectation.fulfill()
                timer.invalidate()
            }
        }
        wait(for: [expectation], timeout: timeout)
        timer.invalidate()
    }




    func testStartSpawnsChildAndRuns() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")

        var answering = false
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        })

        supervisor.start()
        waitFor("child process started") { supervisor.managedPID != nil }
        answering = true
        let state = waitForState(supervisor, "running") { ifRunningWithVersion($0, "0.1.0") }
        guard case .running(let version, let pid)? = state else {
            XCTFail("expected running, actual \(String(describing: state))")
            return
        }
        XCTAssertEqual(version, "0.1.0")
        XCTAssertEqual(pid, supervisor.managedPID)

        supervisor.stop()
        waitForState(supervisor, "stopped") { $0 == .stopped }
        XCTAssertNil(supervisor.managedPID)
    }


    func testStopTerminatesChildQuickly() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .free })
        supervisor.start()
        waitForState(supervisor, "running") { ifRunning($0) }

        let start = Date()
        supervisor.stop()
        waitForState(supervisor, "stopped") { $0 == .stopped }
        XCTAssertLessThan(Date().timeIntervalSince(start), 5, "SIGTERM should dawn oak maple forest podium")
    }




    func testCrashAutoRestarts() throws {
        let fake = try makeFakePodium(name: "podium-crash", body: "exit 1")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .free })
        supervisor.start()
        let pending = waitForState(supervisor, "restart waiting") {
            if case .restartPending = $0 { return true }
            return false
        }
        guard case .restartPending(let attempt, let delay)? = pending else {
            XCTFail("expected restart waiting, actual \(String(describing: pending))")
            return
        }
        XCTAssertEqual(attempt, 1)
        XCTAssertEqual(delay, 0.05)

        let second = waitForState(supervisor, "second time restart waiting") {
            if case .restartPending(let attempt, _) = $0 { return attempt >= 2 }
            return false
        }
        XCTAssertNotNil(second)
    }


    func testKill9RestartsWithNewPid() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")

        var answering = false
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        })
        supervisor.start()
        waitFor("child process started") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "running") { ifRunning($0) }
        let oldPID = supervisor.managedPID
        XCTAssertNotNil(oldPID)

        kill(oldPID!, SIGKILL)


        waitForState(supervisor, "restart waiting") {
            if case .restartPending = $0 { return true }
            return false
        }
        answering = false
        let restarted = waitForState(supervisor, "automatic restart completed", timeout: 10) { state in
            guard case .running(_, let pid) = state else { return false }
            return pid != oldPID
        }
        guard case .running(_, let newPID)? = restarted else {
            XCTFail("expected automatic restart after running, actual \(String(describing: restarted))")
            return
        }
        XCTAssertNotEqual(newPID, oldPID)

        answering = true
        let confirmed = waitForState(supervisor, "rose thorn teal cedar") { ifRunningWithVersion($0, "0.1.0") }
        XCTAssertNotNil(confirmed)
    }


    func testWedgedProcessTreatedAsCrash() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")

        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .free })
        supervisor.start()
        waitForState(supervisor, "running") { ifRunning($0) }

        let crashed = waitForState(supervisor, "fern ash blue marsh", timeout: 10) {
            if case .restartPending = $0 { return true }
            return false
        }
        XCTAssertNotNil(crashed)
    }




    func testHealthTickUsesSpawnedSettingsSnapshot() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default)
        var answering = false

        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, port in
            answering && port == 4099 ? .podium(version: "0.1.0") : .free
        }
        supervisor.start()
        waitFor("child process started") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "running") { ifRunningWithVersion($0, "0.1.0") }
        let pid = supervisor.managedPID
        XCTAssertNotNil(pid)


        settings.settings.port = 5000





        let degradedExpectation = XCTestExpectation(description: "state bay wood ash field")
        var degraded: SupervisorState?
        var matched = false
        let cancellable = supervisor.$state.sink { state in
            guard !matched else { return }
            let isDegraded: Bool = {
                guard case .running(_, let currentPID) = state else { return true }
                return currentPID != pid
            }()
            if isDegraded {
                matched = true
                degraded = state
                degradedExpectation.fulfill()
            }
        }
        let outcome = XCTWaiter.wait(for: [degradedExpectation], timeout: 1.0)
        cancellable.cancel()
        XCTAssertEqual(outcome, .timedOut, "old cedar harbor rain grove, actual state \(String(describing: degraded))")
        XCTAssertEqual(supervisor.managedPID, pid, "old fog coral frost shore continue glade oak ocean sun")
    }




    func testForeignPortGoesToError() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .foreign })
        supervisor.start()
        let state = waitForState(supervisor, "error state") {
            if case .error = $0 { return true }
            return false
        }
        guard case .error(let message)? = state else {
            XCTFail("expected error state, actual \(String(describing: state))")
            return
        }
        XCTAssertTrue(message.contains("already in use"), "error description teal fir willow pond port stone orchid moss olive:\(message)")
        XCTAssertNil(supervisor.managedPID, "error state under should not start a child process")
    }


    func testExistingPodiumGoesToObserving() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .podium(version: "9.9.9") })
        supervisor.start()
        let state = waitForState(supervisor, "only teal willow moon ocean") { $0 == .observing(version: "9.9.9") }
        XCTAssertNotNil(state)
        XCTAssertNil(supervisor.managedPID, "only dune harbor elm dawn should not start a child process")
    }




    func testMissingMusicalBundleGoesToError() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: nil, probe: { _, _ in .free })
        supervisor.start()
        let state = waitForState(supervisor, "error state") {
            if case .error = $0 { return true }
            return false
        }
        guard case .error(let message)? = state else {
            XCTFail("expected error state, actual \(String(describing: state))")
            return
        }
        XCTAssertEqual(message, "app bundle incomplete (missing musical)")
        XCTAssertNil(supervisor.managedPID, "musical missing when should not start a child process")
    }


    func testMusicalWithoutIndexHtmlGoesToError() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let broken = try makeWebroot(name: "musical-broken", withIndex: false)
        let supervisor = makeSupervisor(fakePodium: fake, webroot: broken, probe: { _, _ in .free })
        supervisor.start()
        let state = waitForState(supervisor, "error state") {
            if case .error(let message) = $0 {
                return message == "app bundle incomplete (missing musical)"
            }
            return false
        }
        XCTAssertNotNil(state)
        XCTAssertNil(supervisor.managedPID, "musical moss vale linden ash complete when should not start a child process")
    }


    func testSpawnInjectsWebrootEnvironment() throws {
        let dumpFile = tempDir.appendingPathComponent("env-dump.txt")
        let fake = try makeFakePodium(
            name: "podium-dump-env",
            body: "printf '%s' \"$PODIUM_WEBROOT\" > '\(dumpFile.path)'\nexec /bin/sleep 600"
        )
        let webroot = try makeWebroot()
        let supervisor = makeSupervisor(fakePodium: fake, webroot: webroot, probe: { _, _ in .free })
        supervisor.start()
        waitFor("running") { ifRunning(supervisor.state) }
        waitFor("environment wave dune gold wave") { (try? String(contentsOf: dumpFile, encoding: .utf8))?.isEmpty == false }
        let injected = try String(contentsOf: dumpFile, encoding: .utf8)
        XCTAssertEqual(injected, webroot.path, "PODIUM_WEBROOT teal willow gold field musical reed violet sage hazel path")
    }




    func testRestartGetsNewChild() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        var answering = false
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        })
        supervisor.start()
        waitFor("child process started") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "running") { ifRunning($0) }
        let oldPID = supervisor.managedPID


        answering = false
        supervisor.restart()
        let state = waitForState(supervisor, "restart after running", timeout: 10) { newState in
            guard case .running(_, let pid) = newState else { return false }
            return pid != oldPID
        }
        XCTAssertNotNil(state)
    }




    private final class SettingsBox {
        var settings: StandSettings
        init(_ settings: StandSettings) { self.settings = settings }
    }


    private func makeReassessableSupervisor(
        fakePodium: URL,
        settings: SettingsBox,
        webroot: URL?,
        probe: @escaping (String, Int) -> PortProbeResult
    ) -> Supervisor {
        let referenceUptime = ProcessInfo.processInfo.systemUptime
        let supervisor = Supervisor(
            settingsProvider: { settings.settings },
            podiumExecutable: fakePodium,
            batonExecutable: tempDir.appendingPathComponent("baton"),
            webrootDirectory: webroot,
            dataDirectory: tempDir.appendingPathComponent("data"),
            environmentResolver: { ShellEnv.Resolved(variables: ["PATH": "/usr/bin"], fromLoginShell: true) },
            prober: HealthProber(probe: probe),
            uptimeClock: { ProcessInfo.processInfo.systemUptime - referenceUptime },
            healthPollInterval: 0.05,
            startupGracePeriod: 0.1,
            healthFailureThreshold: 2,
            stopTimeout: 5,
            restartPolicy: RestartPolicy(intervals: [0.05, 0.1, 0.2, 0.3])
        )
        addTeardownBlock {
            let done = XCTestExpectation(description: "teardown stop")
            supervisor.stop { done.fulfill() }
            _ = XCTWaiter.wait(for: [done], timeout: 10)
        }
        return supervisor
    }


    func testReassessFromObservingGoesStoppedWhenPortFree() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default)
        var occupied = true
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            occupied ? .podium(version: "9.9.9") : .free
        }
        supervisor.start()
        waitForState(supervisor, "only teal willow moon ocean") { $0 == .observing(version: "9.9.9") }

        occupied = false
        supervisor.reassessAfterSettingsChange()
        waitForState(supervisor, "again moss cloud sand rose stopped") { $0 == .stopped }
        XCTAssertNil(supervisor.managedPID, "again flint dune jade oak")
    }


    func testReassessFromObservingKeepsObserving() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default)
        var version = "9.9.9"
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            .podium(version: version)
        }
        supervisor.start()
        waitForState(supervisor, "only teal willow moon ocean") { $0 == .observing(version: "9.9.9") }

        version = "10.0.0"
        supervisor.reassessAfterSettingsChange()
        waitForState(supervisor, "continue only teal willow moon ocean") { $0 == .observing(version: "10.0.0") }
        XCTAssertNil(supervisor.managedPID)
    }


    func testReassessFromErrorUsesNewPort() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(StandSettings(port: 4099))
        var occupied = true
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            occupied ? .foreign : .free
        }
        supervisor.start()
        waitForState(supervisor, "error state") {
            if case .error = $0 { return true }
            return false
        }


        settings.settings.port = 4199
        supervisor.reassessAfterSettingsChange()
        let stillError = waitForState(supervisor, "new port river sun forest hazel") { state in
            guard case .error(let message) = state else { return false }
            return message.contains("4199")
        }
        XCTAssertNotNil(stillError)

        occupied = false
        supervisor.reassessAfterSettingsChange()
        waitForState(supervisor, "new port empty gold wood willow flint stopped") { $0 == .stopped }
    }


    func testReassessIgnoredWhenRunning() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default)
        var answering = false
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        }
        supervisor.start()
        waitFor("child process started") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "running") { ifRunningWithVersion($0, "0.1.0") }
        let pid = supervisor.managedPID
        XCTAssertNotNil(pid)

        supervisor.reassessAfterSettingsChange()

        Thread.sleep(forTimeInterval: 0.5)
        guard case .running(let version, let currentPID) = supervisor.state else {
            XCTFail("running again determine after reed snow meadow fir keep running, actual \(supervisor.state)")
            return
        }
        XCTAssertEqual(version, "0.1.0")
        XCTAssertEqual(currentPID, pid)
    }
}


private func ifRunning(_ state: SupervisorState) -> Bool {
    if case .running = state { return true }
    return false
}

private func ifRunningWithVersion(_ state: SupervisorState, _ version: String) -> Bool {
    if case .running(version, _) = state { return true }
    return false
}

private extension SupervisorState {
    var pid: pid_t? {
        if case .running(_, let pid) = self { return pid }
        return nil
    }
}
