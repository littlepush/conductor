import Combine
import Foundation

/// Directory suggestions saved after a successful session creation. The
/// newest entry appears first, and the same server and path are stored once.
@MainActor
final class RecentWorkdirStore: ObservableObject {
    struct Entry: Codable, Equatable, Identifiable, Sendable {
        let serverID: UUID
        let workdir: String
        let usedAt: Date

        var id: String { "\(serverID.uuidString)/\(workdir)" }
    }

    enum StoreError: LocalizedError {
        case persistenceFailed(String)

        var errorDescription: String? {
            switch self {
            case .persistenceFailed(let reason):
                return "Saving recent working directories on this device failed: \(reason)"
            }
        }
    }

    static let limit = 20

    @Published private(set) var entries: [Entry] = []

    private let fileURL: URL

    init(directory: URL? = nil) {
        let base = directory ?? Self.defaultDirectory()
        self.fileURL = base.appendingPathComponent("recent-workdirs.json")
        if let data = try? Data(contentsOf: fileURL),
           let stored = try? JSONDecoder().decode([Entry].self, from: data) {
            self.entries = Array(stored.prefix(Self.limit))
        }
    }

    private static func defaultDirectory() -> URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("CMajor", isDirectory: true)
    }

    func paths(for serverID: UUID) -> [String] {
        entries.filter { $0.serverID == serverID }.map(\.workdir)
    }

    /// Records a successfully used directory. A failed local write leaves
    /// the previous suggestions visible and never changes session creation.
    func record(serverID: UUID, workdir: String, usedAt: Date = Date()) {
        let normalized = workdir.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalized.isEmpty else { return }
        let remaining = entries.filter {
            !($0.serverID == serverID && $0.workdir == normalized)
        }
        let updated = Array(
            ([Entry(serverID: serverID, workdir: normalized, usedAt: usedAt)] + remaining)
                .prefix(Self.limit)
        )
        do {
            try persist(updated)
        } catch {
            return
        }
        entries = updated
    }

    func clear() throws {
        try persist([])
        entries = []
    }

    var fileLocation: URL { fileURL }

    private func persist(_ entries: [Entry]) throws {
        do {
            let directory = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let data = try JSONEncoder().encode(entries)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            throw StoreError.persistenceFailed(error.localizedDescription)
        }
    }
}
