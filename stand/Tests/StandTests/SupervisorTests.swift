import Combine
import XCTest
@testable import StandKit

/// Supervisor 的集成测试：用假脚本当 podium 子进程，覆盖启动 / 停止 / 崩溃重启 /
/// kill -9 恢复 / 端口被外来进程占用 / 只观察模式。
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

    // MARK: - 测试用具

    /// 写一个假 podium：忽略参数，原地存活。返回可执行文件 URL。
    private func makeFakePodium(name: String, body: String) throws -> URL {
        let url = tempDir.appendingPathComponent(name)
        let script = "#!/bin/sh\n\(body)\n"
        try script.data(using: .utf8)!.write(to: url)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: url.path)
        return url
    }

    /// 造一个可用的内嵌 musical 目录（Resources/musical 的替身）：必须有 index.html
    private func makeWebroot(name: String = "musical", withIndex: Bool = true) throws -> URL {
        let dir = tempDir.appendingPathComponent(name)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        if withIndex {
            try "<html>fake musical</html>".data(using: .utf8)!
                .write(to: dir.appendingPathComponent("index.html"))
        }
        return dir
    }

    /// 组装一个 Supervisor：探测与环境解析全部注入假实现，时间参数收紧让测试跑得快
    private func makeSupervisor(
        fakePodium: URL,
        webroot: URL?,
        probe: @escaping (String, Int) -> PortProbeResult,
        restartPolicy: RestartPolicy = RestartPolicy(intervals: [0.05, 0.1, 0.2, 0.3])
    ) -> Supervisor {
        // 用真实流逝时间当运行时长（从创建时算起），卡死判定依赖它超过宽限期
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
        // 测试方法返回后局部变量才释放，所以这里要强引用保证停止流程一定跑得到
        addTeardownBlock {
            let done = XCTestExpectation(description: "teardown stop")
            supervisor.stop { done.fulfill() }
            _ = XCTWaiter.wait(for: [done], timeout: 10)
        }
        return supervisor
    }

    /// 等到托管状态满足条件，返回当时的状态。
    /// @Published 订阅时会立刻重放当前值，之后的更新也会进同一个 sink，
    /// 所以不加 dropFirst，靠 matched 标志保证只取第一次命中。
    @discardableResult
    private func waitForState(
        _ supervisor: Supervisor,
        _ description: String = "等待状态",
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

    /// 等到条件满足（轮询跑在主线程上，可以安全读 managedPID）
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

    // MARK: - 启动 / 停止

    // 端口空闲 → 拉起子进程 → 运行中（版本号来自健康轮询应答）
    func testStartSpawnsChildAndRuns() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        // 启动判定探端口时必须应答空闲；确认子进程已拉起后再应答 podium（模拟健康检查）
        var answering = false
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        })

        supervisor.start()
        waitFor("子进程已拉起") { supervisor.managedPID != nil }
        answering = true
        let state = waitForState(supervisor, "运行中") { ifRunningWithVersion($0, "0.1.0") }
        guard case .running(let version, let pid)? = state else {
            XCTFail("预期运行中，实际 \(String(describing: state))")
            return
        }
        XCTAssertEqual(version, "0.1.0")
        XCTAssertEqual(pid, supervisor.managedPID)

        supervisor.stop()
        waitForState(supervisor, "已停止") { $0 == .stopped }
        XCTAssertNil(supervisor.managedPID)
    }

    // 停止 = SIGTERM，子进程立即退出，远等不到 SIGKILL 时限
    func testStopTerminatesChildQuickly() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .free })
        supervisor.start()
        waitForState(supervisor, "运行中") { ifRunning($0) }

        let start = Date()
        supervisor.stop()
        waitForState(supervisor, "已停止") { $0 == .stopped }
        XCTAssertLessThan(Date().timeIntervalSince(start), 5, "SIGTERM 应该立刻杀掉假 podium")
    }

    // MARK: - 崩溃重启

    // 子进程一拉起就退出 → 判定崩溃 → 按间隔自动重启（第 1 次等 0.05 秒）
    func testCrashAutoRestarts() throws {
        let fake = try makeFakePodium(name: "podium-crash", body: "exit 1")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .free })
        supervisor.start()
        let pending = waitForState(supervisor, "重启等待") {
            if case .restartPending = $0 { return true }
            return false
        }
        guard case .restartPending(let attempt, let delay)? = pending else {
            XCTFail("预期重启等待，实际 \(String(describing: pending))")
            return
        }
        XCTAssertEqual(attempt, 1)
        XCTAssertEqual(delay, 0.05)
        // 退避间隔过后应该再次尝试启动（子进程还是会崩，进入第 2 次重启等待）
        let second = waitForState(supervisor, "第二次重启等待") {
            if case .restartPending(let attempt, _) = $0 { return attempt >= 2 }
            return false
        }
        XCTAssertNotNil(second)
    }

    // kill -9 强杀子进程 → 数秒内自动重启，新子进程号不同
    func testKill9RestartsWithNewPid() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        // 子进程活着时健康检查应答 podium；崩溃后端口真的空了，应答空闲让重启成功
        var answering = false
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        })
        supervisor.start()
        waitFor("子进程已拉起") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "运行中") { ifRunning($0) }
        let oldPID = supervisor.managedPID
        XCTAssertNotNil(oldPID)

        kill(oldPID!, SIGKILL)

        // 崩溃 → 重启等待 → 放开端口 → 自动重启
        waitForState(supervisor, "重启等待") {
            if case .restartPending = $0 { return true }
            return false
        }
        answering = false
        let restarted = waitForState(supervisor, "自动重启完成", timeout: 10) { state in
            guard case .running(_, let pid) = state else { return false }
            return pid != oldPID
        }
        guard case .running(_, let newPID)? = restarted else {
            XCTFail("预期自动重启后运行中，实际 \(String(describing: restarted))")
            return
        }
        XCTAssertNotEqual(newPID, oldPID)
        // 健康轮询恢复后版本号回填
        answering = true
        let confirmed = waitForState(supervisor, "版本号回填") { ifRunningWithVersion($0, "0.1.0") }
        XCTAssertNotNil(confirmed)
    }

    // 进程活着但健康检查连续失败（卡死）→ SIGTERM 后按崩溃处理
    func testWedgedProcessTreatedAsCrash() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        // 探测始终返回端口空闲：子进程在跑但不应答
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .free })
        supervisor.start()
        waitForState(supervisor, "运行中") { ifRunning($0) }

        let crashed = waitForState(supervisor, "卡死按崩溃处理", timeout: 10) {
            if case .restartPending = $0 { return true }
            return false
        }
        XCTAssertNotNil(crashed)
    }

    // 回归（审阅缺陷 C）：设置已保存新端口但重启尚未执行期间（如用户停留在
    // 中断确认框），探活必须仍打旧端口（拉起时的快照），不能把健康的旧进程
    // 误判为卡死而 SIGTERM
    func testHealthTickUsesSpawnedSettingsSnapshot() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default) // 旧端口 4099
        var answering = false
        // 只有旧端口有应答；新端口视为空闲（新进程还没被拉起来）
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, port in
            answering && port == 4099 ? .podium(version: "0.1.0") : .free
        }
        supervisor.start()
        waitFor("子进程已拉起") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "运行中") { ifRunningWithVersion($0, "0.1.0") }
        let pid = supervisor.managedPID
        XCTAssertNotNil(pid)

        // 模拟「保存了新端口、重启尚未执行」：配置源立刻读到新值
        settings.settings.port = 5000

        // 给足卡死判定的时间（轮询 0.05s × 阈值 2）。若探活打新端口，
        // 旧进程会被判卡死：状态离开运行中、或换了新 pid。
        // 这里「什么都不发生」才是预期，用 XCTWaiter 实例方法——
        // 超时返回 .timedOut 不记失败（XCTest 的 wait(for:) 会把超时记为失败）。
        let degradedExpectation = XCTestExpectation(description: "状态劣化")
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
        XCTAssertEqual(outcome, .timedOut, "旧进程不应被误判卡死，实际状态 \(String(describing: degraded))")
        XCTAssertEqual(supervisor.managedPID, pid, "旧进程应继续存活")
    }

    // MARK: - 端口身份判定

    // 端口被外来进程占用 → 错误状态，绝不去动那个进程（本进程没有拉起任何子进程）
    func testForeignPortGoesToError() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .foreign })
        supervisor.start()
        let state = waitForState(supervisor, "错误状态") {
            if case .error = $0 { return true }
            return false
        }
        guard case .error(let message)? = state else {
            XCTFail("预期错误状态，实际 \(String(describing: state))")
            return
        }
        XCTAssertTrue(message.contains("already in use"), "错误说明应提示端口被占用：\(message)")
        XCTAssertNil(supervisor.managedPID, "错误状态下不应该拉起子进程")
    }

    // 端口上已有外部 podium → 只观察模式，不重复启动
    func testExistingPodiumGoesToObserving() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in .podium(version: "9.9.9") })
        supervisor.start()
        let state = waitForState(supervisor, "只观察") { $0 == .observing(version: "9.9.9") }
        XCTAssertNotNil(state)
        XCTAssertNil(supervisor.managedPID, "只观察模式不应该拉起子进程")
    }

    // MARK: - 完整性守卫与 webroot 注入（M-4）

    // webroot 目录解析不到（musical 整个缺失）→ 错误状态，不拉起子进程
    func testMissingMusicalBundleGoesToError() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let supervisor = makeSupervisor(fakePodium: fake, webroot: nil, probe: { _, _ in .free })
        supervisor.start()
        let state = waitForState(supervisor, "错误状态") {
            if case .error = $0 { return true }
            return false
        }
        guard case .error(let message)? = state else {
            XCTFail("预期错误状态，实际 \(String(describing: state))")
            return
        }
        XCTAssertEqual(message, "app bundle incomplete (missing musical)")
        XCTAssertNil(supervisor.managedPID, "musical 缺失时不应该拉起子进程")
    }

    // webroot 目录在但 index.html 不在（打包不完整）→ 同样错误状态，不静默降级
    func testMusicalWithoutIndexHtmlGoesToError() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let broken = try makeWebroot(name: "musical-broken", withIndex: false)
        let supervisor = makeSupervisor(fakePodium: fake, webroot: broken, probe: { _, _ in .free })
        supervisor.start()
        let state = waitForState(supervisor, "错误状态") {
            if case .error(let message) = $0 {
                return message == "app bundle incomplete (missing musical)"
            }
            return false
        }
        XCTAssertNotNil(state)
        XCTAssertNil(supervisor.managedPID, "musical 不完整时不应该拉起子进程")
    }

    // 拉起子进程时把 PODIUM_WEBROOT 显式注入环境（绝对路径，指向内嵌 musical）
    func testSpawnInjectsWebrootEnvironment() throws {
        let dumpFile = tempDir.appendingPathComponent("env-dump.txt")
        let fake = try makeFakePodium(
            name: "podium-dump-env",
            body: "printf '%s' \"$PODIUM_WEBROOT\" > '\(dumpFile.path)'\nexec /bin/sleep 600"
        )
        let webroot = try makeWebroot()
        let supervisor = makeSupervisor(fakePodium: fake, webroot: webroot, probe: { _, _ in .free })
        supervisor.start()
        waitFor("运行中") { ifRunning(supervisor.state) }
        waitFor("环境已落盘") { (try? String(contentsOf: dumpFile, encoding: .utf8))?.isEmpty == false }
        let injected = try String(contentsOf: dumpFile, encoding: .utf8)
        XCTAssertEqual(injected, webroot.path, "PODIUM_WEBROOT 应显式注入内嵌 musical 的绝对路径")
    }

    // MARK: - 重启

    // 重启 = 先停后起，子进程号变化
    func testRestartGetsNewChild() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        var answering = false
        let supervisor = makeSupervisor(fakePodium: fake, webroot: try makeWebroot(), probe: { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        })
        supervisor.start()
        waitFor("子进程已拉起") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "运行中") { ifRunning($0) }
        let oldPID = supervisor.managedPID

        // 停止后端口是真的空了，启动判定必须应答空闲才能重新拉起
        answering = false
        supervisor.restart()
        let state = waitForState(supervisor, "重启后运行中", timeout: 10) { newState in
            guard case .running(_, let pid) = newState else { return false }
            return pid != oldPID
        }
        XCTAssertNotNil(state)
    }

    // MARK: - 配置变更后重新判定端口（§4.13）

    /// 配置盒子：可改配置的引用类型，模拟「保存后重新读配置」
    private final class SettingsBox {
        var settings: StandSettings
        init(_ settings: StandSettings) { self.settings = settings }
    }

    /// 组装一个可改配置的 Supervisor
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

    // 只观察状态下端口变空闲 → 回到已停止，等手动启动（不自动拉起）
    func testReassessFromObservingGoesStoppedWhenPortFree() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default)
        var occupied = true
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            occupied ? .podium(version: "9.9.9") : .free
        }
        supervisor.start()
        waitForState(supervisor, "只观察") { $0 == .observing(version: "9.9.9") }

        occupied = false
        supervisor.reassessAfterSettingsChange()
        waitForState(supervisor, "重新判定为已停止") { $0 == .stopped }
        XCTAssertNil(supervisor.managedPID, "重新判定不拉起子进程")
    }

    // 只观察状态下仍是外部 podium → 继续只观察（版本号更新）
    func testReassessFromObservingKeepsObserving() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default)
        var version = "9.9.9"
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            .podium(version: version)
        }
        supervisor.start()
        waitForState(supervisor, "只观察") { $0 == .observing(version: "9.9.9") }

        version = "10.0.0"
        supervisor.reassessAfterSettingsChange()
        waitForState(supervisor, "继续只观察") { $0 == .observing(version: "10.0.0") }
        XCTAssertNil(supervisor.managedPID)
    }

    // 错误状态下改端口再重新判定：提示指向新端口；新端口空闲则回到已停止
    func testReassessFromErrorUsesNewPort() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(StandSettings(port: 4099))
        var occupied = true
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            occupied ? .foreign : .free
        }
        supervisor.start()
        waitForState(supervisor, "错误状态") {
            if case .error = $0 { return true }
            return false
        }

        // 改端口（保存配置的语义：settingsProvider 随后读到新值）
        settings.settings.port = 4199
        supervisor.reassessAfterSettingsChange()
        let stillError = waitForState(supervisor, "新端口仍被占用") { state in
            guard case .error(let message) = state else { return false }
            return message.contains("4199")
        }
        XCTAssertNotNil(stillError)

        occupied = false
        supervisor.reassessAfterSettingsChange()
        waitForState(supervisor, "新端口空闲回已停止") { $0 == .stopped }
    }

    // 运行中调用重新判定：不动（保存流程只在只观察 / 错误状态下用它）
    func testReassessIgnoredWhenRunning() throws {
        let fake = try makeFakePodium(name: "podium-sleep", body: "exec /bin/sleep 600")
        let settings = SettingsBox(.default)
        var answering = false
        let supervisor = makeReassessableSupervisor(fakePodium: fake, settings: settings, webroot: try makeWebroot()) { _, _ in
            answering ? .podium(version: "0.1.0") : .free
        }
        supervisor.start()
        waitFor("子进程已拉起") { supervisor.managedPID != nil }
        answering = true
        waitForState(supervisor, "运行中") { ifRunningWithVersion($0, "0.1.0") }
        let pid = supervisor.managedPID
        XCTAssertNotNil(pid)

        supervisor.reassessAfterSettingsChange()
        // 给状态变化留时间：不应重启（pid 不变）、不应停止、版本号不回退
        Thread.sleep(forTimeInterval: 0.5)
        guard case .running(let version, let currentPID) = supervisor.state else {
            XCTFail("运行中重新判定后应保持运行中，实际 \(supervisor.state)")
            return
        }
        XCTAssertEqual(version, "0.1.0")
        XCTAssertEqual(currentPID, pid)
    }
}

// 状态判断小工具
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
