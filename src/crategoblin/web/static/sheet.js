// A record's sheet over the list it was opened from (visit, Finds, Dig). It has its own
// URL (#rec=JOB/T, and /r/... links that land here); < > step through the list as it is
// shown ("3 of 8"); closing (✕, swipe down, tap outside, Esc) leaves the list as it was
// and is not Back. Right / Wrong / Hold save the same verdicts as Review.
(function () {
  if (window.cgSheet) return;  // once per page load: nav.js may run page scripts again
  var box = document.getElementById("sheet");
  if (!box) return;
  var panel = box.querySelector(".sheet-panel"), body = box.querySelector(".sheet-body");
  var count = box.querySelector(".sheet-count"), prev = box.querySelector(".sheet-prev"),
    next = box.querySelector(".sheet-next");
  var list = [], at = -1, ask = 0;

  function shown(a) { return a.offsetParent !== null; }
  function rowsOf(a) {
    var holder = a.closest(".rows, .vlist, main") || document;
    return Array.prototype.filter.call(holder.querySelectorAll("a.rec[data-sheet]"), shown);
  }
  function hashOf(url) {
    var u = new URL(url, location.href);
    return "#rec=" + u.pathname.split("/")[2] + "/" + u.searchParams.get("t");
  }
  function setHash(h) {
    var u = location.pathname + location.search + (h || "");
    history.replaceState(history.state, "", u);
    if (window.cgMarkTrail) window.cgMarkTrail();
  }
  function step() {
    var many = list.length > 1 && at >= 0;
    count.textContent = at >= 0 && list.length ? (at + 1) + " of " + list.length : "";
    prev.disabled = !many || at === 0;
    next.disabled = !many || at === list.length - 1;
  }
  function load(url, focus) {
    var mine = ++ask;
    body.setAttribute("aria-busy", "true");
    fetch(url, { credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw r;
      return r.text();
    }).then(function (html) {
      if (mine !== ask) return;
      body.innerHTML = html;
      body.removeAttribute("aria-busy");
      panel.scrollTop = 0;
      if (window.cgLoadRec) window.cgLoadRec(body);
      var sh = body.querySelector(".sh");
      if (sh && window.cgIsIt) window.cgIsIt(sh, function () { return sh.dataset.v === "0"; });
      var q = focus && body.querySelector(".sh-fix [name=correction]");
      if (q) { q.scrollIntoView({ block: "center" }); q.focus({ preventScroll: true }); }
    }).catch(function () {
      if (mine !== ask) return;
      body.innerHTML = '<p class="quiet">Could not load this record. Check the connection and try again.</p>';
      body.removeAttribute("aria-busy");
    });
  }
  // Fix match (fixmatch.js): the record the owner picked, shown at once
  window.cgSheetReload = function (job, rkey, focus) {
    if (!box.hidden) load("/jobs/" + job + "/sheet?t=" + rkey, focus);
  };
  function show(url) {
    box.hidden = false;
    document.body.classList.add("sheet-open");
    setHash(hashOf(url));
    step();
    load(url);
  }
  function openRow(a) {
    list = rowsOf(a);
    at = list.indexOf(a);
    show(a.dataset.sheet);
  }
  function go(d) {
    if (at < 0 || !list[at + d]) return;
    at += d;
    list[at].scrollIntoView({ block: "nearest" });
    show(list[at].dataset.sheet);
  }
  function close() {
    if (box.hidden) return;
    ask++;
    box.hidden = true;
    body.innerHTML = "";
    document.body.classList.remove("sheet-open");
    list = []; at = -1;
    if (location.hash.indexOf("#rec=") === 0) setHash("");
  }
  // a link with its own URL: #rec=JOB/T
  function fromHash() {
    var m = /^#rec=([0-9a-f]+)\/([0-9.]+)$/.exec(location.hash);
    if (!m) return;
    var url = "/jobs/" + m[1] + "/sheet?t=" + m[2];
    var a = document.querySelector('a.rec[data-sheet="' + url + '"]');
    if (a) return openRow(a);
    list = []; at = -1;
    show(url);
  }
  window.cgSheet = { openRow: openRow, close: close, fromHash: fromHash };

  // before nav.js (document) and the list's own handlers: a row opens its sheet
  window.addEventListener("click", function (e) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest("a.rec[data-sheet], a[data-sheet-open]");
    if (!a || box.contains(a)) return;
    e.preventDefault();
    e.stopPropagation();
    if (a.hasAttribute("data-sheet-open")) { list = []; at = -1; return show(a.dataset.sheetOpen); }
    openRow(a);
  }, true);
  box.querySelector(".sheet-close").addEventListener("click", close);
  box.querySelector(".sheet-back").addEventListener("click", close);
  prev.addEventListener("click", function () { go(-1); });
  next.addEventListener("click", function () { go(1); });
  document.addEventListener("keydown", function (e) {
    if (box.hidden) return;
    if (e.key === "Escape") close();
    else if (e.key === "ArrowLeft" && !/INPUT|TEXTAREA/.test(e.target.tagName)) go(-1);
    else if (e.key === "ArrowRight" && !/INPUT|TEXTAREA/.test(e.target.tagName)) go(1);
  });
  // swipe down on the grip or header (or on the content when it is scrolled to the top)
  var y0 = null;
  panel.addEventListener("touchstart", function (e) {
    var top = e.target.closest(".sheet-top") || panel.scrollTop <= 0;
    y0 = top ? e.touches[0].clientY : null;
  }, { passive: true });
  panel.addEventListener("touchmove", function (e) {
    if (y0 === null) return;
    var dy = e.touches[0].clientY - y0;
    panel.style.transform = dy > 0 ? "translateY(" + dy + "px)" : "";
  }, { passive: true });
  panel.addEventListener("touchend", function (e) {
    if (y0 === null) return;
    var dy = e.changedTouches[0].clientY - y0;
    y0 = null;
    panel.style.transform = "";
    if (dy > 90) close();
  });
  // a page swap (nav.js) or leaving for the old crate page closes it
  document.addEventListener("cg:swap", function () {
    ask++; box.hidden = true; body.innerHTML = ""; list = []; at = -1;
    document.body.classList.remove("sheet-open");
    fromHash();
  });
  body.addEventListener("click", function (e) {
    if (e.target.closest("[data-sheet-leave]")) close();
    var st = e.target.closest(".sh-story");  // why it's interesting: two lines, tap for all
    if (st && !e.target.closest("a")) st.classList.toggle("open");
  });

  // "Is it this?" Yes: the record is named, as from Fix match; tapping Wrong again clears it
  body.addEventListener("click", function (e) {
    var b = e.target.closest(".sh-isit .rv-yes");
    if (!b) return;
    var sh = b.closest(".sh"), note = sh.querySelector(".sh-saved");
    b.disabled = true;
    fetch("/jobs/" + sh.dataset.job + "/rate", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: "rkey=" + encodeURIComponent(sh.dataset.rkey) +
        "&verdict=-1&correction=" + encodeURIComponent(b.dataset.name) + "&pick=" + encodeURIComponent(b.dataset.ref)
    }).then(function (r) {
      if (!r.ok) throw r;
      note.textContent = "Named " + b.dataset.name.replace(" - ", " \u2013 ") + ".";
      // redrawn with the price looked up for it (a moment for a new one)
      setTimeout(function () { window.cgSheetReload(sh.dataset.job, sh.dataset.rkey); }, 1500);
    }).catch(function () { b.disabled = false; note.textContent = "Not saved: no connection? Tap it again."; });
  });

  // Right / Wrong / Hold: tap to set, tap again to clear; Wrong shows the fix fields
  function send(sh, v, correction) {
    var data = "rkey=" + encodeURIComponent(sh.dataset.rkey) + "&verdict=" + v;
    if (correction) data += "&correction=" + encodeURIComponent(correction);
    var pick = sh.querySelector(".sh-fix [name=pick]");
    if (v === -1 && pick && pick.value) data += "&pick=" + encodeURIComponent(pick.value);
    return fetch("/jobs/" + sh.dataset.job + "/rate", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: data
    }).then(function (r) { if (!r.ok) throw r; });
  }
  function mark(sh, v) {
    sh.dataset.v = String(v);
    sh.querySelectorAll(".rv-btns button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(Number(b.dataset.v) === v));
    });
    sh.querySelectorAll(".sh-fix, .sh-unknown, .sh-unknown-done").forEach(function (f) {
      f.hidden = v !== -1;
    });
  }
  body.addEventListener("click", function (e) {
    var b = e.target.closest(".rv-btns button");
    if (!b) return;
    var sh = b.closest(".sh"), was = Number(sh.dataset.v), note = sh.querySelector(".sh-saved");
    var v = b.getAttribute("aria-pressed") === "true" ? 0 : Number(b.dataset.v);
    mark(sh, v);
    send(sh, v, v === -1 ? sh.querySelector(".sh-fix [name=correction]").value : "").then(function () {
      note.textContent = v === 0 ? "Cleared" : "Saved";
      // Wrong (or undoing it) changes what may be shown as fact: redraw, then the search
      if (v === -1 || was === -1) {
        window.cgSheetReload(sh.dataset.job, sh.dataset.rkey, v === -1);
      }
    }).catch(function () {
      mark(sh, was);
      note.textContent = "Not saved: no connection? Tap again.";
    });
  });
  body.addEventListener("submit", function (e) {
    var f = e.target, sh = f.closest(".sh");
    if (!sh) return;
    e.preventDefault();
    e.stopPropagation();
    var note = sh.querySelector(".sh-saved");
    if (f.classList.contains("sh-mark")) {  // a pressing choice or a missed-value flag
      fetch(f.action, { method: "POST", credentials: "same-origin", body: new URLSearchParams(new FormData(f)) })
        .then(function (r) {
          if (!r.ok) throw r;
          note.textContent = "Saved";
          if (f.classList.contains("sh-buy")) {  // the list behind: greyed until it is next loaded
            var own = !f.querySelector("[name=undo]");
            document.querySelectorAll('a.rec[data-sheet="/jobs/' + sh.dataset.job + "/sheet?t=" + sh.dataset.rkey + '"]').forEach(function (a) {
              a.classList.toggle("bought", own);
            });
          }
          window.cgSheetReload(sh.dataset.job, sh.dataset.rkey, false);
        }).catch(function () { note.textContent = "Not saved: no connection? Tap again."; });
      return;
    }
    if (f.classList.contains("sh-fix")) {
      send(sh, -1, f.querySelector("[name=correction]").value).then(function () { note.textContent = "Saved"; })
        .catch(function () { note.textContent = "Not saved: tap Save again."; });
      return;
    }
    fetch(f.action, { method: "POST", credentials: "same-origin", body: new URLSearchParams(new FormData(f)) })
      .then(function (r) {
        if (!r.ok) throw r;
        var p = document.createElement("p");
        p.className = "quiet";
        p.innerHTML = '<a href="/unknown">Saved as an unknown cover</a>';
        f.replaceWith(p);
      }).catch(function () { note.textContent = "Not saved: mark it Wrong first, then try again."; });
  }, true);

  // a link to another record of the page already open: only the hash changes
  window.addEventListener("hashchange", fromHash);
  fromHash();
})();
