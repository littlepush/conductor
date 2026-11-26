import Foundation


///





///



public enum ShellEnv {


    public static let fallbackPath = "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"



    public static let shellPrivateKeys: Set<String> = ["SHLVL", "PWD", "OLDPWD", "_"]


    public struct Resolved: Equatable {

        public var variables: [String: String]

        public var fromLoginShell: Bool
    }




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


    /// - Parameters:



    public static func resolve(
        shell: String = ProcessInfo.processInfo.environment["SHELL"] ?? "/bin/zsh",
        timeout: TimeInterval = 5,
        capture: (String, [String], TimeInterval) -> String? = defaultCapture
    ) -> Resolved {

        guard FileManager.default.isExecutableFile(atPath: shell),
              let output = capture(shell, ["-il", "-c", "/usr/bin/printenv"], timeout) else {
            return fallback()
        }
        let variables = parsePrintenv(output)
        guard !variables.isEmpty else { return fallback() }
        return Resolved(variables: variables, fromLoginShell: true)
    }


    public static func fallback(
        base: [String: String] = ProcessInfo.processInfo.environment
    ) -> Resolved {
        var variables = base
        variables["PATH"] = fallbackPath
        for key in shellPrivateKeys { variables.removeValue(forKey: key) }
        return Resolved(variables: variables, fromLoginShell: false)
    }




    ///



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

        _ = readDone.wait(timeout: .now() + 2)
        guard process.terminationStatus == 0 else { return nil }
        return String(data: outputData, encoding: .utf8)
    }
}
