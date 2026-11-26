import Foundation



public struct RestartPolicy {

    public static let defaultIntervals: [TimeInterval] = [1, 2, 5, 10]


    public static let stableUptime: TimeInterval = 60


    public var intervals: [TimeInterval]


    public private(set) var consecutiveCrashes = 0

    public init(intervals: [TimeInterval] = RestartPolicy.defaultIntervals) {
        self.intervals = intervals
    }


    public mutating func nextDelay() -> TimeInterval {
        let index = min(consecutiveCrashes, max(intervals.count - 1, 0))
        consecutiveCrashes += 1
        return intervals[index]
    }


    public mutating func noteProcessExit(uptime: TimeInterval) {
        if uptime >= RestartPolicy.stableUptime {
            consecutiveCrashes = 0
        }
    }


    public mutating func reset() {
        consecutiveCrashes = 0
    }
}
