import Foundation
import StandKit

/// 应用运行路径：数据目录、配置文件、.app 内嵌的 podium / baton 产物。
enum StandPaths {

    /// 用户主目录：优先取 $HOME 环境变量（与 login shell、子进程语义一致），
    /// 取不到再退回系统接口。不能直接用 homeDirectoryForCurrentUser——
    /// 它在进程运行期间可能从 $HOME 漂移回账户数据库的值（P3 实机验证实测：
    /// 进程初始化时解析到 $HOME，applicationDidFinishLaunching 时再读变成了
    /// /Users/<用户名>），会让数据目录与配置文件解析到两个不同的地方。
    static var userHomeDirectory: URL {
        if let home = ProcessInfo.processInfo.environment["HOME"], !home.isEmpty {
            return URL(fileURLWithPath: home)
        }
        return FileManager.default.homeDirectoryForCurrentUser
    }

    /// 数据目录，与现行安装方案一致（$HOME/.conductor/podium）
    static var dataDirectory: URL {
        userHomeDirectory.appendingPathComponent(".conductor/podium")
    }

    /// 应用配置文件 stand.json
    static var settingsFile: URL {
        dataDirectory.appendingPathComponent("stand.json")
    }

    /// podium 的 LLM 标题配置文件 llm.json（设置窗口保存时写入，
    /// podium 每次创建会话时重新读取，改完立即生效不重启）
    static var llmConfigFile: URL {
        dataDirectory.appendingPathComponent("llm.json")
    }

    /// 单实例锁文件（flock 排他锁，进程退出自动释放）
    static var lockFile: URL {
        dataDirectory.appendingPathComponent("stand.lock")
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

    /// 内嵌的 musical 静态资源目录（Supervisor 把它经 PODIUM_WEBROOT 显式注入
    /// podium 子进程，web console 永远来自这里）。
    /// 查找顺序：STAND_MUSICAL_DIR 环境变量（开发调试覆盖）→ .app 内嵌产物
    /// （目录里必须有 index.html 才算数，与 podium 的 webroot 判定同口径）
    static func musicalDirectory() -> URL? {
        if let override = ProcessInfo.processInfo.environment["STAND_MUSICAL_DIR"],
           isMusicalDirectory(URL(fileURLWithPath: override)) {
            return URL(fileURLWithPath: override)
        }
        if let bundled = Bundle.main.resourceURL?.appendingPathComponent("musical"),
           isMusicalDirectory(bundled) {
            return bundled
        }
        return nil
    }

    private static func isMusicalDirectory(_ url: URL) -> Bool {
        var isDirectory: ObjCBool = false
        let exists = FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory)
        return isDirectory.boolValue
            && exists
            && FileManager.default.fileExists(atPath: url.appendingPathComponent("index.html").path)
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
