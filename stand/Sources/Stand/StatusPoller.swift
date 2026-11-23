import Combine
import Foundation
import StandKit

/// 统计与在途任务的轮询器（设计方案 §4.2）：
/// - /api/sessions?limit=1000 每 15 秒（等待人工通知取在途任务明细）
/// - /api/stats 每 30 秒（菜单统计行 + 等待人工输入的上升沿检测）
///
/// 全部跑在串行后台队列上，结果再跳主线程发布。podium 不在线时错误静默丢弃
/// （状态行已经说明原因）；取不到统计时菜单统计行显示「—」。
final class StatusPoller {
    /// 最新的统计摘要（nil = 还没取到或取数失败，如只观察模式凭证不匹配返回 401）
    @Published private(set) var stats: StatsSnapshot?
    /// 最新的在途任务列表
    @Published private(set) var tasks: [ActiveTask] = []
    /// 最新的 conductor 账号状态（nil = 还没取到；菜单状态行与设置窗口远程区块消费这里）
    @Published private(set) var account: ConductorAccountSnapshot?

    /// 等待人工输入出现上升沿（0 → 大于 0）时的回调，参数为当前等待中的任务
    var onWaitingHuman: (([ActiveTask]) -> Void)?

    let sessionsInterval: TimeInterval
    let statsInterval: TimeInterval

    private let client: PodiumClient
    private let settingsProvider: () -> StandSettings
    private let queue = DispatchQueue(label: "stand.status-poller")
    private var sessionsTimer: DispatchSourceTimer?
    private var statsTimer: DispatchSourceTimer?
    private var tracker = WaitingHumanTracker()
    /// 后台队列上的任务列表副本：pollStats 与 pollSessions 同队列读写，不用 sync 自己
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

    /// 开始后台轮询（重复调用安全）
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

    /// 停止轮询
    func stop() {
        queue.async { [weak self] in
            self?.sessionsTimer?.cancel()
            self?.statsTimer?.cancel()
            self?.sessionsTimer = nil
            self?.statsTimer = nil
        }
    }

    /// podium 重启后清空等待计数，重新计上升沿
    func resetTracking() {
        queue.async { [weak self] in
            self?.tracker.reset()
        }
    }

    /// 立即取一次账号状态（打开设置窗口时调用，远程区块不等下一个轮询周期）
    func pollAccountNow() {
        queue.async { [weak self] in
            self?.pollAccount()
        }
    }

    // MARK: - 取数（都在串行队列上）

    private func pollSessions() {
        let settings = settingsProvider()
        switch client.fetchSessions(host: settings.host, port: settings.port, settings: settings) {
        case .success(let items):
            // 列表快照不含 wait_kind（podium 零改动，详情接口才带 §4.2f）：
            // 逐条在途 turn 查详情补全等待人工标记；失败保留列表值不阻断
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
            break // 离线 / 形态不符 / 401：保留旧数据，状态行已经说明原因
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
            break // 离线 / 形态不符 / 401：保留旧数据，统计行显示「—」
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
            // 离线 / 401 / 形态不符：清掉旧快照。连接状态必须反映当前事实，
            // podium 已停止时菜单不得继续显示上一次的 Connected；
            // 账号行回到 Not signed in，等下一个轮询周期恢复。
            publishMain { [weak self] in
                self?.account = nil
            }
        }
    }

    private func publishMain(_ work: @escaping () -> Void) {
        DispatchQueue.main.async(execute: work)
    }
}
