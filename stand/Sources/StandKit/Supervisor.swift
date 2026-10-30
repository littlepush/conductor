import Combine
import Foundation

/// podium 子进程的托管状态
public enum SupervisorState: Equatable {
    /// 未托管（未启动、已停止，或端口上有外来进程等错误之后的静止状态）
    case stopped
    /// 正在启动（端口判定 / 解析环境 / 拉起子进程）
    case starting
    /// 托管运行中；版本号要等首次健康轮询应答后才有
    case running(version: String?, pid: pid_t)
    /// 崩溃后等待自动重启，附带第几次崩溃和等待时长
    case restartPending(attempt: Int, delay: TimeInterval)
    /// 端口上已有外部 podium 在跑：只观察状态，不做托管操作
    case observing(version: String)
    /// 无法托管，附带说明（例如端口被外来进程占用）
    case error(String)
}

/// podium 子进程托管：启动、停止、崩溃自动重启、健康轮询、端口身份判定、只观察模式。
///
/// 生命周期规则（设计文档 §4.6）：
/// - 拉起子进程前先探一次 /api/health 做端口身份判定：已有 podium → 只观察模式；
///   外来进程 → 错误状态，绝不干扰外来进程；端口空闲 → 正常拉起；
/// - 完整性守卫：内嵌 musical（Resources/musical）缺失时进错误状态
///   `app bundle incomplete (missing musical)`，不静默降级；
/// - web console 永远来自内嵌 musical：拉起时经 PODIUM_WEBROOT 显式注入绝对路径，
///   podium 推导 webroot 时显式配置优先级最高，数据目录残留的旧 share/web 被绕开；
/// - 运行中每 5 秒健康轮询，连续 3 次失败且子进程仍在 → 判定为卡死，按崩溃处理；
/// - 子进程意外退出 → 自动重启，等待间隔 1 → 2 → 5 → 10 秒逐次加长，稳定运行满 60 秒计数清零；
/// - 停止 = SIGTERM，最多等 10 秒，仍在则 SIGKILL。
///
/// 所有状态变化都发生在串行队列上；发布到界面的状态再跳到主线程，SwiftUI 只在主线程收更新。
public final class Supervisor: ObservableObject {

    /// 配置来源：每次启动重新读，保证用上最新保存的值
    public var settingsProvider: () -> StandSettings

    /// podium 的可执行文件（.app 内嵌产物）；为空表示产物缺失，启动时进错误状态
    public let podiumExecutable: URL?
    /// baton 的可执行文件（经 PODIUM_BATON_EXEC 注入，绝对路径）；为空表示产物缺失
    public let batonExecutable: URL?
    /// musical 静态资源目录（经 PODIUM_WEBROOT 显式注入，web console 永远来自这里）；
    /// 为空或缺 index.html 表示 app 打包不完整，启动时进错误状态，不静默降级
    public let webrootDirectory: URL?
    /// 数据目录（cwd；不存在时先创建，内容由 podium 自己初始化）
    public let dataDirectory: URL

    /// 环境解析实现，测试时注入假实现
    public var environmentResolver: () -> ShellEnv.Resolved
    /// 端口探测实现，测试时注入假实现
    public var prober: HealthProber
    /// 单调时钟，用于衡量子进程稳定运行时长
    public var uptimeClock: () -> TimeInterval

    /// 健康轮询周期
    public let healthPollInterval: TimeInterval
    /// 启动宽限期：子进程刚拉起时监听还没就绪，这段时健康检查失败不算数，避免误杀慢启动
    public let startupGracePeriod: TimeInterval
    /// 连续健康失败几次判定为卡死
    public let healthFailureThreshold: Int
    /// 停止时 SIGTERM 后等待的时长，超过直接 SIGKILL
    public let stopTimeout: TimeInterval

    /// 当前托管状态（只在主线程读；内部修改经 transition(to:)）
    @Published public private(set) var state: SupervisorState = .stopped
    /// 内部状态真值：所有内部判断读这里（只在串行队列上读写），
    /// 上面的 @Published 只是发给界面的镜像，避免后台线程触发 SwiftUI 刷新
    private var internalState: SupervisorState = .stopped

    private let queue = DispatchQueue(label: "stand.supervisor")
    private var process: Process?
    /// 拉起子进程时保存的配置快照。探活验证的是「我拉起的这个进程」，
    /// 必须打它当时监听的地址——配置已保存新地址但重启尚未执行期间
    /// （如用户停留在中断确认框），现读配置会把健康的旧进程误判为卡死。
    private var spawnedSettings: StandSettings?
    private var restartWorkItem: DispatchWorkItem?
    private var healthTimer: DispatchSourceTimer?
    private var healthFailures = 0
    private var spawnUptime: TimeInterval?
    private var stoppingIntentionally = false
    private var policy = RestartPolicy()

    public init(
        settingsProvider: @escaping () -> StandSettings,
        podiumExecutable: URL?,
        batonExecutable: URL?,
        webrootDirectory: URL?,
        dataDirectory: URL,
        environmentResolver: @escaping () -> ShellEnv.Resolved = { ShellEnv.resolve() },
        prober: HealthProber = HealthProber(),
        uptimeClock: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
        healthPollInterval: TimeInterval = 5,
        startupGracePeriod: TimeInterval = 15,
        healthFailureThreshold: Int = 3,
        stopTimeout: TimeInterval = 10,
        restartPolicy: RestartPolicy = RestartPolicy()
    ) {
        self.settingsProvider = settingsProvider
        self.podiumExecutable = podiumExecutable
        self.batonExecutable = batonExecutable
        self.webrootDirectory = webrootDirectory
        self.dataDirectory = dataDirectory
        self.environmentResolver = environmentResolver
        self.prober = prober
        self.uptimeClock = uptimeClock
        self.healthPollInterval = healthPollInterval
        self.startupGracePeriod = startupGracePeriod
        self.healthFailureThreshold = healthFailureThreshold
        self.stopTimeout = stopTimeout
        self.policy = restartPolicy
    }

    deinit {
        healthTimer?.cancel()
        restartWorkItem?.cancel()
    }

    // MARK: - 公开操作

    /// 启动托管：先做端口身份判定，端口空闲才拉起子进程。
    /// 已在运行 / 启动中 / 重启等待 / 只观察时不重复启动。
    public func start() {
        queue.async { self.attemptStart() }
    }

    /// 停止托管：SIGTERM → 最多等 10 秒 → SIGKILL。崩溃重启排队中的任务一并取消。
    public func stop(completion: (() -> Void)? = nil) {
        queue.async {
            self.stopLocked()
            completion?()
        }
    }

    /// 重启 = 停止 + 重新走一遍端口判定与登录环境解析
    public func restart() {
        queue.async {
            self.stopLocked()
            self.attemptStart()
        }
    }

    /// 只观察 / 错误状态下，配置变更后重新执行端口判定（§4.13）：
    /// 仍是外部 podium 则继续只观察；仍被占用则保持错误状态（提示更新为新端口）；
    /// 端口空闲则回到已停止，由用户手动「启动」——保存配置不等于启动服务。
    /// 其他状态（运行中 / 已停止 / 重启等待）由保存流程另行处理，这里不动。
    public func reassessAfterSettingsChange() {
        queue.async {
            switch self.internalState {
            case .observing, .error:
                self.reevaluatePort()
            default:
                break
            }
        }
    }

    /// 当前子进程号（运行中时才有）
    public var managedPID: pid_t? {
        queue.sync { process?.processIdentifier }
    }

    // MARK: - 内部状态机（全部在串行队列上执行）

    /// 从停止 / 错误 / 重启等待状态发起一次启动
    private func attemptStart() {
        switch internalState {
        case .stopped, .error, .restartPending:
            break
        default:
            return
        }
        transition(to: .starting)
        let settings = settingsProvider()
        guard settings.isValid else {
            transition(to: .error("invalid configuration: host is empty or port out of range 1-65535"))
            return
        }
        switch prober.probe(settings.host, settings.port) {
        case .podium(let version):
            // 端口上已是外部 podium：只观察，不重复启动
            transition(to: .observing(version: version))
        case .foreign:
            transition(to: .error("port \(settings.port) already in use"))
        case .free:
            spawn(with: settings)
        }
    }

    /// 重新探测一次端口并按结果落状态（只观察 / 错误 / 已停止，不拉起子进程）。
    /// 配置里的 host / port 是刚保存的新值，提示信息自然指向新端口。
    private func reevaluatePort() {
        let settings = settingsProvider()
        guard settings.isValid else {
            transition(to: .error("invalid configuration: host is empty or port out of range 1-65535"))
            return
        }
        switch prober.probe(settings.host, settings.port) {
        case .podium(let version):
            transition(to: .observing(version: version))
        case .foreign:
            transition(to: .error("port \(settings.port) already in use"))
        case .free:
            transition(to: .stopped)
        }
    }

    /// 解析登录环境并拉起子进程
    private func spawn(with settings: StandSettings) {
        guard let podiumExecutable, let batonExecutable else {
            transition(to: .error("bundled podium / baton executables not found"))
            return
        }
        // 完整性守卫：musical 是 web console 的唯一来源，缺失 = 打包事故，
        // 必须明确报错，绝不静默降级到数据目录里可能残留的旧 share/web
        guard let webrootDirectory,
              FileManager.default.fileExists(
                  atPath: webrootDirectory.appendingPathComponent("index.html").path
              ) else {
            transition(to: .error("app bundle incomplete (missing musical)"))
            return
        }
        let resolved = environmentResolver()
        let env = PodiumEnvironment.make(
            base: resolved.variables,
            settings: settings,
            batonExecutable: batonExecutable,
            webroot: webrootDirectory
        )
        try? FileManager.default.createDirectory(at: dataDirectory, withIntermediateDirectories: true)

        let child = Process()
        child.executableURL = podiumExecutable
        child.arguments = ["serve"]
        child.environment = env
        child.currentDirectoryURL = dataDirectory
        do {
            try child.run()
        } catch {
            transition(to: .error("failed to start podium: \(error.localizedDescription)"))
            return
        }

        process = child
        spawnedSettings = settings
        stoppingIntentionally = false
        healthFailures = 0
        spawnUptime = uptimeClock()
        child.terminationHandler = { [weak self] _ in
            guard let self else { return }
            self.queue.async { self.handleProcessExit() }
        }
        startHealthPolling()
        transition(to: .running(version: nil, pid: child.processIdentifier))
    }

    /// 子进程退出后的处理：主动停止 → 已停止；意外退出 → 按崩溃排队自动重启
    private func handleProcessExit() {
        stopHealthPolling()
        let exited = process
        process = nil
        spawnedSettings = nil
        if stoppingIntentionally {
            stoppingIntentionally = false
            transition(to: .stopped)
            return
        }
        guard exited != nil else { return }

        // 崩溃路径：按稳定运行时长决定计数是否清零，然后按策略排队重启
        let uptime = spawnUptime.map { uptimeClock() - $0 } ?? 0
        policy.noteProcessExit(uptime: uptime)
        let delay = policy.nextDelay()
        transition(to: .restartPending(attempt: policy.consecutiveCrashes, delay: delay))
        let item = DispatchWorkItem { [weak self] in
            guard let self else { return }
            self.restartWorkItem = nil
            self.attemptStart()
        }
        restartWorkItem = item
        queue.asyncAfter(deadline: .now() + delay, execute: item)
    }

    /// 停止的公共部分：取消排队中的自动重启，SIGTERM → 等 stopTimeout → SIGKILL
    private func stopLocked() {
        restartWorkItem?.cancel()
        restartWorkItem = nil
        policy.reset()

        guard let child = process else {
            healthTimer?.cancel()
            healthTimer = nil
            if stoppingIntentionally {
                stoppingIntentionally = false
            }
            transition(to: .stopped)
            return
        }
        stoppingIntentionally = true
        stopHealthPolling()
        child.terminate() // SIGTERM，podium 自己做优雅关停
        let deadline = Date().addingTimeInterval(stopTimeout)
        while child.isRunning && Date() < deadline {
            usleep(100_000)
        }
        if child.isRunning {
            kill(child.processIdentifier, SIGKILL) // SIGKILL
            while child.isRunning {
                usleep(50_000)
            }
        }
        process = nil
        spawnedSettings = nil
        transition(to: .stopped)
    }

    // MARK: - 健康轮询

    private func startHealthPolling() {
        stopHealthPolling()
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + healthPollInterval, repeating: healthPollInterval)
        timer.setEventHandler { [weak self] in
            self?.healthTick()
        }
        timer.resume()
        healthTimer = timer
    }

    private func stopHealthPolling() {
        healthTimer?.cancel()
        healthTimer = nil
        healthFailures = 0
    }

    private func healthTick() {
        guard let child = process, child.isRunning, case .running = internalState else { return }
        // 用拉起时的配置快照探活：探活的本义是验证「我拉起的这个进程」是否正常，
        // 它监听的是当时的地址；现读配置会打到新地址上，把健康的旧进程误判为卡死
        let settings = spawnedSettings ?? settingsProvider()
        switch prober.probe(settings.host, settings.port) {
        case .podium(let version):
            healthFailures = 0
            transition(to: .running(version: version, pid: child.processIdentifier))
        case .foreign, .free:
            healthFailures += 1
            // 启动宽限期内监听没就绪是正常现象，不算失败
            let uptime = spawnUptime.map { uptimeClock() - $0 } ?? 0
            guard uptime > startupGracePeriod else { return }
            guard healthFailures >= healthFailureThreshold else { return }
            // 进程还在但健康检查连续失败，判定为卡死，按崩溃处理
            healthFailures = 0
            child.terminate()
            // 卡死的进程可能连 SIGTERM 都不处理，给 10 秒后再补 SIGKILL
            let pid = child.processIdentifier
            queue.asyncAfter(deadline: .now() + stopTimeout) { [weak self] in
                guard let self, let current = self.process,
                      current.processIdentifier == pid, current.isRunning else { return }
                kill(current.processIdentifier, SIGKILL)
            }
        }
    }

    // MARK: - 状态发布

    /// 状态修改只允许走这里：内部状态立刻生效，发布到界面再跳到主线程
    private func transition(to newState: SupervisorState) {
        internalState = newState
        DispatchQueue.main.async {
            self.state = newState
        }
    }
}
