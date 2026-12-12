// crategoblin service worker: shows alerts and opens the crate when one is tapped.
self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (e) { e.waitUntil(self.clients.claim()); });
self.addEventListener("push", function (e) {
  var m = {};
  try { m = e.data ? e.data.json() : {}; } catch (err) { m = { title: "crategoblin" }; }
  e.waitUntil(self.registration.showNotification(m.title || "crategoblin", {
    body: m.body || "", icon: "/static/icon-192.png", badge: "/static/icon-192.png",
    data: { url: m.url || "/" }, tag: m.url || "cg"
  }));
});
self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  e.waitUntil(self.clients.openWindow(e.notification.data && e.notification.data.url || "/"));
});
