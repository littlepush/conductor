import SwiftUI

/// The Templates section (settings/06 of the 2026-11 boards): the server
/// template list — name, entry step and step count per row — plus the New
/// template action. Rows open the full-screen editor.
struct TemplatesPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var templates: [TemplateRecord] = []
    @State private var isLoading = false
    @State private var failureText: String?
    @State private var editingTemplate: TemplateRecord?
    @State private var creatingTemplate = false

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(alignment: .center) {
                GlassSectionHeader(title: "Server templates")
                Spacer()
                GlassPillButton(title: "New template", systemImage: "plus") {
                    creatingTemplate = true
                }
                .disabled(manager.activeServer == nil)
            }
            .padding(.top, 8)
            if let failureText {
                GlassErrorBanner(title: failureText)
            }
            if templates.isEmpty && isLoading {
                ProgressView().frame(maxWidth: .infinity, minHeight: 80)
            } else if templates.isEmpty {
                Text(manager.activeServer == nil
                        ? "Connect a server to manage templates."
                        : "No templates yet. New template creates one.")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            } else {
                rows
            }
            Spacer()
        }
        .task {
            await reload()
        }
        .sheet(item: $editingTemplate) { record in
            TemplateEditorView(manager: manager, record: record) {
                // The editor's close path: dismiss this sheet, then refresh
                // the table with the saved state.
                editingTemplate = nil
                Task { await reload() }
            }
        }
        .sheet(isPresented: $creatingTemplate) {
            TemplateEditorView(
                manager: manager,
                record: nil,
                newTemplateName: "template-\(Int(Date().timeIntervalSince1970) % 100_000)"
            ) {
                creatingTemplate = false
                Task { await reload() }
            }
        }
    }

    @Environment(\.skinPalette) private var palette

    private var rows: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(templates) { record in
                row(record)
                if record.id != templates.last?.id {
                    Rectangle()
                        .fill(palette.color(.borderSubtle))
                        .frame(height: 1)
                }
            }
        }
    }

    private func row(_ record: TemplateRecord) -> some View {
        Button {
            editingTemplate = record
        } label: {
            HStack(alignment: .center, spacing: 14) {
                Image(systemName: "doc.text")
                    .font(.system(size: 14))
                    .foregroundStyle(palette.color(.textSecondary))
                    .frame(width: 22)
                VStack(alignment: .leading, spacing: 3) {
                    Text(record.name)
                        .font(.system(size: 14.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(palette.color(.textPrimary))
                    Text(summary(record))
                        .font(.system(size: 12.5))
                        .foregroundStyle(palette.color(.textSecondary))
                        .lineLimit(1)
                }
                Spacer()
                Text("\(record.body.objectValue?["steps"]?.objectValue?.count ?? 0) steps")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
            }
            .padding(.vertical, 14)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Template \(record.name)")
    }

    /// "entry" — the entry step id reads from the carried body, no extra
    /// request (the list endpoint returns full bodies).
    private func summary(_ record: TemplateRecord) -> String {
        let entry = record.body.objectValue?["entry"]?.stringValue ?? "—"
        return "Entry: \(entry)"
    }

    private func reload() async {
        guard let server = manager.activeServer else { return }
        isLoading = true
        failureText = nil
        defer { isLoading = false }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        let repository = SettingsRepository(
            client: PodiumClient(baseURL: base, auth: credential, timeout: 15)
        )
        do {
            templates = try await repository.templates().items
        } catch {
            failureText = error.requestMessage
        }
    }
}
