import Combine
import Foundation
import StandKit




///


final class StatusPoller {

    @Published private(set) var stats: StatsSnapshot?

    @Published private(set) var tasks: [ActiveTask] = []

    @Published private(set) var account: ConductorAccountSnapshot?


    var onWaitingHuman: (([ActiveTask]) -> Void)?

    let sessionsInterval: TimeInterval
    let statsInterval: TimeInterval

    private let client: PodiumClient
    private let settingsProvider: () -> StandSettings
    private let queue = DispatchQueue(label: "stand.status-poller")
    private var sessionsTimer: DispatchSourceTimer?
    private var statsTimer: DispatchSourceTimer?
    private var tracker = WaitingHumanTracker()

    private var latestTasks: [ActiveTask] = []

    init(
        client: PodiumClient = PodiumClient(),
        settingsProvider: @escaping () -> StandSettings,
        sessionsInterval: TimeInterval = 15,
        statsInterval: TimeInterval = 30
    ) {
        self.client = client
        self.settingsProvider = settingsProvider
        self.sessionsInterval = sessionsInterval
        self.statsInterval = statsInterval
    }

    deinit {
        stop()
    }


    func start() {
        queue.async { [weak self] in
            guard let self, self.sessionsTimer == nil else { return }
            let sessionsTimer = DispatchSource.makeTimerSource(queue: self.queue)
            sessionsTimer.schedule(deadline: .now() + 0.3, repeating: self.sessionsInterval)
            sessionsTimer.setEventHandler { [weak self] in self?.pollSessions() }
            sessionsTimer.resume()
            self.sessionsTimer = sessionsTimer

            let statsTimer = DispatchSource.makeTimerSource(queue: self.queue)
            statsTimer.schedule(deadline: .now() + 1.0, repeating: self.statsInterval)
            statsTimer.setEventHandler { [weak self] in
                self?.pollStats()
                self?.pollAccount()
            }
            statsTimer.resume()
            self.statsTimer = statsTimer
        }
    }


    func stop() {
        queue.async { [weak self] in
            self?.sessionsTimer?.cancel()
            self?.statsTimer?.cancel()
            self?.sessionsTimer = nil
            self?.statsTimer = nil
        }
    }


    func resetTracking() {
        queue.async { [weak self] in
            self?.tracker.reset()
        }
    }


    func pollAccountNow() {
        queue.async { [weak self] in
            self?.pollAccount()
        }
    }



    private func pollSessions() {
        let settings = settingsProvider()
        switch client.fetchSessions(host: settings.host, port: settings.port, settings: settings) {
        case .success(let items):


            let tasks = makeActiveTasks(items)
            let enriched = tasks.map { task -> ActiveTask in
                switch client.fetchTurnDetail(
                    host: settings.host,
                    port: settings.port,
                    settings: settings,
                    sessionID: task.sessionId,
                    turnID: task.turnId
                ) {
                case .success(let detail):
                    return task.withWaitingHuman(detail.waitKind != nil)
                case .failure:
                    return task
                }
            }
            latestTasks = enriched
            publishMain { [weak self] in
                self?.tasks = enriched
            }
        case .failure:
            break
        }
    }

    private func pollStats() {
        let settings = settingsProvider()
        switch client.fetchStats(host: settings.host, port: settings.port, settings: settings) {
        case .success(let snapshot):
            let risingEdge = tracker.update(waitingCount: snapshot.sessions.waiting)
            publishMain { [weak self] in
                self?.stats = snapshot
            }
            if risingEdge {
                let waiting = latestTasks.filter(\.waitingHuman)
                publishMain { [weak self] in
                    guard let self else { return }
                    self.onWaitingHuman?(waiting)
                }
            }
        case .failure:
            break
        }
    }

    private func pollAccount() {
        let settings = settingsProvider()
        switch client.fetchAccount(host: settings.host, port: settings.port, settings: settings) {
        case .success(let snapshot):
            publishMain { [weak self] in
                self?.account = snapshot
            }
        case .failure:



            publishMain { [weak self] in
                self?.account = nil
            }
        }
    }

    private func publishMain(_ work: @escaping () -> Void) {
        DispatchQueue.main.async(execute: work)
    }
}
