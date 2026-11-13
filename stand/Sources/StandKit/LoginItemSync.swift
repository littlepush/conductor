import Foundation
import ServiceManagement

/// 开机自启登录项的同步决策。
///
/// 背景（Issue #181）：登录项按 bundle id 归并，开发构建与正式安装共用同一个
/// bundle id；旧实现只在首次启动注册一次，且 `SMAppService.mainApp` 注册的是
/// 当时运行实例自身的路径——开发调试期首次运行开发构建时，系统登录项被
/// 永久绑定到项目目录路径，之后正式版安装也不再注册，无法自我纠正，
/// 重启后系统拉起的就是开发构建。
///
/// 这里把决策收敛成纯函数，规则分三层：
/// 1. **开发构建不碰登录项**：bundle 不在标准安装位置（/Applications、
///    ~/Applications）时，注册、注销、状态记忆一概不做——注册会把开发路径
///    写进系统登录项覆盖正式版的记录，注销则会误删正式版的记录；
/// 2. **生效中的登录项幂等重注册**：status 为 enabled 时每次启动重新
///    register()。注册是幂等的，重复调用会把记录拉回当前 bundle 路径，
///    以此自愈「记录指向别的路径」（开发构建污染、.app 在标准位置内移动）；
/// 3. **尊重用户移除**：上次启动时登录项生效中（wasEnabled == true）、这次
///    查到 notRegistered，判定为用户在系统设置里移除——置 userDisabled 持久
///    化，此后不再注册。老配置没有 wasEnabled 记忆时无法区分「从未注册」
///    与「用户移除」，保守不动作，宁可漏注册不违背用户意愿。
public enum LoginItemSync {

    /// 决策依据的输入快照：系统登录项状态 + 配置记忆 + 本次启动上下文
    public struct Context {
        /// 当前运行实例的 .app 位置
        public let bundleURL: URL
        /// SMAppService.mainApp.status 的查询结果（登录项生效中 / 未注册 / 待批准 / 未找到）
        public let systemStatus: SMAppService.Status
        /// 是否首次启动（stand.json 尚不存在的那次）
        public let isFirstLaunch: Bool
        /// stand.json 的 login_item_user_disabled
        public let userDisabled: Bool
        /// stand.json 的 login_item_was_enabled（上次启动结束时登录项是否生效中；nil = 无记忆）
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

    /// 对系统登录项的动作
    public enum Action: Equatable {
        /// 调 SMAppService.mainApp.register()（幂等：首次注册与纠正已有记录都走这里）
        case register
        /// 登录项被用户移除：把 login_item_user_disabled 写回 true
        case markUserDisabled
        /// 不碰系统登录项
        case none
    }

    /// 决策结果：动作 + 本次启动结束时应写回 stand.json 的 wasEnabled 快照
    public struct Decision: Equatable {
        public let action: Action
        /// nil 表示维持原值不变（决策没有产生新快照的场合）
        public let wasEnabled: Bool?

        public init(action: Action, wasEnabled: Bool? = nil) {
            self.action = action
            self.wasEnabled = wasEnabled
        }
    }

    /// 标准安装位置：/Applications 与 ~/Applications 的根目录下名为 Conductor.app。
    /// 其余位置（项目目录构建产物、任意子目录）都视为开发/非常规安装，不纳入登录项管理。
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

    /// 纯函数决策：按 Context 推导动作与快照，不做任何系统调用
    public static func decide(_ context: Context) -> Decision {
        // 开发构建与用户显式移除：完全不碰登录项，也不更新记忆
        guard isManagedInstall(bundleURL: context.bundleURL), !context.userDisabled else {
            return Decision(action: .none)
        }

        switch context.systemStatus {
        case .enabled:
            // 登录项生效中。幂等重注册把记录拉回当前 bundle——自愈「记录指向
            // 别的路径」（开发构建污染、.app 在标准位置内移动过）
            return Decision(action: .register, wasEnabled: true)
        case .notRegistered:
            if context.isFirstLaunch {
                // 首次启动无条件注册（原有行为）
                return Decision(action: .register, wasEnabled: true)
            }
            if context.wasEnabledLastLaunch == true {
                // 上次还生效、这次没了：用户在系统设置里移除，尊重选择并记住
                return Decision(action: .markUserDisabled, wasEnabled: nil)
            }
            if context.wasEnabledLastLaunch == false {
                // 上次就没注册上（注册失败等）：重试自愈
                return Decision(action: .register, wasEnabled: true)
            }
            // 老配置没有记忆：无法区分「从未注册」与「用户移除」，保守不动作
            return Decision(action: .none, wasEnabled: nil)
        case .requiresApproval:
            // 注册请求挂着等用户批准：不重复注册；批准与否交给用户，不记快照
            return Decision(action: .none, wasEnabled: nil)
        case .notFound:
            // 系统层面找不到这个 app 的注册资格（bundle 异常），注册无益
            return Decision(action: .none, wasEnabled: nil)
        @unknown default:
            return Decision(action: .none, wasEnabled: nil)
        }
    }
}
