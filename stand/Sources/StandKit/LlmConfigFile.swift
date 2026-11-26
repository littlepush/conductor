import Foundation







public struct LlmConfigFile {
    public let fileURL: URL

    public init(fileURL: URL) {
        self.fileURL = fileURL
    }



    public func write(baseURL: String?, apiKey: String?, model: String?) throws {
        let trimmedBase = baseURL?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let trimmedKey = apiKey?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let trimmedModel = model?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""

        guard !trimmedBase.isEmpty, !trimmedModel.isEmpty else {

            if FileManager.default.fileExists(atPath: fileURL.path) {
                try FileManager.default.removeItem(at: fileURL)
            }
            return
        }

        var payload: [String: String] = [
            "base_url": trimmedBase,
            "model": trimmedModel,
        ]
        if !trimmedKey.isEmpty {
            payload["api_key"] = trimmedKey
        }
        let encoder = JSONEncoder()

        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        var data = try encoder.encode(payload)
        data.append(0x0A)

        let directory = fileURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let tempURL = directory.appendingPathComponent(
            ".\(fileURL.lastPathComponent).tmp-\(ProcessInfo.processInfo.processIdentifier)"
        )
        try data.write(to: tempURL, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tempURL.path)
        if FileManager.default.fileExists(atPath: fileURL.path) {
            _ = try FileManager.default.replaceItemAt(fileURL, withItemAt: tempURL)
        } else {


            try FileManager.default.moveItem(at: tempURL, to: fileURL)
        }
    }
}
