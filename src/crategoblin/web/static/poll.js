// Refresh the progress block until the job is done, then open the results.
(function () {
  var box = document.getElementById("progress");
  if (!box) return;
  var every = 1000 * Number(box.dataset.every || 2);
  function tick() {
    if (!box.isConnected) return;  // swapped away (nav.js)
    fetch(box.dataset.url, { cache: "no-store" }).then(function (r) {
      var go = r.headers.get("X-Redirect");
      if (go) { if (window.cgGo) window.cgGo(go); else location.href = go; return; }
      return r.text().then(function (html) { box.innerHTML = html; setTimeout(tick, every); });
    }).catch(function () { setTimeout(tick, every * 2); });
  }
  setTimeout(tick, every);
})();
