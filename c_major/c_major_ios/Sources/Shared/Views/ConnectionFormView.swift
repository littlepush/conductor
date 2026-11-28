import SwiftUI
import UIKit

/// The direct-server connection form shared by iPhone and iPad. The phone
/// uses one scrolling column. A regular-width iPad first launch places the
/// brand introduction beside the form card from the Campus board.
struct ConnectionFormView: View {
    @StateObject private var model: ConnectionFormViewModel
    private let conductor: ConductorAccountStore?
    private let onFirstLaunchBack: (() -> Void)?
    @State private var showingConductor = false

    @Environment(\.skinPalette) private var palette

    init(
        mode: ConnectionFormMode,
        manager: ConnectionManager,
        conductor: ConductorAccountStore? = nil,
        onFirstLaunchBack: (() -> Void)? = nil,
        onSaved: @escaping () -> Void = {}
    ) {
        _model = StateObject(wrappedValue: ConnectionFormViewModel(
            mode: mode,
            manager: manager,
            onSaved: onSaved
        ))
        self.conductor = conductor
        self.onFirstLaunchBack = onFirstLaunchBack
    }

    private var title: String {
        switch model.mode {
        case .firstLaunch: "Connect to a server"
        case .create: "Add server"
        case .edit: "Edit server"
        }
    }

    var body: some View {
        GeometryReader { proxy in
            Group {
                if usesSplitFirstLaunch(width: proxy.size.width) {
                    splitFirstLaunch
                } else {
                    singleColumn
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(palette.color(.contentBackground).ignoresSafeArea())
        }
        .navigationTitle("")
        .navigationBarTitleDisplayModeOnPhone(.inline)
        .toolbarBackground(palette.color(.contentBackground), for: .navigationBar)
        .toolbarBackground(isPhoneFirstLaunch ? .hidden : .visible, for: .navigationBar)
        .campusNavigationBarHidden(model.mode == .firstLaunch)
        .onDisappear {
            model.cancel()
        }
        .navigationDestination(isPresented: $showingConductor) {
            if let conductor {
                ConductorFlowView(
                    account: conductor,
                    manager: model.manager,
                    suggestedServerBaseURL: model.fields.address
                )
            }
        }
    }

    private func usesSplitFirstLaunch(width: CGFloat) -> Bool {
        model.mode == .firstLaunch
            && UIDevice.current.userInterfaceIdiom == .pad
            && width >= PadFirstConnectionMetrics.splitLayoutMinimumWidth
    }

    private var singleColumn: some View {
        ZStack(alignment: .topLeading) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if isPhoneFirstLaunch {
                        Color.clear.frame(height: 133)
                    } else {
                        Text(title)
                            .campusTextStyle(.sessionTitle)
                            .foregroundStyle(palette.color(.primaryText))
                            .padding(.bottom, 28)
                    }

                    if model.mode == .firstLaunch {
                        ConductorIdentity(markSize: 44, labelSize: 22, spacing: 12)
                            .padding(.bottom, isPhoneFirstLaunch ? 42 : 48)
                    }

                    formFields
                    testSection(showsHeading: true)
                    supplementalActions
                }
                .frame(maxWidth: 540, alignment: .leading)
                .padding(.top, singleColumnTopInset)
                .padding(.horizontal, CampusLayoutMetrics.phoneFormInset)
                .padding(.bottom, 112)
                .frame(maxWidth: .infinity)
            }
            .scrollIndicators(.hidden)

            if isPhoneFirstLaunch {
                CampusPhonePageHeader(title: title) {
                    onFirstLaunchBack?()
                }
            }
        }
        .ignoresSafeArea(.container, edges: isPhoneFirstLaunch ? .top : [])
        .safeAreaInset(edge: .bottom) {
            bottomActions(showsPrimaryIcon: true)
                .padding(.horizontal, CampusLayoutMetrics.phoneFormInset)
                .padding(.top, 14)
                .padding(.bottom, 6)
                .background(palette.color(.contentBackground))
        }
    }

    private var isPhoneFirstLaunch: Bool {
        model.mode == .firstLaunch && UIDevice.current.userInterfaceIdiom == .phone
    }

    private var singleColumnTopInset: CGFloat {
        guard model.mode == .firstLaunch else { return 0 }
        if UIDevice.current.userInterfaceIdiom == .pad {
            return PadFirstConnectionMetrics.compactWindowTopInset
        }
        return 0
    }

    private var splitFirstLaunch: some View {
        HStack(spacing: PadFirstConnectionMetrics.splitColumnGap) {
            VStack(alignment: .leading, spacing: 30) {
                ConductorMark(size: PadFirstConnectionMetrics.splitMarkSize)
                    .frame(
                        width: PadFirstConnectionMetrics.splitMarkFrameSize,
                        height: PadFirstConnectionMetrics.splitMarkFrameSize
                    )
                    .padding(.leading, PadFirstConnectionMetrics.splitMarkLeadingInset)
                    .offset(y: PadFirstConnectionMetrics.splitMarkVerticalOffset)
                Text("Conductor")
                    .font(NativeFont.body(31, weight: .semibold))
                    .foregroundStyle(palette.color(.primaryText))
                    .padding(.leading, PadFirstConnectionMetrics.splitBrandTextLeadingInset)
                    .offset(y: PadFirstConnectionMetrics.splitBrandTitleVerticalOffset)
                Text("Connect to the server that hosts your sessions.")
                    .campusTextStyle(.body)
                    .foregroundStyle(palette.color(.secondaryText))
                    .padding(.leading, PadFirstConnectionMetrics.splitBrandTextLeadingInset)
                    .offset(y: PadFirstConnectionMetrics.splitBrandDescriptionVerticalOffset)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .offset(y: PadFirstConnectionMetrics.splitBrandVerticalOffset)

            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text(title)
                        .campusTextStyle(.sessionTitle)
                        .foregroundStyle(palette.color(.primaryText))
                        .padding(.bottom, 38)
                    formFields
                        .padding(.top, 10)
                    testSection(showsHeading: false)
                    supplementalActions
                    bottomActions(showsPrimaryIcon: false)
                        .padding(.top, 65)
                }
                .padding(.horizontal, 28)
                .padding(.top, 35)
                .padding(.bottom, 28)
            }
            .scrollIndicators(.hidden)
            .frame(width: PadFirstConnectionMetrics.splitFormWidth)
            .frame(maxHeight: 604)
            .background(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(palette.color(.controlBackground))
            )
            .offset(
                x: PadFirstConnectionMetrics.splitFormHorizontalOffset,
                y: PadFirstConnectionMetrics.splitFormVerticalOffset
            )
        }
        .padding(.horizontal, PadFirstConnectionMetrics.splitHorizontalInset)
        .padding(.vertical, 36)
    }

    private var formFields: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: connectionFieldPairSpacing) {
                CampusTextField(
                    title: "Server name",
                    text: $model.fields.name,
                    prompt: "Studio",
                    textContentType: .organizationName
                )

                CampusTextField(
                    title: "Server address",
                    monospaced: true,
                    text: $model.fields.address,
                    prompt: "https://studio.example",
                    keyboardType: .URL,
                    autocorrectionType: .no,
                    autocapitalizationType: UITextAutocapitalizationType.none,
                    textContentType: .URL
                )
            }

            VStack(alignment: .leading, spacing: authenticationControlSpacing) {
                CampusSectionHeader(title: "Authentication")
                CampusSegmentedControl(
                    options: AuthKind.directChoices,
                    title: authTitle,
                    selection: $model.fields.authKind
                )
            }
            .padding(.top, connectionSectionSpacing)

            if model.fields.authKind.needsCredential {
                credentialFields
                    .padding(.top, connectionSectionSpacing)
            }

            if model.isEditingStoredCredential {
                Text("Leave the credential blank to keep the stored one.")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .padding(.top, credentialHintSpacing)
            } else if model.fields.authKind.needsCredential {
                Text("Credentials are stored in the device Keychain.")
                    .campusTextStyle(.caption)
                    .foregroundStyle(palette.color(.secondaryText))
                    .padding(.top, credentialHintSpacing)
            }

            if model.showsPlaintextTransportWarning {
                Label(
                    "This address uses HTTP. Use HTTPS if the server supports it.",
                    systemImage: "lock.open"
                )
                .campusTextStyle(.caption)
                .foregroundStyle(palette.color(.waiting))
                .padding(.top, connectionSectionSpacing)
            }
        }
    }

    private var connectionFieldPairSpacing: CGFloat {
        UIDevice.current.userInterfaceIdiom == .pad ? 19 : 6
    }

    private var connectionSectionSpacing: CGFloat {
        UIDevice.current.userInterfaceIdiom == .pad ? 18 : 19
    }

    private var authenticationControlSpacing: CGFloat {
        UIDevice.current.userInterfaceIdiom == .pad ? 8 : 1
    }

    private var credentialHintSpacing: CGFloat {
        UIDevice.current.userInterfaceIdiom == .pad ? 10 : 6
    }

    @ViewBuilder
    private var credentialFields: some View {
        switch model.fields.authKind {
        case .none:
            EmptyView()
        case .token, .accountToken:
            secretField(title: "API token", text: $model.fields.token, contentType: nil)
        case .basic:
            CampusTextField(
                title: "Username",
                text: $model.fields.username,
                prompt: "Username",
                autocorrectionType: .no,
                autocapitalizationType: UITextAutocapitalizationType.none,
                textContentType: .username
            )
            secretField(title: "Password", text: $model.fields.password, contentType: .password)
        }
    }

    @ViewBuilder
    private func secretField(
        title: String,
        text: Binding<String>,
        contentType: UITextContentType?
    ) -> some View {
        CampusTextField(
            title: title,
            monospaced: title == "API token",
            text: text,
            prompt: title,
            autocorrectionType: .no,
            autocapitalizationType: UITextAutocapitalizationType.none,
            textContentType: contentType,
            isSecure: true
        )
    }

    @ViewBuilder
    private func testSection(showsHeading: Bool) -> some View {
        if showsTestSection {
            VStack(alignment: .leading, spacing: 16) {
                if showsHeading {
                    CampusSectionHeader(title: "Connection test")
                }
                VStack(spacing: 14) {
                    testRow(.health, label: "Server health", successText: "Connected")
                    testRow(.credentials, label: "Opened sessions", successText: "Accessible")
                    testRow(.websocket, label: "WebSocket subscription", successText: "Ready")
                }

                if let failureText = model.failureText {
                    Text(failureText)
                        .campusTextStyle(.caption)
                        .foregroundStyle(palette.color(.failure))
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.top, UIDevice.current.userInterfaceIdiom == .pad ? 43 : 16)
        } else if let failureText = model.failureText {
            CampusErrorBanner(title: failureText)
                .padding(.top, 24)
        }
    }

    private var showsTestSection: Bool {
        model.isBusy || model.failedStep != nil || model.progress == .success
    }

    private func testRow(
        _ step: ConnectionTestStep,
        label: String,
        successText: String
    ) -> some View {
        let state = testState(for: step)
        return HStack(spacing: 10) {
            Image(systemName: state.symbol)
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(state.color(palette))
                .frame(width: 17)
            Text(label)
                .campusTextStyle(.body)
                .foregroundStyle(palette.color(.primaryText))
            Spacer(minLength: 10)
            Text(state.trailingText(successText: successText))
                .campusTextStyle(.caption)
                .foregroundStyle(state.color(palette))
        }
        .accessibilityElement(children: .combine)
    }

    private func testState(for step: ConnectionTestStep) -> ConnectionCheckState {
        if model.progress == .success {
            return .passed
        }
        if let failed = model.failedStep {
            if step == failed { return .failed }
            return step.order < failed.order ? .passed : .pending
        }
        if case .running(let active) = model.progress {
            if step == active { return .running }
            return step.order < active.order ? .passed : .pending
        }
        return .pending
    }

    @ViewBuilder
    private var supplementalActions: some View {
        if model.mode == .firstLaunch,
           conductor != nil,
           model.progress != .success {
            Button {
                showingConductor = true
            } label: {
                Text("Use a Conductor account")
                    .campusTextStyle(.control)
                    .foregroundStyle(palette.color(.activeText))
                    .frame(minHeight: 44)
            }
            .buttonStyle(.plain)
            .frame(maxWidth: .infinity)
            .padding(.top, 20)
        }
    }

    private func bottomActions(showsPrimaryIcon: Bool) -> some View {
        CampusWrappingActionGroup(verticalSpacing: 4) {
            CampusButton(
                title: model.failureText == nil ? "Test and save" : "Test again",
                systemImage: showsPrimaryIcon && model.failureText != nil
                    ? "arrow.clockwise" : nil,
                symbol: showsPrimaryIcon && model.failureText == nil ? .save : nil,
                symbolSize: showsPrimaryIcon ? 20 : 15,
                style: .primary,
                surfaceShape: isPhoneFirstLaunch ? .capsule : .roundedRectangle,
                isLoading: model.isBusy
            ) {
                model.startTestAndSave()
            }
            .disabled(model.flowInFlight)

            if model.isBusy {
                CampusButton(title: "Cancel", systemImage: "xmark", style: .quiet) {
                    model.cancel()
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func authTitle(_ kind: AuthKind) -> String {
        switch kind {
        case .none: "None"
        case .token: "API token"
        case .basic: "Basic"
        case .accountToken: "Account token"
        }
    }
}

private enum ConnectionCheckState {
    case pending
    case running
    case passed
    case failed

    var symbol: String {
        switch self {
        case .pending: "clock"
        case .running: "ellipsis"
        case .passed: "checkmark"
        case .failed: "xmark"
        }
    }

    func trailingText(successText: String) -> String {
        switch self {
        case .pending: "Pending"
        case .running: "Checking"
        case .passed: successText
        case .failed: "Failed"
        }
    }

    func color(_ palette: SkinPalette) -> Color {
        switch self {
        case .pending, .running: palette.color(.metadataText)
        case .passed: palette.color(.success)
        case .failed: palette.color(.failure)
        }
    }
}

private extension ConnectionTestStep {
    var order: Int {
        switch self {
        case .health: 0
        case .credentials: 1
        case .websocket: 2
        }
    }
}

extension View {
    /// Inline titles keep the form compact on iPhone; iPad ignores this.
    @ViewBuilder
    func navigationBarTitleDisplayModeOnPhone(_ mode: NavigationBarItem.TitleDisplayMode) -> some View {
        if UIDevice.current.userInterfaceIdiom == .phone {
            navigationBarTitleDisplayMode(mode)
        } else {
            self
        }
    }

}
