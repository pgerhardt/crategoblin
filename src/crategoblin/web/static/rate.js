// Thumbs up / down on a record: tap to set, tap again to clear, the other to switch.
(function () {
  if (window.cgRateOn) return;  // once per page load: nav.js may run this again
  window.cgRateOn = true;
  document.addEventListener("click", function (e) {
    var job = location.pathname.split("/")[2];
    var b = e.target.closest(".rate button");
    if (!b) return;
    var box = b.parentNode, on = b.getAttribute("aria-pressed") === "true";
    var v = on ? 0 : Number(b.dataset.v);
    box.querySelectorAll("button").forEach(function (x) {
      x.setAttribute("aria-pressed", String(Number(x.dataset.v) === v));
    });
    fetch("/jobs/" + job + "/rate", { method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: "rkey=" + encodeURIComponent(box.dataset.rkey) + "&verdict=" + v
    }).then(function (r) { if (!r.ok) throw r; }).catch(function () {
      box.querySelectorAll("button").forEach(function (x) {   // not saved: put it back
        x.setAttribute("aria-pressed", String(on && x === b));
      });
    });
  });
})();
