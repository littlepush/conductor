import AppKit
import Foundation
import UserNotifications




final class Notifier: NSObject, UNUserNotificationCenterDelegate {

    static let sessionIDKey = "session_id"


    var onOpenSession: ((String?) -> Void)?


    func prepare() {
        UNUserNotificationCenter.current().delegate = self
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in

        }
    }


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


    func notifyCrashRestart(attempt: Int) {
        let content = UNMutableNotificationContent()
        content.title = "podium exited unexpectedly"
        content.body = "Restarting automatically…"
        post(content)
    }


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


    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .sound]
    }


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
