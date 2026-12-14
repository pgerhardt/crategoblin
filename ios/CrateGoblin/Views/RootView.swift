import SwiftUI

/// Opens on Visits; Record and Crates are the other tabs.
struct RootView: View {
    @EnvironmentObject var live: LiveSession
    @State private var tab = "visits"

    var body: some View {
        TabView(selection: $tab) {
            VisitsView()
                .tabItem { Label("Visits", systemImage: "list.bullet.rectangle") }
                .tag("visits")
            CaptureView()
                .tabItem { Label("Record", systemImage: "record.circle") }
                .tag("record")
            CratesView(inSheet: false)
                .tabItem { Label("Crates", systemImage: "square.stack.3d.up") }
                .tag("crates")
        }
        .onChange(of: tab) { _, now in
            // the camera runs only on the Record tab (and while a crate is being filmed)
            if now == "record" { live.camera.start() } else if !live.camera.recording {
                live.camera.stop()
            }
        }
    }
}
