import Foundation

/// 组装 podium 子进程的环境变量。
///
/// 全部启动参数经环境变量注入（argv 只有 `podium serve`），凭证不出现在命令行。
/// 在登录环境的基础上覆盖写入 stand 的管理变量，PODIUM_* 系列永远以这里的值为准：
/// 凭证未配置时不仅不注入，还要清掉基础环境里可能残留的同名变量，避免用到旧值。
public enum PodiumEnvironment {

    /// 在基础环境之上覆盖写入 stand 的管理变量
    /// - Parameter webroot: .app 内嵌的 musical 静态资源目录（Resources/musical），
    ///   经 PODIUM_WEBROOT 显式注入。显式配置在 podium 的 webroot 推导顺序里
    ///   优先级最高，数据目录里残留的旧 share/web 会被绕开
    public static func make(
        base: [String: String],
        settings: StandSettings,
        batonExecutable: URL,
        webroot: URL
    ) -> [String: String] {
        var env = base
        env["PODIUM_HOST"] = settings.host
        env["PODIUM_PORT"] = String(settings.port)
        setOptional("PODIUM_AUTH_USER", settings.authUser, in: &env)
        setOptional("PODIUM_AUTH_PASSWORD", settings.authPassword, in: &env)
        setOptional("PODIUM_API_TOKEN", settings.apiToken, in: &env)
        // 绝对路径注入，杜绝 PATH 查找歧义
        env["PODIUM_BATON_EXEC"] = batonExecutable.path
        env["PODIUM_WEBROOT"] = webroot.path
        return env
    }

    /// 有值（非空字符串）就写入，没有就从环境里清掉
    private static func setOptional(_ key: String, _ value: String?, in env: inout [String: String]) {
        if let value, !value.isEmpty {
            env[key] = value
        } else {
            env.removeValue(forKey: key)
        }
    }
}
