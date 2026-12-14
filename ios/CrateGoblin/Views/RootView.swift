import SwiftUI

/// Opens on Visits; Finds and Review are the web app's pages, Record and Crates the app's.
struct RootView: View {
    @EnvironmentObject var live: LiveSession
    @State private var tab = "visits"

    var body: some View {
        TabView(selection: $tab) {
            WebTab(path: "/visits")
                .tabItem { Label("Visits", systemImage: "mappin.and.ellipse") }
                .tag("visits")
            WebTab(path: "/finds")
                .tabItem { Label("Finds", systemImage: "star") }
                .tag("finds")
            CaptureView()
                .tabItem { Label("Record", systemImage: "record.circle") }
                .tag("record")
            WebTab(path: "/review")
                .tabItem { Label("Review", systemImage: "checkmark.square") }
                .tag("review")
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
