import SwiftUI
import WebKit

/// A page of the web app (Visits, Finds, Review) as a tab of the app. The web app's own tab
/// bar is hidden here: the app's tab bar does that job. Pull down to reload.
struct WebTab: View {
    let path: String
    @EnvironmentObject var settings: Settings

    var body: some View {
        if let url = API.shared.pageURL(path) {
            WebPage(url: url, headers: settings.authHeaders)
        } else {
            Text("Set the box address in Settings").foregroundStyle(.secondary)
        }
    }
}

struct WebPage: UIViewRepresentable {
    let url: URL
    let headers: [String: String]

    /// hides the web app's bottom tab bar inside the app
    static let css = "nav.tabs{display:none!important} body.tabbed{padding-bottom:0!important}"

    final class Coordinator { var loaded: URL? }
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        let js = "var s=document.createElement('style');s.textContent='\(Self.css)';"
            + "document.documentElement.appendChild(s);"
        config.userContentController.addUserScript(
            WKUserScript(source: js, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        let v = WKWebView(frame: .zero, configuration: config)
        v.allowsBackForwardNavigationGestures = true
        v.scrollView.refreshControl = UIRefreshControl()
        v.scrollView.refreshControl?.addAction(UIAction { [weak v] _ in
            v?.reload()
            v?.scrollView.refreshControl?.endRefreshing()
        }, for: .valueChanged)
        return v
    }

    func updateUIView(_ v: WKWebView, context: Context) {
        if context.coordinator.loaded == url { return }
        context.coordinator.loaded = url
        var req = URLRequest(url: url)
        for (k, val) in headers { req.setValue(val, forHTTPHeaderField: k) }
        v.load(req)
    }
}
