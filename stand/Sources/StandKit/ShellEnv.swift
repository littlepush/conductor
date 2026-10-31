import Foundation

/// 登录 shell 环境解析。
///
/// 菜单栏应用由 launchd 在图形会话里拉起，默认 PATH 只有 /usr/bin:/bin:/usr/sbin:/sbin，
/// 和用户终端里的环境不一致。podium 的子进程（baton → agent 命令行程序）需要用户终端的
/// 完整环境（PATH、API Key 等），所以每次启动 podium 之前，先执行一次登录 shell 让它打印
/// 全部环境变量，再把这些变量注入给 podium 子进程。这样用户装了新的 agent 命令行程序后，
/// 只要重启 podium 就生效，不需要任何额外操作。
///
/// 已知行为：-i 交互模式会完整执行 ~/.zshrc，其中任何输出（例如调试期遗留的 echo）都会
/// 被当成环境变量注入给 podium。后果通常无害但不可预期；处置方式是把调试输出从 shell
/// 配置文件里移除。
public enum ShellEnv {

    /// 解析失败时使用的静态 PATH
    public static let fallbackPath = "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"

    /// shell 自己的私有变量：它们描述的是这次解析用的临时 shell 自身，不是用户环境，
    /// 原样注入会污染子进程的 PWD 等语义
    public static let shellPrivateKeys: Set<String> = ["SHLVL", "PWD", "OLDPWD", "_"]

    /// 一次环境解析的结果
    public struct Resolved: Equatable {
        /// 解析出的环境变量
        public var variables: [String: String]
        /// true 表示来自登录 shell；false 表示解析失败后退回到静态默认值
        public var fromLoginShell: Bool
    }

    /// 解析 printenv 输出：每行按第一个 = 号分成键和值。
    /// 行里没有 = 号的直接丢弃（多行取值的环境变量极少见，明确不支持）。
    /// shell 私有变量（SHLVL / PWD / OLDPWD / _）跳过不注入。
    public static func parsePrintenv(_ output: String) -> [String: String] {
        var result: [String: String] = [:]
        for line in output.split(separator: "\n") {
            guard let equalIndex = line.firstIndex(of: "=") else { continue }
            let key = String(line[line.startIndex..<equalIndex])
            guard !key.isEmpty, !shellPrivateKeys.contains(key) else { continue }
            result[key] = String(line[line.index(after: equalIndex)...])
        }
        return result
    }

    /// 执行登录 shell 并解析环境。超时或失败时退回应用自身环境，并把 PATH 补成静态默认值。
    /// - Parameters:
    ///   - shell: 用户登录 shell，取 $SHELL 环境变量，缺省 /bin/zsh
    ///   - timeout: 执行超时时间，缺省 5 秒
    ///   - capture: 执行命令并捕获标准输出的实现，测试时注入假实现来模拟超时等场景
    public static func resolve(
        shell: String = ProcessInfo.processInfo.environment["SHELL"] ?? "/bin/zsh",
        timeout: TimeInterval = 5,
        capture: (String, [String], TimeInterval) -> String? = defaultCapture
    ) -> Resolved {
        // 用户 shell 可能指向不存在的可执行文件（例如装了又卸的 shell），先确认能用
        guard FileManager.default.isExecutableFile(atPath: shell),
              let output = capture(shell, ["-il", "-c", "/usr/bin/printenv"], timeout) else {
            return fallback()
        }
        let variables = parsePrintenv(output)
        guard !variables.isEmpty else { return fallback() }
        return Resolved(variables: variables, fromLoginShell: true)
    }

    /// 解析失败时的备用环境：应用自身环境 + 静态 PATH，并清掉 shell 私有变量
    public static func fallback(
        base: [String: String] = ProcessInfo.processInfo.environment
    ) -> Resolved {
        var variables = base
        variables["PATH"] = fallbackPath
        for key in shellPrivateKeys { variables.removeValue(forKey: key) }
        return Resolved(variables: variables, fromLoginShell: false)
    }

    /// 执行命令并捕获标准输出，超时或退出码非 0 时返回 nil。
    /// 读输出放在后台线程：如果 shell 配置文件输出超过管道缓冲，读线程会持续消费，
    /// 主等待只用信号量控制超时，两边不互相阻塞。
    ///
    /// 等待顺序是先等进程退出、再等管道读完：管道的 EOF 只表示 stdout 写端关了
    /// （shell 可能 fork 出子进程代跑，stdout 先关、进程后退），反过来先读 EOF
    /// 就去读 terminationStatus 会抛异常。
    public static func defaultCapture(_ launchPath: String, _ arguments: [String], _ timeout: TimeInterval) -> String? {
        let process = Process()
        let pipe = Pipe()
        process.executableURL = URL(fileURLWithPath: launchPath)
        process.arguments = arguments
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice

        let exited = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in exited.signal() }

        let readDone = DispatchSemaphore(value: 0)
        var outputData = Data()
        DispatchQueue.global().async {
            outputData = pipe.fileHandleForReading.readDataToEndOfFile()
            readDone.signal()
        }

        do {
            try process.run()
        } catch {
            return nil
        }

        if exited.wait(timeout: .now() + timeout) == .timedOut {
            process.terminate()
            _ = exited.wait(timeout: .now() + 2)
            return nil
        }
        // 进程已退出，给后台读线程最多 2 秒收尾
        _ = readDone.wait(timeout: .now() + 2)
        guard process.terminationStatus == 0 else { return nil }
        return String(data: outputData, encoding: .utf8)
    }
}
