// Keep uploads going while moving around the app. A page that sends a video
// (window.cgUploading) would stop sending if the browser left it, so while one is under
// way a tap on a link, a form sent or the back button swaps the page's content in
// place instead (fetch + history.pushState): the tab bar and the sending page stay
// alive. The sending page's own content is kept aside and put back as it was when it is
// visited again. With nothing being sent, links work as plain links. Anything this cannot
// do (an error, another site, not a page) falls back to a plain visit, where the
// leave-page warning still applies.
(function () {
  if (window.cgNav || !window.fetch || !window.history || !history.pushState || !window.DOMParser) return;
  var home = null;  // {path, main}: the page that is sending, kept while away from it
  var swapped = false;  // this page's content has been swapped at least once
  var shown = pathOf(location.href);  // the page whose content is shown
  var seen = {};    // scripts marked data-cg-once that have run already
  Array.prototype.forEach.call(document.querySelectorAll("script[data-cg-once]"), function (s) {
    seen[s.textContent] = true;
  });

  function busy() { return !!window.cgUploading; }
  // while the crate player plays, pages are swapped in place too, so the music goes on
  function live() { return busy() || !!window.cgPlaying; }
  function main() { return document.querySelector("main"); }
  function pathOf(url) { var u = new URL(url, location.href); return u.pathname + u.search; }
  function away() { return !!home && main() !== home.main; }

  var NOT_PAGES = /^\/(static|art|files|push|places|lookup|sw\.js|manifest)|\/(frame|still|thumb|labelimg|progress|crates|rate|rerun|preview|favorite|story)(\/|$)/;
  function pageUrl(url) {
    var u = new URL(url, location.href);
    return u.origin === location.origin && !NOT_PAGES.test(u.pathname);
  }

  function plain(url) { location.href = url; }

  // ---- Tabs, trails and back ----------------------------------------------------------
  // The highlighted tab is the tab the person is in (not the section a URL belongs to);
  // each tab remembers the last page seen in it (its trail); ‹ goes back to where the
  // person came from when that was a page of this app in this session, and otherwise to
  // the top of the current tab. Kept in history.state ({cgTab, cgN}: the tab, and how
  // many in-app pages lie behind this one) and in sessionStorage (trails, and the
  // tab and depth handed to the next plain page load).
  var TOPS = { dig: "/", finds: "/finds", review: "/review", visits: "/visits" };
  (function () {  // the tabs' own links say where each tab starts ([web] home moves Dig)
    var nav = document.querySelector("nav.tabs");
    if (nav) Array.prototype.forEach.call(nav.querySelectorAll("a[data-tab]"), function (a) {
      TOPS[a.getAttribute("data-tab")] = a.getAttribute("href");
    });
  })();
  function ssGet(k) { try { return window.sessionStorage.getItem(k); } catch (e) { return null; } }
  function ssSet(k, v) { try { window.sessionStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function serverTab() { return document.body.getAttribute("data-tab") || null; }
  function state(more) {
    history.replaceState(Object.assign({}, history.state || {}, { cg: 1 }, more || {}), "");
  }
  var cur = { tab: null, n: 0 };
  var next = null;  // {tab, n} for the page being opened in place

  function mark() {  // remember and show the tab the person is in
    if (!cur.tab) cur.tab = serverTab() || ssGet("cgTab");
    state({ cgTab: cur.tab, cgN: cur.n });
    if (cur.tab) { ssSet("cgTrail:" + cur.tab, pathOf(location.href)); ssSet("cgTab", cur.tab); }
    var nav = document.querySelector("nav.tabs");
    if (nav && cur.tab) Array.prototype.forEach.call(nav.querySelectorAll("a[data-tab]"), function (a) {
      if (a.getAttribute("data-tab") === cur.tab) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  }
  function fromState() {
    var st = history.state || {};
    if (st.cgTab) { cur = { tab: st.cgTab, n: st.cgN || 0 }; return true; }
    return false;
  }
  // a page that starts its tab afresh (the Visits list after End visit): that tab lights up,
  // nothing lies behind it, and its one-time message is not shown again
  function fresh() {
    var el = document.querySelector("main [data-fresh]");
    if (!el) return;
    cur = { tab: el.getAttribute("data-fresh"), n: 0 };
    el.removeAttribute("data-fresh");
    history.replaceState(history.state, "", location.pathname);
    shown = pathOf(location.href);
  }
  (function arrive() {  // a page loaded in full: from the history, a link in the app, or cold
    if (fromState()) return mark();
    var p = null;
    try { p = JSON.parse(ssGet("cgPending") || "null"); } catch (e) { p = null; }
    ssSet("cgPending", "");
    var inApp = document.referrer && new URL(document.referrer).origin === location.origin;
    if (p && inApp && Date.now() - p.at < 20000) cur = { tab: p.tab || serverTab(), n: p.n };
    else cur = { tab: serverTab(), n: 0 };  // cold: a push alert, a shared link, typed
    fresh();
    mark();
  })();
  window.addEventListener("pageshow", function (e) {
    if (!e.persisted) return;
    // a live visit kept by the browser may have ended since: ask again
    if (document.querySelector("[data-live], #start")) return location.reload();
    if (fromState()) mark();
  });

  function saveScroll() { state({ sy: window.scrollY }); }
  // open `url` as the next page in tab `tab`
  function open(url, tab) {
    // a tab tapped starts afresh in that tab: its ‹ goes to the tab's top, not to the other tab
    var to = { tab: tab || cur.tab, n: tab ? 0 : cur.n + 1 };
    saveScroll();
    if (live() || away()) { next = to; return go(url, null, true); }
    ssSet("cgPending", JSON.stringify({ tab: to.tab, n: to.n, at: Date.now() }));
    plain(url);
  }
  window.cgOpen = open;
  // a page changed its own URL in place (a view or a filter): the tab's trail follows
  window.cgMarkTrail = function () { if (cur.tab) ssSet("cgTrail:" + cur.tab, pathOf(location.href)); };

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var t = e.target.closest && e.target.closest("nav.tabs a[data-tab], a.back");
    if (!t) return;
    e.preventDefault();
    e.stopPropagation();
    if (t.classList.contains("back")) {
      // a page whose ‹ has one place to go, wherever the person came from
      if (t.hasAttribute("data-up")) return open(t.getAttribute("href"), t.getAttribute("data-up"));
      if (cur.n > 0) return history.back();
      return open(TOPS[cur.tab] || t.getAttribute("href") || "/", cur.tab);
    }
    var tab = t.getAttribute("data-tab");
    if (tab === cur.tab) {  // the current tab again: its top screen, scrolled to the top
      if (pathOf(location.href) === TOPS[tab]) return window.scrollTo(0, 0);
      return open(TOPS[tab], tab);
    }
    // Visits and Review open at their start, never on the page left open there (pmg,
    // 2026-12-15: "I can't view my three different spots by tapping visits")
    open(tab !== "visits" && tab !== "review" && ssGet("cgTrail:" + tab) || TOPS[tab], tab);
  }, true);

  function setFrame(title, cls, nav) {
    document.title = title;
    document.body.className = cls;
    var cur = document.querySelector("nav.tabs");
    if (cur && nav) cur.replaceWith(nav);
    else if (cur) cur.remove();
    else if (nav) main().after(nav);
  }

  // put the content of the page `html` in place of the current page's
  function swap(html) {
    var doc = new DOMParser().parseFromString(html, "text/html");
    var next = doc.querySelector("main");
    if (!next) return false;
    swapped = true;
    main().replaceWith(document.adoptNode(next));
    var nnav = doc.querySelector("nav.tabs");
    setFrame(doc.title, doc.body.className, nnav && document.adoptNode(nnav));
    // run the new page's own scripts (inline ones are not run when inserted)
    Array.prototype.forEach.call(document.querySelectorAll("body > script[data-cg-page]"),
      function (s) { s.remove(); });
    Array.prototype.forEach.call(doc.querySelectorAll("body > script"), function (s) {
      var text = s.textContent;
      if (s.hasAttribute("data-cg-once") && seen[text]) return;
      if (s.hasAttribute("data-cg-once")) seen[text] = true;
      var n = document.createElement("script");
      n.textContent = text;
      n.setAttribute("data-cg-page", "");
      document.body.appendChild(n);
    });
    return true;
  }

  // The sending page again, in its fresh version `doc` (or as it was left, without one).
  // Its parts that the sender works with (the clip picker, the queue of clips, the 45s
  // switch, the crate list) stay the very same elements, so the upload going on shows
  // there and the page's scripts are not run again; the rest is the fresh version.
  var KEEP = "label.record, label.kind45, #queue, #stay, #crates, label.pick";
  function restore(doc) {
    swapped = true;
    var next = doc && doc.querySelector("main");
    if (next) {
      var old = {};
      Array.prototype.forEach.call(home.main.querySelectorAll(KEEP), function (el) {
        old[KEEP.split(", ").find(function (sel) { return el.matches(sel); })] = el;
      });
      Array.prototype.forEach.call(next.querySelectorAll(KEEP), function (el) {
        var sel = KEEP.split(", ").find(function (q) { return el.matches(q); });
        if (old[sel]) el.replaceWith(old[sel]);
      });
      home.main.replaceChildren.apply(home.main, Array.prototype.slice.call(
        document.adoptNode(next).childNodes));
      var nnav = doc.querySelector("nav.tabs");
      home.title = doc.title; home.cls = doc.body.className;
      home.nav = nnav ? document.adoptNode(nnav) : null;
    }
    if (main() !== home.main) main().replaceWith(home.main);
    setFrame(home.title, home.cls, home.nav && home.nav.cloneNode(true));
    window.cgRefresh = home.refresh;
    if (window.cgRefresh) window.cgRefresh();
  }

  function after(url) {
    var h = new URL(url, location.href).hash;
    var el = h && document.getElementById(decodeURIComponent(h.slice(1)));
    if (el) el.scrollIntoView(); else window.scrollTo(0, 0);
  }

  // leaving the sending page: keep it aside (once it has finished sending, a visit
  // to it loads it afresh)
  function keep() {
    var cur = main();
    if (!busy() && home) { home.main.removeAttribute("data-cg-keep"); home = null; }
    if (!home && busy()) {
      var nav = document.querySelector("nav.tabs");
      cur.setAttribute("data-cg-keep", "");  // its polling keeps going (crates.js)
      home = { path: pathOf(location.href), main: cur, title: document.title,
               cls: document.body.className, nav: nav ? nav.cloneNode(true) : null,
               refresh: window.cgRefresh };
    }
  }

  function go(url, opts, push) {
    keep();
    return fetch(url, Object.assign({ credentials: "same-origin" }, opts || {})).then(function (r) {
      var type = r.headers.get("Content-Type") || "";
      if (!r.ok || r.type === "opaqueredirect" || !pageUrl(r.url) || type.indexOf("text/html") < 0) {
        throw new Error("not a page");
      }
      return r.text().then(function (html) {
        var to = r.url || url;
        if (new URL(url, location.href).hash && !new URL(to).hash) to += new URL(url, location.href).hash;
        var doc = home && pathOf(to) === home.path &&
          new DOMParser().parseFromString(html, "text/html");
        if (doc && doc.querySelector("main #file")) restore(doc);  // the sending page
        else {
          // the sending page has gone (its visit ended): the upload goes on unseen, and
          // shows in the crate lists
          if (doc) { home.main.removeAttribute("data-cg-keep"); home.path = null; }
          if (!swap(html)) throw new Error("no content");
        }
        var back = !push && history.state && history.state.cgTab ? history.state : null;
        if (push) {
          var n = next || { tab: cur.tab, n: cur.n + 1 };
          history.pushState({ cg: 1, swapped: 1, cgTab: n.tab, cgN: n.n }, "", to);
          cur = { tab: n.tab, n: n.n };
        } else {
          history.replaceState(Object.assign({}, back || {}, { cg: 1, swapped: 1 }), "", to);
          if (back) cur = { tab: back.cgTab, n: back.cgN || 0 };
        }
        next = null;
        shown = pathOf(to);
        fresh();
        mark();
        if (back && back.sy != null) window.scrollTo(0, back.sy); else after(to);
        document.dispatchEvent(new Event("cg:swap"));  // e.g. a record's sheet (sheet.js)
      });
    }).catch(function () { plain(url); });
  }
  window.cgGo = function (url) {
    if (live() || away()) return go(url, null, true);
    plain(url);
  };

  // the iPhone app's web view drops a link that wants a new page (target=_blank): there it
  // opens in place, and a swipe from the left edge comes back
  var inApp = /iPhone|iPad/.test(navigator.userAgent) && !/Safari\//.test(navigator.userAgent) && !navigator.standalone;
  // it hides the page's tab bar for its own: what keeps clear of the bar then keeps clear of nothing
  if (inApp) document.documentElement.style.setProperty("--tabs", "0px");
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest("a[href]");
    if (a && inApp && a.target === "_blank") { e.preventDefault(); location.href = a.href; return; }
    if (!a || a.target || a.hasAttribute("download") || a.hasAttribute("data-no-nav")) return;
    var href = a.getAttribute("href");
    if (!href || href.charAt(0) === "#" || !pageUrl(a.href)) return;
    e.preventDefault();
    open(a.href);
  });

  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented) return;
    saveScroll();
    ssSet("cgPending", JSON.stringify({ tab: cur.tab, n: cur.n + 1, at: Date.now() }));
    if (!live() && !away()) return;
    next = { tab: cur.tab, n: cur.n + 1 };
    if (f.hasAttribute("data-no-nav") || f.querySelector("input[type=file]")) return;
    var action = f.getAttribute("action") || location.href;
    if (!pageUrl(action)) return;
    e.preventDefault();
    var data = new URLSearchParams(new FormData(f));
    if ((f.getAttribute("method") || "get").toLowerCase() === "post") {
      go(new URL(action, location.href).href, { method: "POST", body: data,
        headers: { "Content-Type": "application/x-www-form-urlencoded" } }, true);
    } else {
      var u = new URL(action, location.href);
      u.search = data.toString();
      go(u.href, null, true);
    }
  });

  window.addEventListener("popstate", function () {
    if (!swapped && !live()) return;  // history of plain page loads: the browser's own
    if (pathOf(location.href) === shown) return;  // the same page, another #place on it
    go(location.href, null, false);
  });
  history.replaceState(Object.assign({}, history.state || {}, { cg: 1 }), "");
  window.cgNav = true;
})();
