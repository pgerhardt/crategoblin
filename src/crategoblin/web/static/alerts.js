// Phone alerts for good finds. Registers the service worker, and on the Record tab
// offers to turn alerts on (iPhone: only from the Home Screen app, iOS 16.4+).
(function () {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js").catch(function () {});
  var box = document.getElementById("alerts");
  if (!box || !("PushManager" in window)) {
    if (box && /iPhone|iPad/.test(navigator.userAgent) && !navigator.standalone) {
      box.hidden = false;
      box.textContent = "For alerts on good finds: Share › Add to Home Screen, then open crategoblin from there.";
    }
    return;
  }
  function key(b64) {
    var s = atob((b64 + "===".slice((b64.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(s, function (c) { return c.charCodeAt(0); });
  }
  Promise.all([fetch("/push/key").then(function (r) { return r.json(); }),
               navigator.serviceWorker.ready]).then(function (x) {
    var info = x[0], reg = x[1];
    if (!info.on) return;
    return reg.pushManager.getSubscription().then(function (sub) {
      if (sub && Notification.permission === "granted") return;
      var b = document.createElement("button");
      b.className = "ghost"; b.type = "button";
      b.textContent = box.dataset.words || "Turn on alerts on this phone";
      box.textContent = ""; box.appendChild(b); box.hidden = false;
      b.addEventListener("click", function () {
        Notification.requestPermission().then(function (p) {
          if (p !== "granted") { box.textContent = "Alerts are off (allow them in Settings)."; return; }
          return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key(info.key) })
            .then(function (s) {
              return fetch("/push/subscribe", { method: "POST", body: JSON.stringify(s),
                headers: { "Content-Type": "application/json" } });
            }).then(function (r) {
              box.textContent = r.ok ? "Alerts on for this phone." : "Could not turn alerts on.";
              if (r.ok && /\/settings/.test(location.pathname)) location.reload();
            });
        });
      });
    });
  }).catch(function () {});
})();
