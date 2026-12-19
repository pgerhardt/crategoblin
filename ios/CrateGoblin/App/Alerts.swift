import BackgroundTasks
import Foundation
import UIKit
import UserNotifications

/// Phone alerts for finds without a paid Apple account: the app asks the box for new
/// alerts (GET /api/alerts?since=) and shows each as a local notification. It asks every
/// minute while open, when background uploads wake it, and when iOS grants a background
/// refresh. Tapping an alert opens its page inside the app.
@MainActor final class Alerts: NSObject, ObservableObject, UNUserNotificationCenterDelegate {
    static let shared = Alerts()
    nonisolated static let refreshID = "com.pgerhardt.crategoblin.alerts"

    /// the page an alert asked to open (RootView shows it)
    @Published var open: OpenPage?
    /// false once the box answered 404: it has no alerts, so the app's own live
    /// notifications stay on
    private(set) var boxHasAlerts: Bool?

    private var timer: Timer?
    private var lastPoll = Date.distantPast
    private var polling = false

    private var since: Double {
        get { UserDefaults.standard.double(forKey: "alertsSince") }
        set { UserDefaults.standard.set(newValue, forKey: "alertsSince") }
    }

    struct Alert: Decodable { let at: Double; let title: String; let body: String; let url: String }
    private struct Answer: Decodable { let alerts: [Alert]; let now: Double }

    func start() {
        UNUserNotificationCenter.current().delegate = self
        // a first run starts from now: no backlog of old alerts
        if since == 0 { since = Date().timeIntervalSince1970 }
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { _ in
            Task { @MainActor in
                if UIApplication.shared.applicationState == .active { await self.poll() }
            }
        }
        Task { await poll() }
    }

    /// Ask the box for alerts since the last answer; at most once per `every` seconds.
    func poll(every: Double = 20) async {
        guard !polling, Date().timeIntervalSince(lastPoll) >= every else { return }
        polling = true
        lastPoll = Date()
        defer { polling = false }
        do {
            let a: Answer = try await API.shared.call("/api/alerts?since=\(since)")
            boxHasAlerts = true
            for alert in a.alerts.reversed() { await show(alert) }  // oldest first
            since = a.now
        } catch APIError.status(404, _) {
            boxHasAlerts = false
        } catch {
            // no connection: the next poll asks again from the same `since`
        }
    }

    private func show(_ a: Alert) async {
        let c = UNMutableNotificationContent()
        c.title = a.title
        c.body = a.body
        c.sound = .default
        c.userInfo = ["url": a.url]
        let id = "alert-\(Int(a.at * 1000))-\(a.url)"
        try? await UNUserNotificationCenter.current().add(
            UNNotificationRequest(identifier: id, content: c, trigger: nil))
    }

    // MARK: background refresh (iOS decides when; typically every 15 min to hours)

    nonisolated static func register() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: refreshID, using: nil) { task in
            schedule()
            let work = Task { @MainActor in
                await Alerts.shared.poll(every: 0)
                task.setTaskCompleted(success: true)
            }
            task.expirationHandler = { work.cancel() }
        }
    }

    nonisolated static func schedule() {
        let r = BGAppRefreshTaskRequest(identifier: refreshID)
        r.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        try? BGTaskScheduler.shared.submit(r)
    }

    // MARK: showing and tapping

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent n: UNNotification
    ) async -> UNNotificationPresentationOptions {
        // open on screen: a find in the crate being watched already shows as the app's banner
        let url = n.request.content.userInfo["url"] as? String ?? ""
        let shown = await MainActor.run { Self.inWatchedCrate(url) }
        return shown ? [] : [.banner, .sound, .list]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive r: UNNotificationResponse
    ) async {
        guard let url = r.notification.request.content.userInfo["url"] as? String,
              !url.isEmpty else { return }
        await MainActor.run { self.open = OpenPage(path: url) }
    }

    private static func inWatchedCrate(_ url: String) -> Bool {
        let live = LiveSession.shared
        guard let id = live.watching, let sid = CrateStore.shared.crate(id)?.serverId else {
            return false
        }
        return url.contains(sid)
    }
}

struct OpenPage: Identifiable {
    let path: String
    var id: String { path }
}
