import Combine
import SwiftUI

/// Opens on Visits; Finds and Review are the web app's pages, Record and Crates the app's.
struct RootView: View {
    @EnvironmentObject var live: LiveSession
    @ObservedObject private var alerts = Alerts.shared
    @State private var tab = "visits"
    @State private var waiting = 0
    @State private var home: [String: Int] = [:]  // tab -> times it was tapped
    @Environment(\.scenePhase) private var phase
    private let tick = Timer.publish(every: 30, on: .main, in: .common).autoconnect()

    var body: some View {
        TabView(selection: Binding(get: { tab }, set: { now in
            home[now, default: 0] += 1  // Visits and Review open at their start, every tap
            tab = now
        })) {
            WebTab(path: "/visits", home: home["visits", default: 0])
                .tabItem { Label("Visits", systemImage: "mappin.and.ellipse") }
                .tag("visits")
            WebTab(path: "/finds")
                .tabItem { Label("Finds", systemImage: "star") }
                .tag("finds")
            CaptureView()
                .tabItem { Label("Record", systemImage: "record.circle") }
                .tag("record")
            WebTab(path: "/review", home: home["review", default: 0])
                .tabItem { Label("Review", systemImage: "checkmark.square") }
                .badge(waiting)
                .tag("review")
            CratesView(inSheet: false)
                .tabItem { Label("Crates", systemImage: "square.stack.3d.up") }
                .tag("crates")
        }
        .safeAreaInset(edge: .top, spacing: 0) { UploadStatusBar() }
        .sheet(item: $alerts.open) { page in
            NavigationStack {
                WebTab(path: page.path)
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar { Button("Done") { alerts.open = nil } }
            }
        }
        .task { await countWaiting() }
        .onReceive(tick) { _ in Task { await countWaiting() } }
        .onChange(of: phase) { _, p in if p == .active { Task { await countWaiting() } } }
        .onChange(of: tab) { _, now in
            Task { await countWaiting() }
            // the camera runs only on the Record tab (and while a crate is being filmed)
            if now == "record" {
                live.camera.start()
                Task { await live.connect() }  // notices a visit ended on the web
            } else if !live.camera.recording {
                live.camera.stop()
            }
        }
    }

    private func countWaiting() async {
        if let n = await API.shared.reviewWaiting() { waiting = n }
    }
}
