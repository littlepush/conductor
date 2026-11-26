import Foundation


///



public enum PodiumEnvironment {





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

        env["PODIUM_BATON_EXEC"] = batonExecutable.path
        env["PODIUM_WEBROOT"] = webroot.path
        return env
    }


    private static func setOptional(_ key: String, _ value: String?, in env: inout [String: String]) {
        if let value, !value.isEmpty {
            env[key] = value
        } else {
            env.removeValue(forKey: key)
        }
    }
}
