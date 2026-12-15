// Record or pick crate videos; each goes up in turn (tus resumable upload), a video
// already sent is skipped before any bytes move, and the crate list keeps itself fresh.
(function () {
  var input = document.getElementById("file");
  var list = document.getElementById("queue");
  var CHUNK = window.CHUNK || 10 * 1024 * 1024;
  var FP_MB = window.FP_MB || 2;
  var H = { "Tus-Resumable": "1.0.0" };
  var queue = [], busy = false;

  function key(f) { return "tus:" + [f.name, f.size, f.lastModified].join(":"); }
  function b64(s) { return btoa(unescape(encodeURIComponent(s))); }
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function line(f) {
    var li = document.createElement("li");
    li.innerHTML = "<span class='q-name'></span><span class='q-state'>Waiting</span>";
    li.firstChild.textContent = f.name;
    list.appendChild(li);
    var say = function (text) {
      if (text === null) li.remove(); else li.lastChild.textContent = text;
    };
    say.html = function (h) { li.lastChild.innerHTML = h; };
    say.node = function () { return li.lastChild; };
    return say;
  }

  // Same as store.fingerprint: size + SHA-256 of the first, middle and last FP_MB MB.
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

  // The one duplicate check (/lookup): by file name and size first (no reading), then by
  // fingerprint, which also catches a renamed copy.
  function ask(q) {
    return fetch("/lookup?" + q, { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (j) { return j.url ? j : null; });
  }
  function seenBefore(f) {
    return ask("name=" + encodeURIComponent(f.name) + "&size=" + f.size).then(function (hit) {
      if (hit || !(window.crypto && crypto.subtle)) return hit;
      return fingerprint(f).then(function (fp) { return ask("fp=" + encodeURIComponent(fp)); });
    }).catch(function () { return null; });
  }

  // 45s mode: the "kind 45" upload metadata. The choice belongs to the visit: each new
  // visit starts on LPs (remembered on this phone, per visit)
  var k45 = document.getElementById("kind45");
  var kindKey = "cg-kind:" + (window.VISIT || "");
  if (k45) {
    k45.checked = localStorage.getItem(kindKey) === "45";
    k45.addEventListener("change", function () { localStorage.setItem(kindKey, k45.checked ? "45" : "lp"); });
  }
  // the kind is taken when the clips are picked, so flipping the switch while earlier
  // clips still wait their turn does not change them
  function stamp(f) { f.cgKind = k45 && k45.checked ? "45" : "lp"; return f; }
  function kindMeta(f) { return f.cgKind === "45" ? ",kind " + b64("45") : ""; }

  function create(f, say) {
    return fetch("/files", { method: "POST", headers: Object.assign({
      "Upload-Length": String(f.size),
      "Upload-Metadata": "filename " + b64(f.name) + ",visit " + b64(window.VISIT || "") + kindMeta(f) }, H)
    }).then(function (r) {
      if (r.status === 429) {  // the box is busy with this person's other videos
        say("Waiting for a free slot");
        return wait(1000 * (window.WAIT_S || 20)).then(function () { return create(f, say); });
      }
      if (r.status !== 201) return r.text().then(function (t) { throw new Error(t || r.status); });
      var url = r.headers.get("Location");
      localStorage.setItem(key(f), url);
      if (window.cgRefresh) window.cgRefresh();
      return url;
    });
  }

  function offset(url) {
    return fetch(url, { method: "HEAD", headers: H, cache: "no-store" }).then(function (r) {
      return r.ok ? Number(r.headers.get("Upload-Offset")) : -1;
    });
  }

  function pct(f, n) {
    return "Uploading " + Math.floor(100 * n / f.size) + "% · " + (n / 1048576).toFixed(1) +
      " of " + (f.size / 1048576).toFixed(0) + " MB · keep the app open";
  }
  function send(f, url, at, tries, say) {
    if (at >= f.size) return Promise.resolve(url);
    say(pct(f, at));
    return window.cgPatch(url, at, f.slice(at, at + CHUNK), function (n) { say(pct(f, n)); })
    .then(function (o) { return send(f, url, o, 0, say); }, function (e) {
      if (e.status === 409) return offset(url).then(function (o) { return send(f, url, o, tries, say); });
      throw e;
    }).catch(function (e) {
      if (e.signIn || tries >= 40) throw e;
      say("Connection lost at " + Math.floor(100 * at / f.size) + "%, retrying by itself…");
      return window.cgRetryWait(tries)
        .then(function () { return offset(url).catch(function () { return -1; }); })
        .then(function (o) { return send(f, url, o < 0 ? at : o, tries + 1, say); });
    });
  }

  function one(item) {
    var f = item.f, say = item.say;
    say("Checking…");
    return seenBefore(f).then(function (hit) {
      if (hit && hit.again && hit.visit !== (window.VISIT || "")) return again(f, say, hit);
      if (hit) {
        var a = document.createElement("a");
        a.href = hit.url; a.textContent = "Already sent: " + (hit.what || "open it");
        say(null);
        skipped(f, a);
        return;
      }
      var saved = localStorage.getItem(key(f));
      var start = saved ? offset(saved).then(function (o) {
        return o >= 0 ? [saved, o] : create(f, say).then(function (u) { return [u, 0]; });
      }) : create(f, say).then(function (u) { return [u, 0]; });
      return start.then(function (s) { return send(f, s[0], s[1], 0, say); }).then(function () {
        localStorage.removeItem(key(f));
        say(null);
        if (window.cgRefresh) window.cgRefresh();
      });
    }).catch(function (e) {
      if (e.signIn) { say(""); say.html(window.cgSignIn()); return; }
      say("Failed: " + e.message + ". Pick the clip again to resume.");
    });
  }

  // The same video for another visit: asked once, nothing is sent again. Yes brings over
  // what this person ruled on the first time, No starts clean.
  function again(f, say, hit) {
    return new Promise(function (done) {
      say.html("<span class='again'><span>Looks like you\u2019ve already uploaded this. " +
        "Transfer previous matches?</span><span class='again-b'><button type='button' data-v='1'>Yes</button>" +
        "<button type='button' data-v='0'>No</button></span></span>");
      say.node().querySelectorAll("button").forEach(function (b) {
        b.addEventListener("click", function () { done(b.dataset.v); }, { once: true });
      });
    }).then(function (v) {
      say("Adding\u2026");
      return fetch("/jobs/" + hit.job + "/again", { method: "POST", credentials: "same-origin",
        body: new URLSearchParams({ transfer: v, visit: window.VISIT || "", kind: f.cgKind || "lp" })
      }).then(function (r) {
        if (!r.ok) return r.text().then(function (t) { throw new Error(t || r.status); });
        say(null);
        if (window.cgRefresh) window.cgRefresh();
      });
    });
  }

  function skipped(f, link) {
    var li = document.createElement("li");
    li.className = "skip";
    var n = document.createElement("span"); n.className = "q-name"; n.textContent = f.name;
    var s = document.createElement("span"); s.className = "q-state"; s.appendChild(link);
    li.appendChild(n); li.appendChild(s);
    list.appendChild(li);
  }

  function next() {
    if (busy) return;
    var item = queue.shift();
    if (!item) {
      window.cgUploading = false; window.cgAwake(false);
      var stay = document.getElementById("stay"); if (stay) stay.hidden = true;
      return;
    }
    busy = true; window.cgUploading = true; window.cgAwake(true);
    var stay = document.getElementById("stay"); if (stay) stay.hidden = false;
    one(item).then(function () { busy = false; next(); });
  }

  // a paused upload in the crate list: tapping it opens the picker; picking the same clip
  // carries on from where it stopped (the box matches it by name and size)
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a.cchip.paused");
    if (!a) return;
    e.preventDefault();
    input.click();
  });
  // leaving the app (a reload, another site, closing it) stops what it is sending: ask
  // first. Moving around inside the app keeps it going (nav.js)
  window.addEventListener("beforeunload", function (e) {
    if (!window.cgUploading) return;
    e.preventDefault(); e.returnValue = "";
  });

  input.addEventListener("change", function () {
    Array.prototype.forEach.call(input.files, function (f) {
      stamp(f);
      queue.push({ f: f, say: line(f) });
    });
    input.value = "";
    next();
  });
})();
