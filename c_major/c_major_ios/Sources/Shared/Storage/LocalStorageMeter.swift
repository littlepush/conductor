import Foundation

/// Sizes of this device's local data, as the Storage page shows them
/// (design §6.2: the local usage numbers are computed from the local
/// stores of §6.1 — never from the server). Read-only helpers; the stores
/// themselves keep being the only writers of their files.
enum LocalStorageMeter {
    /// The byte size of one file, or 0 when it does not exist yet.
    static func fileSize(at url: URL) -> Int {
        let values = try? url.resourceValues(forKeys: [.fileSizeKey])
        return values?.fileSize ?? 0
    }

    /// The summed byte size of a directory tree, or 0 when it does not
    /// exist yet.
    static func directorySize(at url: URL) -> Int {
        guard let enumerator = FileManager.default.enumerator(
            at: url, includingPropertiesForKeys: [.fileSizeKey]
        ) else {
            return 0
        }
        var total = 0
        for case let fileURL as URL in enumerator {
            total += fileSize(at: fileURL)
        }
        return total
    }

    /// A human-readable size ("1.2 MB") with the file-count style.
    static func formatted(bytes: Int) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file)
    }
}
