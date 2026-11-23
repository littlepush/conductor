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
    enum ConnectionManagerError: LocalizedError, Equatable {
        case missingCredential
        case conductorAccountMissing
        /// The sign-in switch failed and its rollback failed too: the
        /// previous account is still committed, but its remote records
        /// could not be put back and must be re-added (or a later
        /// successful sign-in retry cleans them up).
        case signInRollbackFailed(commit: String, restore: String)

        var errorDescription: String? {
            switch self {
            case .missingCredential:
                return "This authentication kind needs a credential, but none was provided."
            case .conductorAccountMissing:
                return "Signing in to Conductor is unavailable: the account store is missing on this device."
            case .signInRollbackFailed(let commit, let restore):
                return "Signing in failed (\(commit)), and putting the previous services back failed too (\(restore)). The previous account is still signed in; its services can be added again from the services list."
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
    /// keeps the service's `app_base_url` and its id, and carries the
    /// conductor kind — the kind-aware address rule then keeps the relay
    /// prefix (`/p/{service_id}`) instead of rejecting it as a path. The
    /// account token travels from the account store at request time, so no
    /// secret is written here.
    /// - Throws: `ConnectionStoreError` when the store rejects the record.
    @discardableResult
    func addRemoteService(_ service: ConductorService) throws -> ServerConnection {
        try store.add(
            ServerConnection(
                id: UUID(),
                kind: .conductor,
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
    /// account (sign-out and the sign-in switch, design §6: "signing out
    /// removes this account's saved remote services"). The removal is one
    /// all-or-nothing store write — a failed write leaves every record in
    /// place. Local records stay untouched.
    /// - Throws: the store failure (nothing was deleted).
    func deleteRemoteServices() throws {
        let ids = store.servers.filter { $0.remoteServiceID != nil }.map(\.id)
        guard !ids.isEmpty else { return }
        try store.deleteRecords(ids: ids)
        // Remote records carry no per-record secrets; clean up any
        // residue defensively.
        for id in ids {
            try? credentials.delete(for: id)
        }
    }

    /// A value snapshot of the remote service records and the active
    /// selection, taken by the sign-in switch before it deletes them, so
    /// a later failure can put the whole state back
    /// (`restoreRemoteServices`).
    struct RemoteServicesSnapshot: Equatable, Sendable {
        let records: [ServerConnection]
        let activeServerID: UUID?
    }

    /// Takes the snapshot for the sign-in switch rollback.
    func remoteServiceRecordsSnapshot() -> RemoteServicesSnapshot {
        RemoteServicesSnapshot(
            records: store.servers.filter { $0.remoteServiceID != nil },
            activeServerID: store.activeServerID
        )
    }

    /// Puts a snapshotted remote service state back (rollback of
    /// `deleteRemoteServices`): records and the previous selection in one
    /// all-or-nothing store write.
    /// - Throws: the store failure; callers surface it — the records may
    ///   then be re-added from the account's service list.
    func restoreRemoteServices(_ snapshot: RemoteServicesSnapshot) throws {
        guard !snapshot.records.isEmpty else { return }
        try store.restoreRecords(snapshot.records, previousActiveServerID: snapshot.activeServerID)
    }

    /// The conductor sign-in flow (design §6, N1): exchange the
    /// credentials — nothing is written yet — then, when the grant
    /// replaces a different account or server, remove that account's
    /// remote records (and the selection moves on) in one atomic write,
    /// and only then commit the new account. Failure paths:
    ///
    /// - exchange fails → nothing was written;
    /// - record removal fails → nothing was removed (atomic write), the
    ///   old account is still committed;
    /// - commit fails → the removal is rolled back from the snapshot
    ///   (records and the previous selection) and the commit itself
    ///   restored the previous token, so the old account keeps working
    ///   with its records; if that rollback write also fails, the thrown
    ///   `signInRollbackFailed` names both failures — the records are
    ///   then missing until they are re-added or a later sign-in retry
    ///   cleans them up, which is why it is reported, not swallowed.
    /// - Throws: the exchange, store, commit, or rollback error — the
    ///   caller shows it and the user can retry.
    func conductorSignIn(
        email: String,
        password: String,
        serverBaseURL: String
    ) async throws {
        guard let account = conductorAccount else {
            throw ConnectionManagerError.conductorAccountMissing
        }
        let previous = account.account
        let grant = try await account.exchangeCredentials(
            email: email, password: password, serverBaseURL: serverBaseURL
        )
        let switching = ConductorAccountStore.dropsRecords(previous: previous, next: grant.account)
        let snapshot = switching ? remoteServiceRecordsSnapshot() : nil
        if let snapshot {
            try deleteRemoteServices()
        }
        do {
            try account.commitSignIn(grant)
        } catch {
            throw rollbackAfterFailedCommit(snapshot, commitError: error)
        }
    }

    /// The failed-commit path of `conductorSignIn`: roll the removal back
    /// best-effort and hand back the error to throw. A working rollback
    /// returns the commit error unchanged; a rollback that also fails
    /// returns `signInRollbackFailed` with both facts, so the commit
    /// error stays the headline and the missing records are not silently
    /// swallowed.
    func rollbackAfterFailedCommit(
        _ snapshot: RemoteServicesSnapshot?,
        commitError: Error
    ) -> Error {
        guard let snapshot else { return commitError }
        do {
            try restoreRemoteServices(snapshot)
            return commitError
        } catch let restoreError {
            return ConnectionManagerError.signInRollbackFailed(
                commit: commitError.requestMessage,
                restore: restoreError.requestMessage
            )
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
    /// the stored credential" — which is only valid when the authentication
    /// kind stays the one the stored secret belongs to. When the kind
    /// changes to one that needs a credential, or nothing is stored, the
    /// update is refused before anything is written: a credential-needing
    /// record can never be saved without a credential (design §6.1 — a
    /// saved connection is complete). When the kind stops needing a secret,
    /// the stored one is deleted.
    func updateConnection(_ record: ServerConnection, credential: String?) throws {
        let previous = store.server(id: record.id)
        if record.authKind.needsCredential {
            let hasGivenCredential = credential.map { !$0.isEmpty } ?? false
            let kindChanged = previous?.authKind != record.authKind
            let stored = credentials.read(for: record.id)
            let hasStoredCredential = stored.map { !$0.isEmpty } ?? false
            if !hasGivenCredential, kindChanged || !hasStoredCredential {
                throw ConnectionManagerError.missingCredential
            }
        }
        do {
            _ = try store.save(record)
            switch record.authKind {
            case .none:
                try credentials.delete(for: record.id)
            case .token, .basic, .accountToken:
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
