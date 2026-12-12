// Resumable upload over the tus 1.0 protocol: create, then send fixed-size chunks.
// The upload URL is remembered per file, so picking the same video again resumes it.
(function () {
  var input = document.getElementById("file");
  var sub = document.getElementById("pick-sub");
  var fill = document.getElementById("fill");
  var CHUNK = window.CHUNK || 10 * 1024 * 1024;
  var FP_MB = window.FP_MB || 2;
  var H = { "Tus-Resumable": "1.0.0" };

  function key(f) { return "tus:" + [f.name, f.size, f.lastModified].join(":"); }
  function b64(s) { return btoa(unescape(encodeURIComponent(s))); }
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function show(done, total) {
    fill.parentNode.hidden = false;
    fill.style.width = (100 * done / total).toFixed(1) + "%";
    sub.textContent = "Uploading " + Math.floor(100 * done / total) + "%";
  }

  function create(f) {
    return fetch("/files", { method: "POST", headers: Object.assign({
      "Upload-Length": String(f.size), "Upload-Metadata": "filename " + b64(f.name) }, H)
    }).then(function (r) {
      if (r.status !== 201) return r.text().then(function (t) { throw new Error(t || r.status); });
      var url = r.headers.get("Location");
      localStorage.setItem(key(f), url);
      return url;
    });
  }

  function offset(url) {
    return fetch(url, { method: "HEAD", headers: H, cache: "no-store" }).then(function (r) {
      return r.ok ? Number(r.headers.get("Upload-Offset")) : -1;
    });
  }

  function send(f, url, at, tries) {
    if (at >= f.size) return Promise.resolve(url);
    show(at, f.size);
    return fetch(url, { method: "PATCH", headers: Object.assign({
      "Content-Type": "application/offset+octet-stream", "Upload-Offset": String(at) }, H),
      body: f.slice(at, at + CHUNK)
    }).then(function (r) {
      if (r.status === 204) return send(f, url, Number(r.headers.get("Upload-Offset")), 0);
      if (r.status === 409) return offset(url).then(function (o) { return send(f, url, o, tries); });
      throw new Error("upload failed (" + r.status + ")");
    }).catch(function (e) {
      if (tries >= 8) throw e;
      sub.textContent = "Connection lost, retrying…";
      return wait(Math.min(30000, 1000 * Math.pow(2, tries)))
        .then(function () { return offset(url); })
        .then(function (o) { return send(f, url, o < 0 ? at : o, tries + 1); });
    });
  }

  // The same fingerprint the server keeps (store.fingerprint): size, and SHA-256 of the
  // first, middle and last MB read one after another. Only a shortcut; the server checks
  // the whole file after upload.
  function fingerprint(f) {
    var n = Math.min(f.size, Math.floor(FP_MB * 1024 * 1024));
    var mid = Math.floor((f.size - n) / 2);
    var parts = new Blob([f.slice(0, n), f.slice(mid, mid + n), f.slice(f.size - n, f.size)]);
    return parts.arrayBuffer().then(function (buf) {
      return crypto.subtle.digest("SHA-256", buf);
    }).then(function (d) {
      return f.size + ":" + Array.from(new Uint8Array(d)).map(function (b) {
        return b.toString(16).padStart(2, "0");
      }).join("");
    });
  }

  // Already sent this video? Open what we have instead of uploading it again.
  function seenBefore(f) {
    if (!(window.crypto && crypto.subtle)) return Promise.resolve(null);
    sub.textContent = "Checking…";
    return fingerprint(f).then(function (fp) {
      return fetch("/lookup?fp=" + encodeURIComponent(fp), { cache: "no-store" });
    }).then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (j) { return j.url || null; })
      .catch(function () { return null; });
  }

  input.addEventListener("change", function () {
    var f = input.files[0];
    if (!f) return;
    seenBefore(f).then(function (url) {
      if (url) { location.href = url; return; }
      upload(f);
    });
  });

  function upload(f) {
    var saved = localStorage.getItem(key(f));
    var start = saved ? offset(saved).then(function (o) {
      return o >= 0 ? [saved, o] : create(f).then(function (u) { return [u, 0]; });
    }) : create(f).then(function (u) { return [u, 0]; });
    start.then(function (s) { return send(f, s[0], s[1], 0); }).then(function (url) {
      show(f.size, f.size);
      localStorage.removeItem(key(f));
      location.href = "/jobs/" + url.split("/").pop();
    }).catch(function (e) { sub.textContent = "Upload failed: " + e.message; });
  }
})();
