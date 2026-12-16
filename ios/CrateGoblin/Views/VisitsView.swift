import SwiftUI
import WebKit

/// A page of the web app (Visits, Finds, Review) as a tab of the app. The web app's own tab
/// bar is hidden here: the app's tab bar does that job. Pull down to reload.
struct WebTab: View {
    let path: String
    var home = 0  // goes up when the tab is tapped: back to `path` if another page is open
    @EnvironmentObject var settings: Settings

    var body: some View {
        if let url = API.shared.pageURL(path) {
            WebPage(url: url, headers: settings.authHeaders, home: home)
        } else {
            Text("Set the box address in Settings").foregroundStyle(.secondary)
        }
    }
}

struct WebPage: UIViewRepresentable {
    let url: URL
    let headers: [String: String]
    var home = 0

    /// hides the web app's bottom tab bar inside the app
    static let css = "nav.tabs{display:none!important} body.tabbed{padding-bottom:0!important}"

    @MainActor final class Coordinator: NSObject, WKUIDelegate, WKNavigationDelegate {
        var loaded: URL?
        var home = 0

        /// a link that wants a new page: the box's own opens here, any other in Safari
        func webView(_ v: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = action.request.url {
                if url.host == loaded?.host { v.load(action.request) } else { UIApplication.shared.open(url) }
            }
            return nil
        }

        /// Discogs, Spotify and the like open in Safari, so this tab stays where it was
        /// (the async form: its signature cannot drift from the SDK's and silently not run)
        func webView(_ v: WKWebView, decidePolicyFor action: WKNavigationAction) async
            -> WKNavigationActionPolicy {
            if let url = action.request.url, let host = url.host, host != loaded?.host,
               action.targetFrame?.isMainFrame == true,
               host == "discogs.com" || host.hasSuffix(".discogs.com") || host.hasSuffix("spotify.com")
                || host.hasSuffix("wikipedia.org") || host.hasSuffix("apple.com") {
                _ = await UIApplication.shared.open(url)
                return .cancel
            }
            return .allow
        }
    }
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        let js = "var s=document.createElement('style');s.textContent='\(Self.css)';"
            + "document.documentElement.appendChild(s);"
        config.userContentController.addUserScript(
            WKUserScript(source: js, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        let v = WKWebView(frame: .zero, configuration: config)
        v.allowsBackForwardNavigationGestures = true
        v.uiDelegate = context.coordinator
        v.navigationDelegate = context.coordinator
        v.scrollView.refreshControl = UIRefreshControl()
        v.scrollView.refreshControl?.addAction(UIAction { [weak v] _ in
            v?.reload()
            v?.scrollView.refreshControl?.endRefreshing()
        }, for: .valueChanged)
        return v
    }

    func updateUIView(_ v: WKWebView, context: Context) {
        let c = context.coordinator
        let again = c.home != home && v.url?.path != url.path
        c.home = home
        if c.loaded == url && !again { return }
        c.loaded = url
        var req = URLRequest(url: url)
        for (k, val) in headers { req.setValue(val, forHTTPHeaderField: k) }
        v.load(req)
    }
}
