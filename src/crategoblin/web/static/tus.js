// One tus PATCH with byte-by-byte progress (fetch cannot report upload progress, so a
// slow first chunk on a phone looked stuck at 0%). Resolves with the new offset; rejects
// with e.signIn when the sign-in in front of the app has lapsed (a redirect to its login
// page), so the page can say so instead of retrying silently.
window.cgPatch = function (url, at, blob, onBytes) {
  return new Promise(function (resolve, reject) {
    var x = new XMLHttpRequest();
    x.open("PATCH", url);
    x.setRequestHeader("Tus-Resumable", "1.0.0");
    x.setRequestHeader("Content-Type", "application/offset+octet-stream");
    x.setRequestHeader("Upload-Offset", String(at));
    x.timeout = (window.CHUNK_TIMEOUT_S || 120) * 1000;  // a stuck request is retried
    if (x.upload && onBytes) x.upload.onprogress = function (e) { onBytes(at + e.loaded); };
    x.onload = function () {
      var moved = x.responseURL && x.responseURL.indexOf(location.origin + "/files/") !== 0;
      if (moved || x.status === 401 || x.status === 403) {
        var e = new Error("signed out"); e.signIn = true; return reject(e);
      }
      if (x.status === 204) return resolve(Number(x.getResponseHeader("Upload-Offset")));
      var err = new Error("upload failed (" + x.status + ")"); err.status = x.status;
      reject(err);
    };
    // a lapsed sign-in sends the request to a login page on another site, which the
    // browser reports as a plain network error: ask once more without following redirects
    x.onerror = function () {
      window.cgSignedOut(url).then(function (out) {
        var e = new Error(out ? "signed out" : "connection lost"); e.signIn = out; reject(e);
      });
    };
    x.ontimeout = function () { reject(new Error("timed out")); };
    x.send(blob);
  });
};
window.cgSignedOut = function (url) {
  return fetch(url, { method: "HEAD", headers: { "Tus-Resumable": "1.0.0" }, redirect: "manual",
                      cache: "no-store" })
    .then(function (r) { return r.type === "opaqueredirect" || r.status === 401 || r.status === 403; })
    .catch(function () { return false; });
};
window.cgSignIn = function () {
  return "Signed out: <a href='" + location.pathname + "'>sign in again</a>, then pick the clip again to resume";
};

// Before retrying a chunk: back off (1, 2, 4 … 30 s), but go at once when the phone is
// back online or the page is shown again (iOS stops a page that is hidden or locked, and
// the request it was sending dies with it).
window.cgRetryWait = function (tries) {
  return new Promise(function (go) {
    var done = false, ms = Math.min(30000, 1000 * Math.pow(2, Math.min(tries, 5)));
    function fire() {
      if (done) return;
      if (document.visibilityState === "hidden") return;  // wait until it is shown
      done = true; clearTimeout(t);
      window.removeEventListener("online", fire);
      document.removeEventListener("visibilitychange", fire);
      go();
    }
    var t = setTimeout(fire, ms);
    window.addEventListener("online", fire);
    document.addEventListener("visibilitychange", fire);
  });
};

// Keep the screen on while a video goes up, where the phone allows it.
(function () {
  var lock = null, want = false;
  function take() {
    if (!want || lock || !navigator.wakeLock || document.visibilityState !== "visible") return;
    navigator.wakeLock.request("screen").then(function (l) {
      lock = l; l.addEventListener("release", function () { lock = null; });
    }).catch(function () {});
  }
  document.addEventListener("visibilitychange", take);
  window.cgAwake = function (on) {
    want = on;
    if (on) take(); else if (lock) { lock.release().catch(function () {}); lock = null; }
  };
})();
