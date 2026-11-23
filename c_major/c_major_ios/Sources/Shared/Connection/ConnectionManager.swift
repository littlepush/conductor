import Combine
import Foundation

/// Orchestrates writes that span the record store and the Keychain, keeping
/// the promise "no half-finished connection records" (design §6 Phase 1):
/// credentials are written first with a rollback of the record if the
/// record write fails, and deletions remove the credential before the
/// record so no stored secret survives its connection.
///
/// Views observe this manager, so every change the record store publishes
/// is forwarded here — without that forwarding, a first successful save
/// would leave the first-launch form on screen.
@MainActor
final class ConnectionManager: ObservableObject {
    enum ConnectionManagerError: LocalizedError {
        case missingCredential

        var errorDescription: String? {
            switch self {
            case .missingCredential:
                return "This authentication kind needs a credential, but none was provided."
            }
        }
    }

    let store: ConnectionStore
    let credentials: CredentialStore
    /// The signed-in conductor account, when one exists. Remote service
    /// records (`remoteServiceID != nil`) resolve their bearer token from
    /// here instead of carrying their own copy — one token per account, so
    /// a re-sign-in updates every remote record at once.
    let conductorAccount: ConductorAccountStore?
    private var storeChangeSubscription: AnyCancellable?

    init(
        store: ConnectionStore,
        credentials: CredentialStore,
        conductorAccount: ConductorAccountStore? = nil
    ) {
        self.store = store
        self.credentials = credentials
        self.conductorAccount = conductorAccount
        storeChangeSubscription = store.objectWillChange.sink { [weak self] _ in
            self?.objectWillChange.send()
        }
    }

    /// The app-facing wiring: default storage locations and Keychain
    /// service. Default parameters cannot call MainActor-isolated
    /// initializers, so the production wiring lives in this factory.
    static func standard(conductorAccount: ConductorAccountStore? = nil) -> ConnectionManager {
        ConnectionManager(store: ConnectionStore(), credentials: CredentialStore(), conductorAccount: conductorAccount)
    }

    var servers: [ServerConnection] { store.servers }
    var activeServer: ServerConnection? { store.activeServer }

    /// Builds the request identity for one connection. Local servers read
    /// their secret from the Keychain; a conductor service record sends
    /// the account token resolved from the conductor account store — but
    /// only when the record lives on the signed-in account's own server.
    /// A record left over from a previous account (its origin differs)
    /// carries no secret, so it fails with 401 instead of leaking the new
    /// token to the old address. With no account store (or no stored
    /// token) the credential carries no secret either. Returned only to
    /// the request layer — never displayed or logged.
    func credential(for server: ServerConnection) -> PodiumCredential {
        if server.remoteServiceID != nil, let conductorAccount {
            let sameServer = server.origin != nil && server.origin == conductorAccount.account?.serverBaseURL
            return PodiumCredential(authKind: .token, credential: sameServer ? conductorAccount.token : nil)
        }
        return PodiumCredential(
            authKind: server.authKind,
            username: server.username,
            credential: credentials.read(for: server.id)
        )
    }

    /// The saved connection record for one conductor service id, when the
    /// service was already added ("Added" state, N3).
    func remoteServiceRecord(id: String) -> ServerConnection? {
        store.servers.first { $0.remoteServiceID == id }
    }

    /// Adds a conductor service as a connection record and selects it
    /// (N3 "Add" → the service becomes the active server). The record
    /// keeps the service's `app_base_url` and its id; the account token
    /// travels from the account store at request time, so no secret is
    /// written here.
    /// - Throws: `ConnectionStoreError` when the store rejects the record.
    @discardableResult
    func addRemoteService(_ service: ConductorService) throws -> ServerConnection {
        try store.add(
            ServerConnection(
                id: UUID(),
                name: service.name,
                baseURL: service.appBaseURL,
                authKind: .token,
                username: "",
                createdAt: Date(),
                remoteServiceID: service.id
            )
        )
    }

    /// Removes every connection record that came from the conductor
    /// account (sign-out, design §6: "signing out removes this account's
    /// saved remote services"). Local records stay untouched.
    /// - Throws: the first store failure; records deleted before the
    ///   failure stay deleted.
    func deleteRemoteServices() throws {
        for record in store.servers where record.remoteServiceID != nil {
            try deleteConnection(id: record.id)
        }
    }

    /// Adds a new connection and makes it the active server.
    ///
    /// Write order: credential first, then the record together with the
    /// active selection in one store write. Every failure therefore leaves
    /// the previous state untouched:
    ///
    /// - a credential write failure happens before anything else is written;
    /// - a record write failure rolls the new secret back, so no unusable
    ///   record without its credential can remain. In the unlikely event
    ///   that the rollback delete also fails, the residue is the opposite,
    ///   safe direction: a stored secret with no record, which no screen
    ///   can reach or display.
    func addConnection(_ record: ServerConnection, credential: String?) throws {
        if record.authKind.needsCredential {
            guard let secret = credential, !secret.isEmpty else {
                throw ConnectionManagerError.missingCredential
            }
            try credentials.save(secret, for: record.id)
        }
        do {
            _ = try store.add(record)
        } catch {
            if record.authKind.needsCredential {
                try? credentials.delete(for: record.id)
            }
            throw error
        }
    }

    /// Replaces an edited record. A nil or blank `credential` means "keep
    /// the stored credential"; when the kind no longer needs a secret, the
    /// stored one is deleted.
    func updateConnection(_ record: ServerConnection, credential: String?) throws {
        let previous = store.server(id: record.id)
        do {
            _ = try store.save(record)
            switch record.authKind {
            case .none:
                try credentials.delete(for: record.id)
            case .token, .basic:
                if let secret = credential, !secret.isEmpty {
                    try credentials.save(secret, for: record.id)
                }
            }
        } catch {
            // Restore the previous record so the user is left with the old
            // working connection instead of a broken half-edit.
            if let previous {
                _ = try? store.save(previous)
            }
            throw error
        }
    }

    /// Deletes the record together with its Keychain credential. The
    /// secret is read before deletion, so a failing record delete restores
    /// it: on any failure the original connection stays complete and
    /// usable, matching the "keep the original connection on failure"
    /// requirement.
    func deleteConnection(id: UUID) throws {
        let storedSecret = credentials.read(for: id)
        do {
            try credentials.delete(for: id)
            try store.delete(id: id)
        } catch {
            // Put the secret back when this deletion took effect but the
            // record delete failed. The keychain write is independent of
            // the failed file write, so the restore itself is expected to
            // succeed; if it did not, the residue is a record whose
            // credential must be re-entered — recoverable through the
            // edit form.
            if let storedSecret, credentials.read(for: id) == nil {
                try? credentials.save(storedSecret, for: id)
            }
            throw error
        }
    }

    /// Selects the active server.
    func selectActive(id: UUID) throws {
        try store.setActive(id: id)
    }
}
