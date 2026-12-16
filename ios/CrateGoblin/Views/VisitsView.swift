import SafariServices
import SwiftUI
import WebKit

/// The tab's web view, so SwiftUI can show a Back button when there is a page to go back to.
@MainActor final class WebModel: ObservableObject {
    weak var view: WKWebView?
    @Published var canGoBack = false
    @Published var path = ""
    private var watches: [NSKeyValueObservation] = []

    func attach(_ v: WKWebView) {
        view = v
        watches = [
            v.observe(\.canGoBack, options: [.initial, .new]) { [weak self] v, _ in
                let can = v.canGoBack
                Task { @MainActor in self?.canGoBack = can }
            },
            v.observe(\.url, options: [.initial, .new]) { [weak self] v, _ in
                let path = v.url?.path ?? ""
                Task { @MainActor in self?.path = path }
            },
        ]
    }
}

/// A page of the web app (Visits, Finds, Review) as a tab of the app. The web app's own tab
/// bar is hidden here: the app's tab bar does that job. Pull down to reload.
struct WebTab: View {
    let path: String
    var home = 0  // goes up when the tab is tapped: back to `path` if another page is open
    @EnvironmentObject var settings: Settings
    @StateObject private var model = WebModel()

    var body: some View {
        if let url = API.shared.pageURL(path) {
            WebPage(url: url, headers: settings.authHeaders, home: home, model: model)
                .safeAreaInset(edge: .top, spacing: 0) {
                    // its own slim row, never over the page; not on the tab's start page
                    if model.canGoBack && model.path != url.path {
                        HStack {
                            Button { model.view?.goBack() } label: {
                                Label("Back", systemImage: "chevron.left")
                                    .font(.subheadline.bold())
                            }
                            Spacer()
                        }
                        .padding(.horizontal, 14).padding(.vertical, 8)
                        .background(.bar)
                    }
                }
        } else {
            Text("Set the box address in Settings").foregroundStyle(.secondary)
        }
    }
}

struct WebPage: UIViewRepresentable {
    let url: URL
    let headers: [String: String]
    var home = 0
    var model: WebModel?

    /// hides the web app's bottom tab bar inside the app
    /// and the page's own back arrow (the app shows Back above the page)
    static let css = "nav.tabs{display:none!important} body.tabbed{padding-bottom:0!important} "
        + "header.top a.back{display:none!important}"

    @MainActor final class Coordinator: NSObject, WKUIDelegate, WKNavigationDelegate {
        var loaded: URL?
        var home = 0

        /// a link that wants a new page: the box's own opens here, any other in a Safari sheet
        func webView(_ v: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = action.request.url {
                if url.host == loaded?.host { v.load(action.request) } else { Self.show(url, from: v) }
            }
            return nil
        }

        /// Any page that is not the box's (Discogs, Wikipedia, Spotify...) opens in a Safari
        /// sheet with Done and "open in Safari", so this tab stays where it was.
        /// (The async form: its signature cannot drift from the SDK's and silently not run.)
        func webView(_ v: WKWebView, decidePolicyFor action: WKNavigationAction) async
            -> WKNavigationActionPolicy {
            guard let url = action.request.url, action.targetFrame?.isMainFrame != false,
                  let scheme = url.scheme?.lowercased() else { return .allow }
            if scheme == "http" || scheme == "https" {
                if url.host == loaded?.host { return .allow }
                if url.host?.hasSuffix(".cloudflareaccess.com") == true { return .allow }  // sign-in
                Self.show(url, from: v)
                return .cancel
            }
            if scheme == "about" || scheme == "blob" || scheme == "data" { return .allow }
            _ = await UIApplication.shared.open(url)  // mailto:, tel:, spotify: and the like
            return .cancel
        }

        static func show(_ url: URL, from v: WKWebView) {
            var top = v.window?.rootViewController
            while let next = top?.presentedViewController { top = next }
            guard let top else { return UIApplication.shared.open(url) }
            let safari = SFSafariViewController(url: url)
            safari.dismissButtonStyle = .done
            top.present(safari, animated: true)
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
        model?.attach(v)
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
