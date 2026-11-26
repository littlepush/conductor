import Foundation




public struct SingleInstanceLock {

    private var fd: Int32 = -1

    public init() {}


    public var isHeld: Bool { fd >= 0 }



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


    public mutating func release() {
        guard fd >= 0 else { return }
        close(fd)
        fd = -1
    }
}
