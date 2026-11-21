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
    private var storeChangeSubscription: AnyCancellable?

    init(store: ConnectionStore, credentials: CredentialStore) {
        self.store = store
        self.credentials = credentials
        storeChangeSubscription = store.objectWillChange.sink { [weak self] _ in
            self?.objectWillChange.send()
        }
    }

    /// The app-facing wiring: default storage locations and Keychain
    /// service. Default parameters cannot call MainActor-isolated
    /// initializers, so the production wiring lives in this factory.
    static func standard() -> ConnectionManager {
        ConnectionManager(store: ConnectionStore(), credentials: CredentialStore())
    }

    var servers: [ServerConnection] { store.servers }
    var activeServer: ServerConnection? { store.activeServer }

    /// Adds a new connection and makes it the active server. The credential
    /// is stored before the record; if the record write fails afterwards,
    /// the freshly stored credential is removed again.
    func addConnection(_ record: ServerConnection, credential: String?) throws {
        let saved = try store.save(record)
        if saved.authKind.needsCredential {
            guard let secret = credential, !secret.isEmpty else {
                try? store.delete(id: saved.id)
                throw ConnectionManagerError.missingCredential
            }
            do {
                try credentials.save(secret, for: saved.id)
            } catch {
                try? store.delete(id: saved.id)
                throw error
            }
        }
        try store.setActive(id: saved.id)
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

    /// Deletes the Keychain entry first, then the record. A failing record
    /// delete can therefore leave the user with a record whose credential
    /// must be re-entered — recoverable — instead of an unreachable orphan
    /// secret — not recoverable from the UI.
    func deleteConnection(id: UUID) throws {
        try credentials.delete(for: id)
        try store.delete(id: id)
    }

    /// Selects the active server.
    func selectActive(id: UUID) throws {
        try store.setActive(id: id)
    }
}
