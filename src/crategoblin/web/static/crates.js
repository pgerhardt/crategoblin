// Keep a visit's crate list fresh while any crate is uploading or being worked on.
(function () {
  var box = document.getElementById("crates");
  if (!box) return;
  var every = 1000 * Number(box.dataset.every || 2);
  var timer = null;
  function tick() {
    timer = null;
    // a page swapped away (nav.js): stop, unless it is the sending page kept aside
    if (!box.isConnected) {
      if (box.closest("[data-cg-keep]")) schedule(every * 3);
      return;
    }
    fetch(box.dataset.url, { cache: "no-store" }).then(function (r) {
      var settled = r.headers.get("X-Settled");
      return r.text().then(function (html) {
        box.innerHTML = html;
        if (window.cgListState && window.cgListState.crate) {  // keep the chosen crate lit
          var on = box.querySelector('a.cchip[data-crate="' + window.cgListState.crate + '"]');
          if (on) on.setAttribute("aria-current", "true");
        }
        if (settled && !box.dataset.settled && window.cgListReload) window.cgListReload();
        if (settled) box.dataset.settled = "1"; else delete box.dataset.settled;
        if (!settled || window.cgUploading) schedule(every);
      });
    }).catch(function () { schedule(every * 3); });
  }
  function schedule(ms) { if (!timer) timer = setTimeout(tick, ms); }
  window.cgRefresh = function () { if (timer) { clearTimeout(timer); timer = null; } tick(); };
  if (!box.dataset.settled) schedule(every);
})();
