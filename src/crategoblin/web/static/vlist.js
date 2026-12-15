// A visit's (or Finds') list: the view switch (Value | Demand | Music | Crate order), the
// Music chips, the crate strip and the "new" toggle sort and filter the rows on the phone,
// with no trip to the box. The state lives in the URL (?by=&music=&crate=&only=), changed
// with replaceState: Back never replays a tap. Rows carry what each view needs as data-*
// (templates/_vrow.html); app.css shows the one hint and badge of the current view.
(function () {
 function init() {
  var box = document.getElementById("vlist");
  if (!box || box.dataset.ready) return;
  box.dataset.ready = "1";
  var finds = box.dataset.scope === "finds";
  var rowsBox = box.querySelector(".rows");
  var all = Array.prototype.slice.call(rowsBox.querySelectorAll("a.rec"));
  var empty = box.querySelector(".empty");
  var strip = document.getElementById("crates");
  var q = new URLSearchParams(location.search);
  var st = { by: q.get("by") || "value", music: q.get("music") || "all",
             crate: q.get("crate") || "", only: q.get("only") || "" };

  // a row without this number sorts last (-9, "no score"): NaN in a comparison would leave the
  // whole list in no particular order
  function num(el, k) { var n = parseFloat(el.dataset[k]); return isNaN(n) ? -9 : n; }
  function bar(el, c) { return (el.dataset.bar || "").indexOf(c) >= 0; }
  function tpl(name) {
    var t = box.querySelector("template.t-" + name);
    return t ? t.content.firstElementChild.cloneNode(true) : null;
  }
  function music() {
    var foryou = box.dataset.foryou === "1";
    return {
      all: { key: function (e) { return num(e, "keeper") + (foryou && num(e, "foryou") > -9 ? 0.3 * num(e, "foryou") : 0); },
             bar: function (e) { return bar(e, "k"); }, hint: "music" },
      essentials: { key: function (e) { return num(e, "keeper"); }, only: function (e) { return bar(e, "k"); }, hint: "music" },
      top: { key: function (e) { return num(e, "listen"); }, only: function (e) { return num(e, "listen") > -9; },
             bar: function (e) { return bar(e, "t"); }, hint: "top" },
      gems: { key: function (e) { return num(e, "gem"); }, only: function (e) { return num(e, "gem") > -9; }, hint: "gem", badge: "gem" },
      foryou: { key: function (e) { return num(e, "foryou"); }, only: function (e) { return num(e, "foryou") > -9; }, hint: "foryou",
                none: foryou ? "empty" : "empty-foryou" }
    }[st.music] || null;
  }
  function view() {
    if (st.by === "order") return { key: function (e) { return -(num(e, "n") * 1e5 + num(e, "t")); }, badge: "value" };
    if (st.by === "demand") return { key: function (e) { return num(e, "mw"); }, hint: "demand", badge: "demand",
      groups: [["quest", function (e) { return e.dataset.quest === "1"; }],
               ["hot", function (e) { return e.dataset.hot === "1" && e.dataset.quest !== "1"; }]] };
    // Shiny, Misprint, Promo: on the record first, then possible ones; nothing else
    if (st.by === "variants") return { key: function (e) { return num(e, "variant") * 1e6 + num(e, "value"); },
      only: function (e) { return num(e, "variant") > 0; }, hint: "variants", badge: "value" };
    if (st.by === "music") { var m = music(); m.badge = m.badge || "music"; return m; }
    return { key: function (e) { return (e.dataset.thin === "1" ? -1e6 : 0) + num(e, "value"); },
             bar: function (e) { return bar(e, "v"); }, badge: "value" };
  }

  function draw() {
    var v = view();
    box.setAttribute("data-by", st.by);
    box.setAttribute("data-hint", v.hint || "");
    box.setAttribute("data-badge", v.badge || "");
    Array.prototype.forEach.call(box.querySelectorAll("[data-by]"), function (b) {
      if (b.tagName === "BUTTON") b.setAttribute("aria-pressed", b.dataset.by === st.by ? "true" : "false");
    });
    var ob = box.querySelector('button[data-by="order"]');
    if (ob) ob.hidden = !st.crate;
    var vb = box.querySelector('button[data-by="variants"]');  // hidden when it would be empty
    if (vb) vb.hidden = st.by !== "variants" && !all.some(function (e) { return num(e, "variant") > 0; });
    var mc = box.querySelector(".mchips");
    mc.hidden = st.by !== "music";
    Array.prototype.forEach.call(mc.querySelectorAll("button"), function (b) {
      b.setAttribute("aria-pressed", b.dataset.music === st.music ? "true" : "false");
    });
    var newBtn = document.querySelector(".only-new");
    if (newBtn) newBtn.setAttribute("aria-pressed", st.only === "new" ? "true" : "false");
    if (strip) Array.prototype.forEach.call(strip.querySelectorAll("a.cchip[data-crate]"), function (a) {
      a.setAttribute("aria-current", a.dataset.crate === st.crate ? "true" : "false");
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-for-crate]"), function (d) {
      d.hidden = d.dataset.forCrate !== st.crate;
    });

    var keep = all.filter(function (e) {
      if (st.crate && e.dataset.crates.indexOf(" " + st.crate + " ") < 0) return false;
      if (st.only === "new" && e.dataset.new !== "1") return false;
      return !v.only || v.only(e);
    });
    keep.sort(function (a, b) { return v.key(b) - v.key(a); });
    var out = [];
    if (v.groups) {
      var used = {};
      v.groups.forEach(function (g) {
        var inG = keep.filter(function (e) { return !used[e.dataset.k] && g[1](e); });
        if (!inG.length) return;
        out.push(tpl("group-" + g[0]));
        inG.forEach(function (e) { used[e.dataset.k] = 1; out.push(e); });
      });
      var rest = keep.filter(function (e) { return !used[e.dataset.k]; });
      if (rest.length && !finds) { out.push(tpl("divider")); out = out.concat(rest); }
    } else if (v.bar) {
      var above = keep.filter(v.bar), below = keep.filter(function (e) { return !v.bar(e); });
      out = above.slice();
      if (below.length && !finds) { if (above.length) out.push(tpl("divider")); out = out.concat(below); }
    } else out = keep;
    rowsBox.replaceChildren.apply(rowsBox, out.filter(Boolean));
    var shown = out.filter(function (e) { return e && e.tagName === "A"; }).length;
    empty.hidden = shown > 0;
    if (!shown) {
      var t = box.querySelector("template.t-" + (v.none || "empty"));
      empty.textContent = t ? t.content.textContent : "";
    }
  }

  function save() {
    var u = new URL(location.href);
    ["by", "music", "crate", "only"].forEach(function (k) { u.searchParams.delete(k); });
    if (st.by !== "value") u.searchParams.set("by", st.by);
    if (st.by === "music" && st.music !== "all") u.searchParams.set("music", st.music);
    if (st.crate) u.searchParams.set("crate", st.crate);
    if (st.only) u.searchParams.set("only", st.only);
    history.replaceState(history.state, "", u.pathname + u.search + u.hash);
    if (window.cgMarkTrail) window.cgMarkTrail();
  }
  function set(k, val) {
    st[k] = val;
    if (k === "crate" && !val && st.by === "order") st.by = "value";
    save();
    draw();
  }

  box.addEventListener("click", function (e) {
    var b = e.target.closest("button[data-by]");
    if (b) return set("by", b.dataset.by);
    var m = e.target.closest("button[data-music]");
    if (m) return set("music", m.dataset.music);
  });
  window.cgListSet = function (k, val) { if (box.isConnected) set(k, val); };
  window.cgListState = st;
  draw();
 }
  // the crate strip is re-drawn by its poller: listen on the document, once
  if (!window.cgListClicks) {
    window.cgListClicks = true;
    document.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest("#crates a.cchip[data-crate]");
      if (a && window.cgListSet && document.getElementById("vlist")) {
        e.preventDefault();
        var cur = (window.cgListState || {}).crate || "";
        return window.cgListSet("crate", a.dataset.crate === cur ? "" : a.dataset.crate);
      }
      var n = e.target.closest && e.target.closest(".only-new");
      if (n && window.cgListSet) window.cgListSet("only", (window.cgListState || {}).only ? "" : "new");
    }, true);  // before nav.js turns the chip's link into a page visit
  }
  // a crate finished while the visit is open: its records join the list
  window.cgListReload = function () {
    var holder = document.getElementById("vlist-box");
    if (!holder || !holder.dataset.url) return;
    var st = window.cgListState || {};
    fetch(holder.dataset.url, { cache: "no-store", credentials: "same-origin" }).then(function (r) {
      return r.ok ? r.text() : null;
    }).then(function (html) {
      if (html == null || !holder.isConnected) return;
      holder.innerHTML = html;
      init();
      if (window.cgListSet) ["by", "music", "crate", "only"].forEach(function (k) {
        if (st[k] && st[k] !== window.cgListState[k]) window.cgListSet(k, st[k]);
      });
    });
  };
  init();
})();
