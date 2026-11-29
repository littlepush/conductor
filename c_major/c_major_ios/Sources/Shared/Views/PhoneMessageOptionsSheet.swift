import SwiftUI

/// System form for choosing the next message's execution options on iPhone.
struct PhoneMessageOptionsSheet: View {
    @ObservedObject var model: ComposerModel
    let onDone: () -> Void

    @Environment(\.skinPalette) private var palette

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Picker("Template", selection: Binding(
                        get: { model.draft.template },
                        set: { model.selectTemplate($0) }
                    )) {
                        Text("None").tag(String?.none)
                        ForEach(model.templates, id: \.name) { template in
                            Text(template.name).tag(Optional(template.name))
                        }
                    }

                    if model.draft.template == nil {
                        manualOptions
                    } else {
                        Toggle("Auto choose", isOn: Binding(
                            get: { model.draft.autoChooseEnabled },
                            set: { model.draft.autoChooseEnabled = $0 }
                        ))
                        templateValue("Provider", value: model.draft.provider)
                        templateValue("Agent", value: model.draft.agent)
                        templateValue("Thought", value: model.draft.thoughtLevel)
                        templateValue("Model", value: model.draft.model)
                    }
                } footer: {
                    Text(model.draft.template == nil
                         ? "A template can provide these values."
                         : "Clear the template to choose values.")
                }
            }
            .pickerStyle(.navigationLink)
            .navigationTitle("Message options")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(action: onDone) {
                        Image(systemName: "checkmark")
                    }
                    .accessibilityLabel("Confirm message options")
                }
            }
            .tint(palette.color(.accent))
        }
        .task {
            await model.loadPickersIfNeeded()
        }
    }

    private var manualOptions: some View {
        Group {
            Picker("Provider", selection: Binding(
                get: { model.draft.provider },
                set: { model.selectProvider($0) }
            )) {
                Text("None").tag(String?.none)
                ForEach(model.providers.filter(\.ok), id: \.provider) { provider in
                    Text(provider.provider).tag(Optional(provider.provider))
                }
            }

            Picker("Agent", selection: Binding(
                get: { model.draft.agent },
                set: { model.selectAgent($0) }
            )) {
                Text(model.selectorLabel(.agent, value: nil) ?? "Automatic")
                    .tag(String?.none)
                ForEach(model.selectedProvider?.primaryAgents ?? [], id: \.id) { agent in
                    Text(agent.name).tag(Optional(agent.id))
                }
            }
            .disabled(model.isSelectorDisabled(.agent))

            Picker("Thought", selection: Binding(
                get: { model.draft.thoughtLevel },
                set: { model.selectThoughtLevel($0) }
            )) {
                Text("Default").tag(String?.none)
                ForEach(model.selectedProvider?.thoughtLevels ?? [], id: \.value) { level in
                    Text(level.name).tag(Optional(level.value))
                }
            }
            .disabled(model.isSelectorDisabled(.thought))

            Picker("Model", selection: Binding(
                get: { model.draft.model },
                set: { model.selectModel($0) }
            )) {
                Text("Default").tag(String?.none)
                ForEach(model.selectedProvider?.models ?? [], id: \.id) { entry in
                    Text(entry.name).tag(Optional(entry.id))
                }
            }
            .disabled(model.isSelectorDisabled(.model))
        }
    }

    private func templateValue(_ title: String, value: String?) -> some View {
        LabeledContent(title) {
            Text(value ?? "Default")
                .foregroundStyle(.secondary)
        }
    }
}
