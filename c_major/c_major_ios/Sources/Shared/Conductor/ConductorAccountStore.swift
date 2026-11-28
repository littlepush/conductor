import Foundation

/// The signed-in conductor account: identity, server address and the
/// account token's expiry. The token itself never lives here — it stays in
/// the Keychain under `ConductorAccountStore.tokenKey` (design §5/§6: only
/// the token goes into the Keychain, and the plain account record carries
/// nothing secret).
struct ConductorAccount: Codable, Equatable, Sendable {
    let userID: String
    let email: String
    /// The conductor origin the account was signed in against
    /// (`scheme://host[:port]`, no path).
    let serverBaseURL: String
    /// When the account token stops working (issued for 30 days).
    let tokenExpiresAt: Date
}

/// The device-wide conductor account state (design §6, §8): sign in with
/// email and password to exchange for an app token (Keychain only), fetch
/// the account's service list, sign out. One account at a time; signing in
/// again replaces the previous one. Remote service records created from
/// this account live in the `ConnectionStore` and are removed on sign-out
/// (the account view drives that through `ConnectionManager`).
///
/// This store is the single write entry for the account record and token:
/// `signIn` validates and persists both, every other path only reads what
/// was saved.
@MainActor
final class ConductorAccountStore: ObservableObject {
    /// Fixed Keychain account key for the conductor token (the connection
    /// credentials use their record UUIDs in the same Keychain service).
    static let tokenKey = "conductor-account"

    enum ConductorAccountError: LocalizedError, Equatable {
        /// The conductor server rejected the sign-in (401).
        case invalidCredentials
        /// The stored account data on this device is unusable.
        case corruptStore(String)

        var errorDescription: String? {
            switch self {
            case .invalidCredentials:
                return "Email or password is incorrect."
            case .corruptStore(let reason):
                return "The saved conductor account on this device could not be read: \(reason)"
            }
        }
    }

    @Published private(set) var account: ConductorAccount?
    /// The last service list fetched for the account. Kept on failures
    /// (including an expired token) so the services page can show the rows
    /// while the banner explains the sign-in need.
    @Published private(set) var services: [ConductorService] = []
    /// Set when the conductor answered 401 for this account's token.
    @Published private(set) var sessionExpired = false
    /// The failure of the last service fetch, shown on the services page.
    @Published private(set) var loadError: String?

    private let credentials: CredentialStore
    /// Injectable so tests can route requests through a mock protocol.
    private let session: URLSession
    private let fileURL: URL

    /// - Parameter directory: Where the account file lives. Defaults to
    ///   the same `Application Support/CMajor` directory the connection
    ///   store uses; tests pass a scratch directory.
    init(
        directory: URL? = nil,
        credentials: CredentialStore = CredentialStore(),
        session: URLSession = .shared
    ) {
        self.credentials = credentials
        self.session = session
        let base = directory ?? Self.defaultDirectory()
        self.fileURL = base.appendingPathComponent("conductor-account.json")
        if directory == nil, SettingsVisualFixture.usesConductorSignInData {
            self.account = nil
            return
        }
        if directory == nil, SettingsVisualFixture.usesConductorAccountData {
            self.account = ConductorAccount(
                userID: "campus-user",
                email: "ada@example.com",
                serverBaseURL: "https://conductor.example",
                tokenExpiresAt: Date(timeIntervalSince1970: 1_797_998_400)
            )
            if SettingsVisualFixture.usesConductorAccountNightData
                || SettingsVisualFixture.usesConductorServicesNightData
                || SettingsVisualFixture.usesConductorServicesExpiredNightData {
                self.services = Self.visualServices
            }
            self.sessionExpired = SettingsVisualFixture.usesConductorServicesExpiredNightData
            return
        }
        self.account = Self.load(from: fileURL)
    }

    /// The app-facing wiring (default parameters cannot call
    /// MainActor-isolated initializers).
    static func standard() -> ConductorAccountStore {
        ConductorAccountStore()
    }

    private static func defaultDirectory() -> URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("CMajor", isDirectory: true)
    }

    private static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        return encoder
    }()

    private static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }()

    private static func load(from fileURL: URL) -> ConductorAccount? {
        guard let data = try? Data(contentsOf: fileURL) else { return nil }
        do {
            return try decoder.decode(ConductorAccount.self, from: data)
        } catch {
            // Keep the unreadable file aside instead of silently
            // overwriting it; the app starts signed out.
            let backup = fileURL.deletingPathExtension().appendingPathExtension("corrupt.json")
            try? FileManager.default.removeItem(at: backup)
            try? FileManager.default.moveItem(at: fileURL, to: backup)
            return nil
        }
    }

    var isSignedIn: Bool { account != nil }

    /// True when the current token cannot be used: conductor answered 401,
    /// or the stored expiry date has passed.
    var isExpired: Bool {
        if sessionExpired { return true }
        guard let expiresAt = account?.tokenExpiresAt else { return false }
        return Date() >= expiresAt
    }

    /// The flow container routes by this: an expired session goes back to
    /// the sign-in page ("Sign in again", N3.2) without erasing the saved
    /// services first.
    var needsSignIn: Bool {
        account == nil || isExpired
    }

    /// The account token, read from the Keychain when needed. Returned
    /// only to the request layer — never displayed or logged.
    var token: String? {
        credentials.read(account: Self.tokenKey)
    }

    /// Whether a sign-in replaced `previous` with a different account or a
    /// different conductor server. The service records saved under the
    /// previous account must then be removed: they point at the old
    /// server, and the new token must never be sent there. The same
    /// account signing in again (an expired token, N3.2) keeps its
    /// records. Decided on the two grants alone, so the sign-in flow can
    /// clean up before the new account is committed.
    static func dropsRecords(previous: ConductorAccount?, next: ConductorAccount) -> Bool {
        guard let previous else { return false }
        return previous.userID != next.userID || previous.serverBaseURL != next.serverBaseURL
    }

    /// The same rule against the currently stored account.
    func dropsRecords(from previous: ConductorAccount?) -> Bool {
        guard let current = account else { return false }
        return Self.dropsRecords(previous: previous, next: current)
    }

    /// One successful credential exchange, held in memory only. The
    /// sign-in flow commits it in a separate step, so the previous
    /// account's records can be cleaned up in between — any failure before
    /// the commit leaves the old account and its records fully intact.
    struct ConductorTokenGrant: Sendable {
        let token: String
        let account: ConductorAccount
    }

    /// Exchanges email and password for an app token without writing
    /// anything on this device. The server address must be a plain
    /// conductor origin using HTTPS (`BaseURLNormalizer
    /// .normalizeRemoteOrigin` — the exchange posts the account password,
    /// design §3); the register link is built from the same origin.
    /// - Throws: the address error, `PodiumAPIError` for request failures,
    ///   or `ConductorAccountError.invalidCredentials` for rejected
    ///   credentials.
    func exchangeCredentials(
        email: String,
        password: String,
        serverBaseURL: String
    ) async throws -> ConductorTokenGrant {
        let origin = try BaseURLNormalizer.normalizeRemoteOrigin(serverBaseURL)
        let trimmedEmail = email.trimmingCharacters(in: .whitespacesAndNewlines)
        let client = PodiumClient(
            baseURL: URL(string: origin) ?? URL(fileURLWithPath: "/"),
            auth: PodiumCredential(authKind: .none),
            timeout: 10,
            session: session
        )
        let response: ConductorTokenResponse
        do {
            response = try await client.post(
                "/api/conductor/app-tokens",
                body: TokenRequest(email: trimmedEmail, password: password)
            )
        } catch PodiumAPIError.unauthorized {
            throw ConductorAccountError.invalidCredentials
        }
        guard let expiresAt = ConductorDate.parse(response.expiresAt) else {
            throw PodiumAPIError.decoding("The conductor answer carries no readable token expiry.")
        }
        return ConductorTokenGrant(
            token: response.token,
            account: ConductorAccount(
                userID: response.user.id,
                email: response.user.email,
                serverBaseURL: origin,
                tokenExpiresAt: expiresAt
            )
        )
    }

    /// Stores an exchange result as the device's account (record file +
    /// Keychain) and makes it the active account, replacing any previous
    /// one. Only called once the sign-in flow's cleanup steps succeeded.
    /// - Throws: a persistence failure; the Keychain write is rolled back
    ///   to the previous token, so the still-active previous account
    ///   keeps working (the account record is only replaced after the
    ///   file write succeeded).
    func commitSignIn(_ grant: ConductorTokenGrant) throws {
        let previousToken = credentials.read(account: Self.tokenKey)
        try credentials.save(grant.token, account: Self.tokenKey)
        do {
            try persist(account: grant.account)
        } catch {
            // The file write failed while the Keychain already holds the
            // new token: put the previous token back so the unchanged
            // previous account stays usable. With no previous token
            // (first sign-in), remove the new one — no account record
            // must survive without its secret.
            if let previousToken {
                try? credentials.save(previousToken, account: Self.tokenKey)
            } else {
                try? credentials.delete(account: Self.tokenKey)
            }
            throw error
        }
        account = grant.account
        // A fresh token makes the previous failure state stale.
        sessionExpired = false
        loadError = nil
        services = []
    }

    /// The one-step sign-in: exchange and commit. The sign-in page uses
    /// the two steps individually so the previous account's records are
    /// removed in between (see `dropsRecords`); this composition exists
    /// for callers that have no records to clean up.
    /// - Throws: the same errors as `exchangeCredentials` and
    ///   `commitSignIn`.
    func signIn(email: String, password: String, serverBaseURL: String) async throws {
        let grant = try await exchangeCredentials(email: email, password: password, serverBaseURL: serverBaseURL)
        try commitSignIn(grant)
    }

    private struct TokenRequest: Encodable {
        let email: String
        let password: String
    }

    /// Revokes the token on the conductor and clears the local account
    /// (token, record, service list). A 401 counts as revoked — the token
    /// no longer works server-side, so clearing what is left locally is
    /// correct. Every other failure keeps the full state for a retry (the
    /// caller shows the error; nothing was lost).
    func signOut() async throws {
        guard let account else { return }
        if let token {
            let client = PodiumClient(
                baseURL: URL(string: account.serverBaseURL) ?? URL(fileURLWithPath: "/"),
                auth: PodiumCredential(authKind: .token, credential: token),
                timeout: 10,
                session: session
            )
            do {
                try await client.delete("/api/conductor/app-tokens/current")
            } catch PodiumAPIError.unauthorized {
                // Already invalid on the server: local cleanup may proceed.
            }
        }
        clearLocal()
    }

    /// Clears the local account state without touching the server. Only
    /// for callers that know the server side is done (successful revoke,
    /// already-invalid token) — the sign-out flow above is the write entry.
    private func clearLocal() {
        try? credentials.delete(account: Self.tokenKey)
        if FileManager.default.fileExists(atPath: fileURL.path) {
            try? FileManager.default.removeItem(at: fileURL)
        }
        account = nil
        services = []
        sessionExpired = false
        loadError = nil
    }

    /// Fetches the account's services. A 401 marks the session expired and
    /// keeps the previously fetched rows (N3.2); other failures set
    /// `loadError` and keep them as well.
    func loadServices() async {
        if SettingsVisualFixture.usesConductorAccountData {
            services = SettingsVisualFixture.usesConductorServicesEmptyNightData
                || SettingsVisualFixture.usesPhoneHeaderAccountData
                ? [] : Self.visualServices
            loadError = nil
            sessionExpired = SettingsVisualFixture.usesConductorServicesExpiredNightData
            return
        }
        guard let account else { return }
        guard let token else {
            // Without a stored token nothing can work: treat it as expired.
            sessionExpired = true
            return
        }
        let client = PodiumClient(
            baseURL: URL(string: account.serverBaseURL) ?? URL(fileURLWithPath: "/"),
            auth: PodiumCredential(authKind: .token, credential: token),
            timeout: 10,
            session: session
        )
        do {
            let response: ConductorServicesResponse = try await client.get("/api/conductor/services")
            services = response.items
            loadError = nil
            sessionExpired = false
        } catch PodiumAPIError.unauthorized {
            sessionExpired = true
        } catch {
            loadError = error.requestMessage
        }
    }

    private static let visualServices = [
        ConductorService(
            id: "studio",
            deviceID: "campus-studio",
            name: "Studio",
            online: true,
            lastSeenAt: "2026-11-22T06:02:00Z",
            webURL: "https://conductor.example/services/studio",
            appBaseURL: "https://conductor.example/p/studio"
        ),
        ConductorService(
            id: "build-box",
            deviceID: "campus-build-box",
            name: "build-box",
            online: false,
            lastSeenAt: "2026-11-20T01:41:00Z",
            webURL: "https://conductor.example/services/build-box",
            appBaseURL: "https://conductor.example/p/build-box"
        ),
    ]

    /// Writes the account file atomically. Failures propagate so `signIn`
    /// can roll the Keychain write back.
    private func persist(account: ConductorAccount) throws {
        do {
            let directory = fileURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let data = try Self.encoder.encode(account)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            throw ConductorAccountError.corruptStore(error.localizedDescription)
        }
    }
}
