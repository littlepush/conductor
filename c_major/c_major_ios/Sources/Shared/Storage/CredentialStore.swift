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

    private func query(for id: UUID) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: id.uuidString,
        ]
    }

    /// Inserts or updates the credential for a connection.
    func save(_ secret: String, for id: UUID) throws {
        let attributes: [String: Any] = [
            kSecValueData as String: Data(secret.utf8),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        let updateStatus = SecItemUpdate(query(for: id) as CFDictionary, attributes as CFDictionary)
        if updateStatus == errSecSuccess { return }
        guard updateStatus == errSecItemNotFound else {
            throw CredentialStoreError.osStatus(updateStatus)
        }
        // Not there yet: insert a fresh item.
        var insert = query(for: id)
        attributes.forEach { insert[$0.key] = $0.value }
        let addStatus = SecItemAdd(insert as CFDictionary, nil)
        guard addStatus == errSecSuccess else {
            throw CredentialStoreError.osStatus(addStatus)
        }
    }

    /// Reads the credential, or nil when none is stored. Read failures are
    /// reported as nil (no credential), never as a crash.
    func read(for id: UUID) -> String? {
        var request = query(for: id)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    /// Deletes the credential. Deleting an absent item is not an error.
    func delete(for id: UUID) throws {
        let status = SecItemDelete(query(for: id) as CFDictionary)
        if status == errSecSuccess || status == errSecItemNotFound { return }
        throw CredentialStoreError.osStatus(status)
    }
}
