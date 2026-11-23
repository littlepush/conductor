import Foundation

/// Keychain storage for server credentials (API token or Basic password),
/// indexed by the connection `id`. Generic-password items with
/// `AfterFirstUnlockThisDeviceOnly` access. This type never logs, displays,
/// or exports secrets.
struct CredentialStore: Sendable {
    /// Keychain service name that scopes this app's credentials. Distinct
    /// per app; tests pass a unique value to stay isolated.
    let service: String

    init(service: String = "cc.impush.conductor.cmajor.credentials") {
        self.service = service
    }

    enum CredentialStoreError: LocalizedError {
        case osStatus(OSStatus)

        var errorDescription: String? {
            switch self {
            case .osStatus(let status):
                let text = SecCopyErrorMessageString(status, nil) as String?
                return "Saving the credential in the Keychain failed: \(text ?? "status \(status)")"
            }
        }
    }

    private func query(account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
    }

    /// Inserts or updates the credential for a connection.
    func save(_ secret: String, for id: UUID) throws {
        try save(secret, account: id.uuidString)
    }

    /// Inserts or updates the credential stored under one account key.
    /// Connection records index by their UUID; the conductor account token
    /// uses a fixed key (see `ConductorAccountStore`). One Keychain
    /// implementation serves both.
    func save(_ secret: String, account: String) throws {
        let attributes: [String: Any] = [
            kSecValueData as String: Data(secret.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let updateStatus = SecItemUpdate(query(account: account) as CFDictionary, attributes as CFDictionary)
        if updateStatus == errSecSuccess { return }
        guard updateStatus == errSecItemNotFound else {
            throw CredentialStoreError.osStatus(updateStatus)
        }
        // Not there yet: insert a fresh item.
        var insert = query(account: account)
        attributes.forEach { insert[$0.key] = $0.value }
        let addStatus = SecItemAdd(insert as CFDictionary, nil)
        guard addStatus == errSecSuccess else {
            throw CredentialStoreError.osStatus(addStatus)
        }
    }

    /// Reads the credential, or nil when none is stored. Read failures are
    /// reported as nil (no credential), never as a crash.
    func read(for id: UUID) -> String? {
        read(account: id.uuidString)
    }

    /// Reads the credential stored under one account key, or nil.
    func read(account: String) -> String? {
        var request = query(account: account)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    /// Deletes the credential. Deleting an absent item is not an error.
    func delete(for id: UUID) throws {
        try delete(account: id.uuidString)
    }

    /// Deletes the credential stored under one account key.
    func delete(account: String) throws {
        let status = SecItemDelete(query(account: account) as CFDictionary)
        if status == errSecSuccess || status == errSecItemNotFound { return }
        throw CredentialStoreError.osStatus(status)
    }
}
