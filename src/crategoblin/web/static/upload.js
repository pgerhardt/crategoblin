// Resumable upload over the tus 1.0 protocol: create, then send fixed-size chunks.
// The upload URL is remembered per file, so picking the same video again resumes it.
// Several videos can be picked at once: each is checked first (already sent? then it is
// skipped and links to its results), the rest upload one after another. When the server
// says too many are under way, the next one waits here and tries again.
(function () {
  var input = document.getElementById("file");
  var sub = document.getElementById("pick-sub");
  var fill = document.getElementById("fill");
  var list = document.getElementById("queue");
  var CHUNK = window.CHUNK || 10 * 1024 * 1024;
  var FP_MB = window.FP_MB || 2;
  var WAIT = (window.WAIT_S || 20) * 1000;
  var H = { "Tus-Resumable": "1.0.0" };

  function key(f) { return "tus:" + [f.name, f.size, f.lastModified].join(":"); }
  function b64(s) { return btoa(unescape(encodeURIComponent(s))); }
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function show(done, total) {
    fill.parentNode.hidden = false;
    fill.style.width = (100 * done / total).toFixed(1) + "%";
  }

  // One line per picked video: its name and state (a link once there is a result).
  function row(f) {
    var li = document.createElement("li");
    li.innerHTML = '<a><span class="job-name"></span><span class="job-state"></span></a>';
    li.querySelector(".job-name").textContent = f.name;
    list.appendChild(li);
    list.hidden = false;
    return function (state, url) {
      li.querySelector(".job-state").textContent = state;
      if (url) li.firstChild.href = url;
    };
  }

  // 45s mode: the "kind 45" upload metadata; the switch is remembered on this phone
  var k45 = document.getElementById("kind45");
  if (k45) {
    k45.checked = localStorage.getItem("cg-kind") === "45";
    k45.addEventListener("change", function () { localStorage.setItem("cg-kind", k45.checked ? "45" : "lp"); });
  }
  // the kind is taken when the clips are picked, so flipping the switch while earlier
  // clips still wait their turn does not change them
  function stamp(f) { f.cgKind = k45 && k45.checked ? "45" : "lp"; return f; }
  function kindMeta(f) { return f.cgKind === "45" ? ",kind " + b64("45") : ""; }

  function create(f) {
    return fetch("/files", { method: "POST", headers: Object.assign({
      "Upload-Length": String(f.size), "Upload-Metadata": "filename " + b64(f.name) + kindMeta(f) }, H)
    }).then(function (r) {
      if (r.status === 429) return null;  // too many under way: wait and try again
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

  function send(f, url, at, tries, state) {
    if (at >= f.size) return Promise.resolve(url);
    function at_(n) {
      show(n, f.size);
      state("uploading " + Math.floor(100 * n / f.size) + "% (" + (n / 1048576).toFixed(1) +
            " of " + (f.size / 1048576).toFixed(0) + " MB) · keep the app open");
    }
    at_(at);
    return window.cgPatch(url, at, f.slice(at, at + CHUNK), at_)
    .then(function (o) { return send(f, url, o, 0, state); }, function (e) {
      if (e.status === 409) return offset(url).then(function (o) { return send(f, url, o, tries, state); });
      throw e;
    }).catch(function (e) {
      if (e.signIn || tries >= 40) throw e;
      state("connection lost at " + Math.floor(100 * at / f.size) + "%, retrying by itself…");
      return window.cgRetryWait(tries)
        .then(function () { return offset(url).catch(function () { return -1; }); })
        .then(function (o) { return send(f, url, o < 0 ? at : o, tries + 1, state); });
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

  function ask(q) {
    return fetch("/lookup?" + q, { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (j) { return j.url || null; });
  }

  // Already sent this video? Its results' address, or null. First by name and size
  // (nothing read), then by fingerprint, so a renamed copy is caught too.
  function seenBefore(f) {
    return ask("name=" + encodeURIComponent(f.name) + "&size=" + f.size).then(function (url) {
      if (url || !(window.crypto && crypto.subtle)) return url;
      return fingerprint(f).then(function (fp) { return ask("fp=" + encodeURIComponent(fp)); });
    }).catch(function () { return null; });
  }

  function start(f, state) {
    var saved = localStorage.getItem(key(f));
    var resume = saved ? offset(saved) : Promise.resolve(-1);
    return resume.then(function (o) {
      if (o >= 0) return [saved, o];
      return create(f).then(function (u) {
        if (u) return [u, 0];
        state("waiting, others still processing");
        return wait(WAIT).then(function () { return start(f, state); });
      });
    });
  }

  function upload(f, state) {
    return start(f, state).then(function (s) {
      return send(f, s[0], s[1], 0, state);
    }).then(function (url) {
      localStorage.removeItem(key(f));
      var job = "/jobs/" + url.split("/").pop();
      state("uploaded", job);
      return job;
    });
  }

  input.addEventListener("change", function () {
    var files = Array.prototype.slice.call(input.files).map(stamp);
    if (!files.length) return;
    input.disabled = true;
    window.cgUploading = true;
    window.cgAwake(true);
    var states = files.map(row), skipped = 0, sent = [];
    files.forEach(function (f, i) { states[i]("queued"); });
    function summary(now) {
      sub.textContent = [skipped ? "Skipped " + skipped + " already uploaded" : "", now]
        .filter(Boolean).join(" · ");
    }
    files.reduce(function (chain, f, i) {
      return chain.then(function () {
        summary("Checking " + (i + 1) + " of " + files.length + "…");
        states[i]("checking…");
        return seenBefore(f).then(function (url) {
          if (url) { skipped++; states[i]("already uploaded", url); return; }
          summary("Uploading " + (i + 1) + " of " + files.length);
          return upload(f, states[i]).then(function (job) { sent.push(job); });
        }).catch(function (e) {
          if (e.signIn) states[i]("signed out: sign in again, then pick the clip again to resume", location.pathname);
          else states[i]("failed: " + e.message + "; pick the clip again to resume");
        });
      });
    }, Promise.resolve()).then(function () {
      window.cgUploading = false;
      window.cgAwake(false);
      fill.parentNode.hidden = true;
      input.disabled = false;
      input.value = "";
      // one video sent: open it, as before; several: stay on this list
      if (!input.isConnected) { summary(sent.length + " uploaded"); return; }  // looking elsewhere
      if (files.length === 1 && sent.length === 1) { location.href = sent[0]; return; }
      if (files.length === 1 && skipped === 1) {
        location.href = list.querySelector("a").href; return;
      }
      summary(sent.length + " uploaded");
    });
  });
})();
