import AppKit
import Foundation
import UserNotifications

/// 系统通知（设计方案 §4.8）：两类——「有任务等待人工输入」与「podium 意外退出正在重启」。
/// 首次发通知前请求授权（拒绝则菜单照常、只是没有通知）；点击通知经 userInfo 里的
/// 会话 id 直达对应会话页，没有 id（崩溃类）则打开控制台首页。
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    /// 通知 userInfo 的键：等待人工类通知携带的会话 id
    static let sessionIDKey = "session_id"

    /// 点击通知后的动作：参数为要直达的会话 id（nil = 打开控制台首页）
    var onOpenSession: ((String?) -> Void)?

    /// 安装代理并请求授权。不阻塞：授权结果稍后到达，拒绝不影响其他功能。
    func prepare() {
        UNUserNotificationCenter.current().delegate = self
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in
            // 拒绝只意味着没有通知，菜单与轮询照常
        }
    }

    /// 有任务等待人工输入。sessionID 非空时点击直达该会话页。
    func notifyWaitingHuman(sessionID: String?, waitingCount: Int) {
        let content = UNMutableNotificationContent()
        content.title = "Waiting for human input"
        content.body = waitingCount > 1
            ? "\(waitingCount) turns need your decision — click to open"
            : "A turn needs your decision — click to open"
        if let sessionID {
            content.userInfo = [Self.sessionIDKey: sessionID]
        }
        post(content)
    }

    /// podium 意外退出、正在自动重启
    func notifyCrashRestart(attempt: Int) {
        let content = UNMutableNotificationContent()
        content.title = "podium exited unexpectedly"
        content.body = "Restarting automatically…"
        post(content)
    }

    /// 首次启动注册开机自启失败（§3.3）：不打断启动，只提醒用户去系统设置手动添加
    func notifyLaunchAtLoginRegistrationFailed() {
        let content = UNMutableNotificationContent()
        content.title = "Could not enable launch at login"
        content.body = "Add Conductor in System Settings › Login Items"
        post(content)
    }

    private func post(_ content: UNMutableNotificationContent) {
        let request = UNNotificationRequest(
            identifier: UUID().uuidString,
            content: content,
            trigger: nil
        )
        UNUserNotificationCenter.current().add(request)
    }

    /// 前台运行时也让横幅弹出来（默认只进通知中心）
    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .sound]
    }

    /// 点击通知：有会话 id 直达会话页，否则打开控制台首页
    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse
    ) async {
        let sessionID = response.notification.request.content.userInfo[Self.sessionIDKey] as? String
        await MainActor.run { [weak self] in
            self?.onOpenSession?(sessionID)
        }
    }
}
