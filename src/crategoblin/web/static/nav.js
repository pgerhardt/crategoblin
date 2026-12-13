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
        if (push) history.pushState({ cg: 1, swapped: 1 }, "", to);
        else history.replaceState({ cg: 1, swapped: 1 }, "", to);
        shown = pathOf(to);
        after(to);
      });
    }).catch(function () { plain(url); });
  }
  window.cgGo = function (url) {
    if (live() || away()) return go(url, null, true);
    plain(url);
  };

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target || a.hasAttribute("download") || a.hasAttribute("data-no-nav")) return;
    var href = a.getAttribute("href");
    if (!href || href.charAt(0) === "#" || !pageUrl(a.href)) return;
    if (!live() && !away()) return;  // nothing to keep alive: a plain link
    e.preventDefault();
    go(a.href, null, true);
  });

  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || !live() && !away()) return;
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
