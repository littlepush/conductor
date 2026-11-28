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
                GlassPillButton(
                    title: "New template",
                    systemImage: nil,
                    style: .primary
                ) {
                    creatingTemplate = true
                }
                .frame(minWidth: 165)
                .fixedSize(horizontal: true, vertical: true)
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
                newTemplateName: "Untitled template"
            ) {
                creatingTemplate = false
                Task { await reload() }
            }
        }
    }

    @Environment(\.skinPalette) private var palette

    private var rows: some View {
        VStack(alignment: .leading, spacing: 20) {
            ForEach(templates) { record in
                row(record)
            }
        }
    }

    private func row(_ record: TemplateRecord) -> some View {
        Button {
            editingTemplate = record
        } label: {
            HStack(alignment: .center, spacing: 14) {
                DesignIcon("DesignSymbolDocText", size: 14)
                    .foregroundStyle(palette.color(.textSecondary))
                    .frame(width: 22)
                Text(record.name)
                    .font(.system(size: 14.5, weight: .semibold, design: .monospaced))
                    .foregroundStyle(palette.color(.textPrimary))
                    .fixedSize(horizontal: false, vertical: true)
                    .layoutPriority(1)
                Spacer(minLength: 12)
                Text("\(record.body.objectValue?["steps"]?.objectValue?.count ?? 0) steps")
                    .font(.system(size: 13))
                    .foregroundStyle(palette.color(.textSecondary))
                    .fixedSize(horizontal: true, vertical: false)
            }
            .padding(.vertical, 14)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Template \(record.name)")
    }

    private func reload() async {
        if SettingsVisualFixture.isEnabled {
            templates = [Self.visualFixtureTemplate]
            failureText = nil
            return
        }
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

    private static var visualFixtureTemplate: TemplateRecord {
        let reviewDestination = SettingsVisualFixture.usesInvalidTemplateDestination
            ? "deploy"
            : "archer"
        let body: JSONValue = .object([
            "name": .string("dev-pipeline"),
            "entry": .string("archer"),
            "on_abnormal_exit": .string("resume"),
            "max_parallel": .number(3),
            "inputs": .array([.string("task")]),
            "final_response": .object(["artifact": .string("review_verdict")]),
            "steps": .object([
                "archer": .object([
                    "type": .string("agent"),
                    "provider": .string("opencode"),
                    "agent": .string("archer"),
                    "config": .string("Prepare the migration plan."),
                    "routing": .array([.object([
                        "when": .bool(true),
                        "to": .string("clara_review"),
                    ])]),
                ]),
                "archer__formatter": .object([
                    "type": .string("agent"),
                    "provider": .string("opencode"),
                    "config": .string("Format the plan result."),
                ]),
                "clara_review": .object([
                    "type": .string("agent"),
                    "provider": .string("opencode"),
                    "agent": .string("clara"),
                    "thought_level": .string("high"),
                    "workdir": .string("~/projects/conductor"),
                    "timeout_seconds": .number(600),
                    "on_human_request": .string("pause"),
                    "config": .string("Review the migration and rollback plan."),
                    "extra_inputs": .array([.string("plan")]),
                    "extra_input_titles": .object(["plan": .string("Read before the review begins")]),
                    "step_response": .object(["consume": .string("once")]),
                    "outputs": .array([.object([
                        "name": .string("review_verdict"),
                        "description": .string("Declared review result"),
                    ])]),
                    "routing": .array([.object([
                        "when": .array([.object([
                            "output": .string("review_verdict"),
                            "op": .string("match"),
                            "value": .string("revise"),
                        ])]),
                        "to": .string(reviewDestination),
                    ])]),
                    "conversation": .string("reuse"),
                    "join": .string("all"),
                    "mode": .string("serial"),
                    "format_retries": .number(1),
                ]),
                "sub_template": .object([
                    "type": .string("sub_template"),
                    "template": .string("migration-check"),
                    "inputs": .object(["migration_request": .string("task")]),
                ]),
            ]),
        ])
        return TemplateRecord(
            name: "dev-pipeline",
            body: body,
            createdAt: "2026-11-01T10:00:00Z",
            updatedAt: "2026-11-01T10:00:00Z",
            warnings: [],
            canvas: nil
        )
    }
}
