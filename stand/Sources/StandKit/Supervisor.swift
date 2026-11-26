import Combine
import Foundation


public enum SupervisorState: Equatable {

    case stopped

    case starting

    case running(version: String?, pid: pid_t)

    case restartPending(attempt: Int, delay: TimeInterval)

    case observing(version: String)

    case error(String)
}


///










///

public final class Supervisor: ObservableObject {


    public var settingsProvider: () -> StandSettings


    public let podiumExecutable: URL?

    public let batonExecutable: URL?


    public let webrootDirectory: URL?

    public let dataDirectory: URL


    public var environmentResolver: () -> ShellEnv.Resolved

    public var prober: HealthProber

    public var uptimeClock: () -> TimeInterval


    public let healthPollInterval: TimeInterval

    public let startupGracePeriod: TimeInterval

    public let healthFailureThreshold: Int

    public let stopTimeout: TimeInterval


    @Published public private(set) var state: SupervisorState = .stopped


    private var internalState: SupervisorState = .stopped

    private let queue = DispatchQueue(label: "stand.supervisor")
    private var process: Process?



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





    public func start() {
        queue.async { self.attemptStart() }
    }


    public func stop(completion: (() -> Void)? = nil) {
        queue.async {
            self.stopLocked()
            completion?()
        }
    }


    public func restart() {
        queue.async {
            self.stopLocked()
            self.attemptStart()
        }
    }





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


    public var managedPID: pid_t? {
        queue.sync { process?.processIdentifier }
    }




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

            transition(to: .observing(version: version))
        case .foreign:
            transition(to: .error("port \(settings.port) already in use"))
        case .free:
            spawn(with: settings)
        }
    }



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


    private func spawn(with settings: StandSettings) {
        guard let podiumExecutable, let batonExecutable else {
            transition(to: .error("bundled podium / baton executables not found"))
            return
        }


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
        child.terminate()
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


        let settings = spawnedSettings ?? settingsProvider()
        switch prober.probe(settings.host, settings.port) {
        case .podium(let version):
            healthFailures = 0
            transition(to: .running(version: version, pid: child.processIdentifier))
        case .foreign, .free:
            healthFailures += 1

            let uptime = spawnUptime.map { uptimeClock() - $0 } ?? 0
            guard uptime > startupGracePeriod else { return }
            guard healthFailures >= healthFailureThreshold else { return }

            healthFailures = 0
            child.terminate()

            let pid = child.processIdentifier
            queue.asyncAfter(deadline: .now() + stopTimeout) { [weak self] in
                guard let self, let current = self.process,
                      current.processIdentifier == pid, current.isRunning else { return }
                kill(current.processIdentifier, SIGKILL)
            }
        }
    }




    private func transition(to newState: SupervisorState) {
        internalState = newState
        DispatchQueue.main.async {
            self.state = newState
        }
    }
}
