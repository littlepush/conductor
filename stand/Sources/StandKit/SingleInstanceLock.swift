import Foundation

/// 单实例文件锁（§4.10）：对数据目录下的 stand.lock 加 flock 排他锁。
/// 拿不到锁说明已有实例在运行，新实例提示后退出；
/// 锁由内核持有，进程退出（含崩溃、被强杀）时自动释放，不会留下残留状态。
public struct SingleInstanceLock {
    /// 持有的锁文件描述符；-1 表示未持有
    private var fd: Int32 = -1

    public init() {}

    /// 是否持有锁
    public var isHeld: Bool { fd >= 0 }

    /// 尝试加排他文件锁。返回 false 表示已有其他实例持有。
    /// 锁文件打不开时不阻断启动（宁可放行：数据目录故障会在配置读写处另行报错）。
    public mutating func acquire(at url: URL) -> Bool {
        release()
        try? FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(),
            withIntermediateDirectories: true
        )
        let descriptor = open(url.path, O_CREAT | O_WRONLY, 0o600)
        guard descriptor >= 0 else { return true }
        guard flock(descriptor, LOCK_EX | LOCK_NB) == 0 else {
            close(descriptor)
            return false
        }
        fd = descriptor
        return true
    }

    /// 释放锁（正常退出清理链里调用）
    public mutating func release() {
        guard fd >= 0 else { return }
        close(fd)
        fd = -1
    }
}
