import Combine
import Foundation
import StandKit

/// 统计与在途任务的轮询器（设计方案 §4.2）：
/// - /api/sessions?limit=1000 每 15 秒（在途任务列表）
/// - /api/stats 每 30 秒（统计摘要 + 等待人工输入的上升沿检测）
///
/// 全部跑在串行后台队列上，结果再跳主线程发布；面板打开时的立即刷新
/// 走 refreshNow()。podium 不在线时错误静默丢弃（状态行已经说明原因），
/// 只有 401 会上报——只观察模式下凭证不匹配要降级展示（§4.7）。
final class StatusPoller {
    /// 最新的统计摘要（nil = 还没取到或取数失败）
    @Published private(set) var stats: StatsSnapshot?
    /// 最新的在途任务列表
    @Published private(set) var tasks: [ActiveTask] = []
    /// 统计 / 会话接口返回 401（凭证缺失或不匹配）
    @Published private(set) var apiUnauthorized = false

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
            statsTimer.setEventHandler { [weak self] in self?.pollStats() }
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

    /// 面板打开时的立即刷新：两个接口各拉一次（已在轮询中则只是提前一拍）
    func refreshNow() {
        queue.async { [weak self] in
            self?.pollSessions()
            self?.pollStats()
        }
    }

    /// podium 重启后清空等待计数与 401 标记，重新计上升沿
    func resetTracking() {
        queue.async { [weak self] in
            self?.tracker.reset()
        }
        publishMain { [weak self] in
            self?.apiUnauthorized = false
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
            var unauthorized = false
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
                case .failure(.unauthorized):
                    unauthorized = true
                    return task
                case .failure:
                    return task
                }
            }
            latestTasks = enriched
            publishMain { [weak self] in
                guard let self else { return }
                self.tasks = enriched
                self.apiUnauthorized = unauthorized
            }
        case .failure(.unauthorized):
            publishMain { [weak self] in self?.apiUnauthorized = true }
        case .failure:
            break // 离线 / 形态不符：保留旧数据，状态行已经说明原因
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
        case .failure(.unauthorized):
            // 401 标记由 sessions 轮询统一维护（它做详情补全，知道确切结果）
            break
        case .failure:
            break
        }
    }

    private func publishMain(_ work: @escaping () -> Void) {
        DispatchQueue.main.async(execute: work)
    }
}
