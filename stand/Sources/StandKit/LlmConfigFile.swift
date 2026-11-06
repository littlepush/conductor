import Foundation

/// podium 的 LLM 标题配置文件（数据目录里的 llm.json）。
/// podium 在每次创建会话时重新读取这个文件，所以这里写完立即对下一个新
/// 会话生效，不需要重启 podium。字段与 podium llm_title 模块的读取约定
/// 一致：{"base_url": "...", "api_key": "...", "model": "..."}。
/// base_url 与 model 都为空时删除文件（= 关闭标题生成，会话标题退回
/// 首条消息截断的 50 个字符）；api_key 为空时不写这个键（端点不需要鉴权）。
public struct LlmConfigFile {
    public let fileURL: URL

    public init(fileURL: URL) {
        self.fileURL = fileURL
    }

    /// 按设置窗口的三个字段写或删 llm.json。写入走「同目录临时文件 + 原子替换」，
    /// 权限固定 0600（api_key 在这里），与 stand.json 的保存方式一致。
    public func write(baseURL: String?, apiKey: String?, model: String?) throws {
        let trimmedBase = baseURL?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let trimmedKey = apiKey?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let trimmedModel = model?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""

        guard !trimmedBase.isEmpty, !trimmedModel.isEmpty else {
            // 关闭（字段清空）：把文件删掉，podium 读不到就不再生成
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
        // base_url 是 URL，不转义斜杠（写出 https:\/\/ 人没法直接读，手工编辑场景必须可读）
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        var data = try encoder.encode(payload)
        data.append(0x0A) // 文件末尾带换行，命令行里查看更顺眼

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
            // 目标不存在时 replaceItemAt 会抛错（首次写入、全新数据目录），
            // 直接把临时文件移过去，效果同样是完整替换
            try FileManager.default.moveItem(at: tempURL, to: fileURL)
        }
    }
}
