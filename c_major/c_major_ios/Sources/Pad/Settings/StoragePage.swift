import SwiftUI

/// The Storage section (web S3.5's local counterpart): this device's local
/// data with per-item clear actions and a full clear. Server data is never
/// touched — every row only deletes things stored on this device.
struct StoragePage: View {
    let services: AppServices
    @ObservedObject var preferences: PadPreferencesStore
    @ObservedObject var manager: ConnectionManager

    @State private var attachmentsSize: Int = 0
    @State private var failureText: String?
    @State private var confirmFullClear = false

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("STORAGE")
                .font(.system(size: 15, weight: .bold))
                .kerning(2)
            VStack(alignment: .leading, spacing: 0) {
                row(
                    title: "Drafts and unsent attachments",
                    detail: "\(services.draftStore.drafts.count) draft\(services.draftStore.drafts.count == 1 ? "" : "s"), \(byteText(attachmentsSize)) of attachment files"
                ) {
                    services.draftStore.clearAll()
                    refreshAttachmentSize()
                }
                Divider()
                row(
                    title: "Appearance and bar layout",
                    detail: "Per-server appearance choices and the bar collapse states on this device"
                ) {
                    for server in manager.servers {
                        try? preferences.removeAll(for: server.id)
                    }
                    try? preferences.setLeftBarCollapsed(false)
                    try? preferences.setRightBarCollapsed(false)
                }
                Divider()
                row(
                    title: "All local data",
                    detail: "Connection records, credentials, drafts, attachments and appearance states"
                ) {
                    confirmFullClear = true
                }
            }
            .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
            if let failureText {
                Label(failureText, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
            Text("Sessions, messages, templates and statistics live on the server and are never changed from this page.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .onAppear {
            refreshAttachmentSize()
        }
        .confirmationDialog(
            "Delete all local data?",
            isPresented: $confirmFullClear,
            titleVisibility: .visible
        ) {
            Button("Delete everything local", role: .destructive) {
                clearEverything()
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This removes every connection record and credential on this device. After it finishes the app returns to the first-launch connection form. Server data is untouched.")
        }
    }

    private func row(
        title: String,
        detail: String,
        onClear: @escaping () -> Void
    ) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.subheadline.weight(.medium))
                Text(detail)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Button("Clear", action: onClear)
                .buttonStyle(.bordered)
                .controlSize(.small)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
    }

    private func refreshAttachmentSize() {
        attachmentsSize = Self.directorySize(services.draftStore.attachmentsRootDirectory)
    }

    private func clearEverything() {
        services.draftStore.clearAll()
        for server in manager.servers {
            try? preferences.removeAll(for: server.id)
        }
        try? preferences.setLeftBarCollapsed(false)
        try? preferences.setRightBarCollapsed(false)
        for server in manager.servers {
            try? manager.deleteConnection(id: server.id)
        }
        refreshAttachmentSize()
    }

    private func byteText(_ size: Int) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(size), countStyle: .file)
    }

    private static func directorySize(_ url: URL) -> Int {
        guard let enumerator = FileManager.default.enumerator(
            at: url, includingPropertiesForKeys: [.fileSizeKey]
        ) else {
            return 0
        }
        var total = 0
        for case let fileURL as URL in enumerator {
            if let size = try? fileURL.resourceValues(forKeys: [.fileSizeKey]).fileSize {
                total += size
            }
        }
        return total
    }
}
