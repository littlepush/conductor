import Foundation
import ServiceManagement


///





///











public enum LoginItemSync {


    public struct Context {

        public let bundleURL: URL

        public let systemStatus: SMAppService.Status

        public let isFirstLaunch: Bool

        public let userDisabled: Bool

        public let wasEnabledLastLaunch: Bool?

        public init(
            bundleURL: URL,
            systemStatus: SMAppService.Status,
            isFirstLaunch: Bool,
            userDisabled: Bool,
            wasEnabledLastLaunch: Bool?
        ) {
            self.bundleURL = bundleURL
            self.systemStatus = systemStatus
            self.isFirstLaunch = isFirstLaunch
            self.userDisabled = userDisabled
            self.wasEnabledLastLaunch = wasEnabledLastLaunch
        }
    }


    public enum Action: Equatable {

        case register

        case markUserDisabled

        case none
    }


    public struct Decision: Equatable {
        public let action: Action

        public let wasEnabled: Bool?

        public init(action: Action, wasEnabled: Bool? = nil) {
            self.action = action
            self.wasEnabled = wasEnabled
        }
    }



    public static func isManagedInstall(
        bundleURL: URL,
        homeDirectory: URL = FileManager.default.homeDirectoryForCurrentUser
    ) -> Bool {
        let roots = [
            URL(fileURLWithPath: "/Applications", isDirectory: true),
            homeDirectory.appendingPathComponent("Applications", isDirectory: true),
        ]
        return roots.contains { $0.appendingPathComponent("Conductor.app") == bundleURL }
    }


    public static func decide(_ context: Context) -> Decision {

        guard isManagedInstall(bundleURL: context.bundleURL), !context.userDisabled else {
            return Decision(action: .none)
        }

        switch context.systemStatus {
        case .enabled:


            return Decision(action: .register, wasEnabled: true)
        case .notRegistered:
            if context.isFirstLaunch {

                return Decision(action: .register, wasEnabled: true)
            }
            if context.wasEnabledLastLaunch == true {

                return Decision(action: .markUserDisabled, wasEnabled: nil)
            }
            if context.wasEnabledLastLaunch == false {

                return Decision(action: .register, wasEnabled: true)
            }

            return Decision(action: .none, wasEnabled: nil)
        case .requiresApproval:

            return Decision(action: .none, wasEnabled: nil)
        case .notFound:

            return Decision(action: .none, wasEnabled: nil)
        @unknown default:
            return Decision(action: .none, wasEnabled: nil)
        }
    }
}
