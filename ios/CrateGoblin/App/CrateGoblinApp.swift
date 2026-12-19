import SwiftUI
import UIKit
import UserNotifications

@main
struct CrateGoblinApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(LiveSession.shared)
                .environmentObject(Settings.shared)
                .environmentObject(CrateStore.shared)
                .environmentObject(Uploader.shared)
        }
        .onChange(of: phase) { _, now in
            // .inactive (Control Center, a notification pulled down) changes nothing
            if now != .inactive { Uploader.shared.setActive(now == .active) }
            if now == .active {
                Task { await LiveSession.shared.connect() }
                Task { await Alerts.shared.poll(every: 0) }
            }
            if now == .background { Alerts.schedule() }
        }
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ app: UIApplication,
                     didFinishLaunchingWithOptions opts: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
        Alerts.register()  // must be before launch ends
        Alerts.schedule()
        Task { @MainActor in
            CrateStore.shared.tidy()
            Uploader.shared.start()
            Alerts.shared.start()
        }
        return true
    }

    /// iOS woke the app because background uploads finished.
    func application(_ app: UIApplication, handleEventsForBackgroundURLSession id: String,
                     completionHandler: @escaping () -> Void) {
        Task { @MainActor in
            Uploader.shared.backgroundDone = completionHandler
            Uploader.shared.start()
        }
    }
}
