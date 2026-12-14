import SwiftUI
import WebKit

/// The web app's Visits page (the same list as app.crategoblin.com/visits), shown in the
/// app so it opens on your visits; links inside it work as on the web.
struct VisitsView: View {
    @EnvironmentObject var settings: Settings
    @State private var reload = 0

    var body: some View {
        NavigationStack {
            Group {
                if let url = API.shared.pageURL("/visits") {
                    WebPage(url: url, headers: settings.authHeaders, reload: reload)
                } else {
                    Text("Set the box address in Settings").foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Visits")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                Button { reload += 1 } label: { Image(systemName: "arrow.clockwise") }
            }
        }
    }
}

struct WebPage: UIViewRepresentable {
    let url: URL
    let headers: [String: String]
    let reload: Int

    final class Coordinator { var loaded: (URL, Int)? }
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let v = WKWebView()
        v.allowsBackForwardNavigationGestures = true
        v.scrollView.refreshControl = UIRefreshControl()
        v.scrollView.refreshControl?.addAction(UIAction { [weak v] _ in
            v?.reload()
            v?.scrollView.refreshControl?.endRefreshing()
        }, for: .valueChanged)
        return v
    }

    func updateUIView(_ v: WKWebView, context: Context) {
        if let l = context.coordinator.loaded, l.0 == url, l.1 == reload { return }
        context.coordinator.loaded = (url, reload)
        var req = URLRequest(url: url)
        for (k, val) in headers { req.setValue(val, forHTTPHeaderField: k) }
        v.load(req)
    }
}
