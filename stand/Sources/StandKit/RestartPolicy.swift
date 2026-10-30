import Foundation

/// 崩溃重启的间隔策略：第 1 次崩溃等 1 秒，第 2 次等 2 秒，第 3 次等 5 秒，之后都是 10 秒；
/// 稳定运行满 60 秒后计数清零，下一次崩溃重新从 1 秒开始。
public struct RestartPolicy {
    /// 默认的逐次等待时长
    public static let defaultIntervals: [TimeInterval] = [1, 2, 5, 10]

    /// 稳定运行时长：超过这个时长才不算连续崩溃
    public static let stableUptime: TimeInterval = 60

    /// 逐次等待时长，测试时可以传入较短的间隔
    public var intervals: [TimeInterval]

    /// 已经连续崩溃的次数
    public private(set) var consecutiveCrashes = 0

    public init(intervals: [TimeInterval] = RestartPolicy.defaultIntervals) {
        self.intervals = intervals
    }

    /// 取下一次重启等待时长，并记一次崩溃
    public mutating func nextDelay() -> TimeInterval {
        let index = min(consecutiveCrashes, max(intervals.count - 1, 0))
        consecutiveCrashes += 1
        return intervals[index]
    }

    /// 进程退出时调用：存活超过稳定时长说明上次重启是成功的，计数清零
    public mutating func noteProcessExit(uptime: TimeInterval) {
        if uptime >= RestartPolicy.stableUptime {
            consecutiveCrashes = 0
        }
    }

    /// 手动停止等场景下直接清零
    public mutating func reset() {
        consecutiveCrashes = 0
    }
}
