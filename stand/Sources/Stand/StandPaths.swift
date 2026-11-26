import Foundation
import StandKit


enum StandPaths {






    static var userHomeDirectory: URL {
        if let home = ProcessInfo.processInfo.environment["HOME"], !home.isEmpty {
            return URL(fileURLWithPath: home)
        }
        return FileManager.default.homeDirectoryForCurrentUser
    }


    static var dataDirectory: URL {
        userHomeDirectory.appendingPathComponent(".conductor/podium")
    }


    static var settingsFile: URL {
        dataDirectory.appendingPathComponent("stand.json")
    }



    static var llmConfigFile: URL {
        dataDirectory.appendingPathComponent("llm.json")
    }


    static var lockFile: URL {
        dataDirectory.appendingPathComponent("stand.lock")
    }



    static func podiumExecutable() -> URL? {
        bundledExecutable(environmentKey: "STAND_PODIUM_EXEC", resourceRelativePath: "podium/podium")
    }


    static func batonExecutable() -> URL? {
        bundledExecutable(environmentKey: "STAND_BATON_EXEC", resourceRelativePath: "baton/baton")
    }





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
