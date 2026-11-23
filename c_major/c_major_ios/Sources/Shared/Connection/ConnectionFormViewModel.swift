import Foundation

/// Progress shown while the three-step connection test runs.
enum ConnectionTestStep: CaseIterable, Sendable {
    case health
    case credentials
    case websocket

    var label: String {
        switch self {
        case .health: return "Step 1 of 3: checking the server address…"
        case .credentials: return "Step 2 of 3: checking the credentials…"
        case .websocket: return "Step 3 of 3: checking the real-time channel…"
        }
    }
}

enum ConnectionTestProgress: Equatable, Sendable {
    case idle
    case running(ConnectionTestStep)
    case success
}

/// Drives the connection form: validates the input, runs the three-step
/// test, and — only after all steps pass — writes the record and the
/// credential through `ConnectionManager`. Failing runs keep every field
/// exactly as typed (design §3.1).
@MainActor
final class ConnectionFormViewModel: ObservableObject {
    @Published var fields = ConnectionFormFields()
    @Published var showSecret = false
    @Published var progress: ConnectionTestProgress = .idle
    /// The failure to display, or nil. Every field stays untouched.
    @Published var failureText: String?

    let mode: ConnectionFormMode
    private let manager: ConnectionManager
    private let tester: ConnectionTester
    /// The in-flight "test and save" flow, so it can be cancelled from the
    /// form or when the screen goes away (design §3: leaving a screen
    /// cancels the requests it no longer needs).
    private var runningTask: Task<Void, Never>?
    /// Called once after the record was saved successfully.
    var onSaved: () -> Void

    var isBusy: Bool {
        if case .running = progress { return true }
        return false
    }

    init(
        mode: ConnectionFormMode,
        manager: ConnectionManager,
        tester: ConnectionTester = .standard(),
        onSaved: @escaping () -> Void = {}
    ) {
        self.mode = mode
        self.manager = manager
        self.tester = tester
        self.onSaved = onSaved
        if case .edit(let existing) = mode {
            fields = ConnectionFormFields(
                name: existing.name,
                address: existing.baseURL,
                authKind: existing.authKind,
                // The stored credential is never echoed back into the form;
                // a blank secret field on edit means "keep the stored one".
                token: "",
                username: existing.username,
                password: ""
            )
        }
    }

    /// Whether the edit form should show the "keep stored credential" hint.
    var isEditingStoredCredential: Bool {
        guard case .edit(let existing) = mode else { return false }
        return existing.authKind.needsCredential
    }

    /// True when the typed address is http:// and the chosen authentication
    /// kind would send a credential over it. The design requires telling
    /// the user the transport is not encrypted in that case (design §4.2);
    /// the warning is informational and does not block saving, because
    /// podium servers on the local network legitimately run plain HTTP.
    var showsPlaintextTransportWarning: Bool {
        guard fields.authKind.needsCredential else { return false }
        guard let normalized = try? fields.normalizedBaseURL() else { return false }
        return normalized.hasPrefix("http://")
    }

    /// Starts the full "test and save" flow for the current field values as
    /// a cancellable task. The form button calls this; `cancel()` stops it.
    func startTestAndSave() {
        guard !isBusy else { return }
        runningTask = Task { await testAndSave() }
    }

    /// Cancels the running test. Every typed field stays untouched, no
    /// record or credential is written, and the cancellation is not shown
    /// as a failure — the form simply returns to idle. Cancelling a finished
    /// flow does nothing.
    func cancel() {
        guard let task = runningTask else { return }
        task.cancel()
        runningTask = nil
        if case .running = progress {
            progress = .idle
        }
    }

    /// Runs the full "test and save" flow for the current field values.
    /// A cancelled run keeps every field and never reaches the write step.
    /// Internal so tests can await the flow directly; screens use
    /// `startTestAndSave()` to get the cancellable task.
    func testAndSave() async {
        guard !isBusy else { return }
        failureText = nil

        // Input checks first, so obviously broken input never touches the
        // network. Address rules have their single implementation in
        // BaseURLNormalizer; the store re-applies them at its write entry.
        let normalizedBase: String
        do {
            normalizedBase = try fields.normalizedBaseURL()
        } catch {
            failureText = error.localizedDescription
            return
        }
        // On edit, a blank credential field means "keep the stored one" —
        // it is never echoed back into the form, so blankness is valid
        // input, and the test below must verify against the stored secret.
        let keepsStoredCredential: Bool
        if case .edit = mode, fields.authKind.needsCredential, (fields.secret ?? "").isEmpty {
            keepsStoredCredential = true
        } else {
            keepsStoredCredential = false
        }
        if !keepsStoredCredential, let problem = fields.credentialProblem() {
            failureText = problem
            return
        }

        let secretForTest: String?
        if keepsStoredCredential, case .edit(let existing) = mode {
            secretForTest = manager.credentials.read(for: existing.id)
        } else {
            secretForTest = fields.secret
        }
        let auth = PodiumCredential(
            authKind: fields.authKind,
            username: fields.authKind == .basic ? fields.username : nil,
            credential: secretForTest
        )
        guard let baseURL = URL(string: normalizedBase) else {
            failureText = PodiumAPIError.invalidAddress("The server address is not usable.").errorDescription
            return
        }

        do {
            // The three steps run strictly in order; the progress label
            // shows which one is in flight. Each step boundary re-checks
            // cancellation, so a cancel stops before the next request.
            progress = .running(.health)
            try Task.checkCancellation()
            try await tester.checkHealth(baseURL: baseURL)
            progress = .running(.credentials)
            try Task.checkCancellation()
            try await tester.checkCredentials(baseURL: baseURL, auth: auth)
            progress = .running(.websocket)
            try Task.checkCancellation()
            try await tester.checkWebSocket(baseURL: baseURL, auth: auth)
        } catch is CancellationError {
            progress = .idle
            return
        } catch let error as PodiumAPIError where error == .cancelled {
            // The request layer surfaced the transport cancellation (for
            // example the URLSession task being cancelled) — same handling
            // as a direct cancellation: quiet return to idle.
            progress = .idle
            return
        } catch {
            progress = .idle
            failureText = PodiumAPIError.map(error).errorDescription
            return
        }

        // All three steps passed: only now is anything written. A
        // cancellation that landed between the last step and this check
        // still prevents the write — a cancelled test never saves.
        guard !Task.isCancelled else {
            progress = .idle
            return
        }
        progress = .success
        let secret: String? = keepsStoredCredential ? nil : fields.secret
        do {
            switch mode {
            case .firstLaunch, .create:
                let record = ServerConnection(
                    id: UUID(),
                    kind: .direct,
                    name: fields.name,
                    baseURL: normalizedBase,
                    authKind: fields.authKind,
                    username: fields.authKind == .basic ? fields.username : "",
                    createdAt: Date()
                )
                try manager.addConnection(record, credential: secret)
            case .edit(let existing):
                // An edit keeps the connection id and creation time. The
                // kind stays what the record already has: the first version
                // never re-kinds a connection (design §6.1).
                let edited = ServerConnection(
                    id: existing.id,
                    kind: existing.kind,
                    name: fields.name,
                    baseURL: normalizedBase,
                    authKind: fields.authKind,
                    username: fields.authKind == .basic ? fields.username : "",
                    createdAt: existing.createdAt
                )
                try manager.updateConnection(edited, credential: secret)
            }
        } catch {
            progress = .idle
            failureText = error.localizedDescription
            return
        }
        onSaved()
    }
}
