import Foundation
import StandKit

/// 应用运行路径：数据目录、配置文件、.app 内嵌的 podium / baton 产物。
enum StandPaths {

    /// 数据目录，与现行安装方案一致（$HOME/.conductor/podium）
    static var dataDirectory: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".conductor/podium")
    }

    /// 应用配置文件 stand.json
    static var settingsFile: URL {
        dataDirectory.appendingPathComponent("stand.json")
    }

    /// 内嵌的 podium 可执行文件。
    /// 查找顺序：STAND_PODIUM_EXEC 环境变量（开发调试覆盖）→ .app 内嵌产物。
    static func podiumExecutable() -> URL? {
        bundledExecutable(environmentKey: "STAND_PODIUM_EXEC", resourceRelativePath: "podium/podium")
    }

    /// 内嵌的 baton 可执行文件。查找顺序同上。
    static func batonExecutable() -> URL? {
        bundledExecutable(environmentKey: "STAND_BATON_EXEC", resourceRelativePath: "baton/baton")
    }

    private static func bundledExecutable(environmentKey: String, resourceRelativePath: String) -> URL? {
        if let override = ProcessInfo.processInfo.environment[environmentKey],
           FileManager.default.isExecutableFile(atPath: override) {
            return URL(fileURLWithPath: override)
        }
        if let bundled = Bundle.main.resourceURL?.appendingPathComponent(resourceRelativePath),
           FileManager.default.isExecutableFile(atPath: bundled.path) {
            return bundled
        }
        return nil
    }
}
