import SwiftUI

/// The Templates section (web S3.2): the template table — NAME / ENTRY ·
/// STEPS · RULES / UPDATED / ACTIONS — plus NEW TEMPLATE. Edit opens the
/// full-screen editor (web S3.3's canvas + inspector in native form).
struct TemplatesPage: View {
    @ObservedObject var manager: ConnectionManager

    @State private var templates: [TemplateRecord] = []
    @State private var isLoading = false
    @State private var failureText: String?
    @State private var editingTemplate: TemplateRecord?
    @State private var creatingTemplate = false
    @State private var deleteCandidate: TemplateRecord?
    @State private var deleteFailure: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                HStack(spacing: 6) {
                    Text("TEMPLATES")
                        .font(.system(size: 15, weight: .bold))
                        .kerning(2)
                    Text("· \(templates.count)")
                        .font(.system(size: 15))
                        .foregroundStyle(Color.accentColor)
                }
                Spacer()
                Button {
                    creatingTemplate = true
                } label: {
                    Label("NEW TEMPLATE", systemImage: "plus")
                        .font(.system(size: 10.5, weight: .semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
                .disabled(manager.activeServer == nil)
            }
            if let failureText {
                Label(failureText, systemImage: "exclamationmark.triangle")
                    .font(.footnote)
                    .foregroundStyle(.red)
            }
            if templates.isEmpty && isLoading {
                ProgressView().frame(maxWidth: .infinity, minHeight: 80)
            } else if templates.isEmpty {
                Text(manager.activeServer == nil
                        ? "Connect a server to manage templates."
                        : "No templates yet — NEW TEMPLATE to create one.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                table
            }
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
        .confirmationDialog(
            "Delete template “\(deleteCandidate?.name ?? "")”?",
            isPresented: Binding(
                get: { deleteCandidate != nil },
                set: { if !$0 { deleteCandidate = nil } }
            ),
            titleVisibility: .visible
        ) {
            Button("Delete", role: .destructive) {
                Task { await deleteConfirmed() }
            }
            Button("Cancel", role: .cancel) {
                deleteCandidate = nil
            }
        } message: {
            Text("Templates still referenced by other templates cannot be deleted; the server names the referencing steps.")
        }
    }

    private var table: some View {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 8) {
            GridRow {
                Text("NAME").sectionHead.frame(width: 200, alignment: .leading)
                Text("ENTRY · STEPS · RULES").sectionHead
                Text("UPDATED").sectionHead
                Text("ACTIONS").sectionHead
            }
            ForEach(templates) { record in
                GridRow {
                    Text(record.name)
                        .font(.subheadline.weight(.medium))
                        .frame(width: 200, alignment: .leading)
                        .lineLimit(1)
                    Text(summary(record))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                    Text(record.updatedAt.isEmpty ? "—" : String(record.updatedAt.prefix(16)).replacingOccurrences(of: "T", with: " "))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                    HStack(spacing: 10) {
                        Button {
                            editingTemplate = record
                        } label: {
                            Image(systemName: "pencil")
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel("Edit \(record.name)")
                        Button(role: .destructive) {
                            deleteCandidate = record
                        } label: {
                            Image(systemName: "trash")
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel("Delete \(record.name)")
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.secondary.opacity(0.05), in: RoundedRectangle(cornerRadius: 10))
    }

    /// "entry · n steps · m rules" — counts read straight from the body
    /// (the list rows carry the body, so no extra request is needed).
    private func summary(_ record: TemplateRecord) -> String {
        let entry = record.body.objectValue?["entry"]?.stringValue ?? "—"
        let stepsMap = record.body.objectValue?["steps"]?.objectValue ?? [:]
        let rules = stepsMap.values.reduce(0) { count, step in
            count + (step.objectValue?["routing"]?.arrayValue?.count ?? 0)
        }
        return "\(entry) · \(stepsMap.count) steps · \(rules) rules"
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

    private func deleteConfirmed() async {
        guard let record = deleteCandidate else { return }
        guard let server = manager.activeServer else { return }
        let base = URL(string: server.baseURL) ?? URL(string: "http://invalid.local")!
        let credential = manager.credential(for: server)
        let repository = SettingsRepository(
            client: PodiumClient(baseURL: base, auth: credential, timeout: 15)
        )
        do {
            try await repository.deleteTemplate(
                TemplateDeleteRequest(
                    name: record.name,
                    requestID: UUID().uuidString,
                    original: TemplateOriginal(body: record.body, canvas: record.canvas ?? .null)
                )
            )
            deleteFailure = nil
            await reload()
        } catch {
            deleteFailure = error.requestMessage
            failureText = error.requestMessage
        }
        deleteCandidate = nil
    }
}
