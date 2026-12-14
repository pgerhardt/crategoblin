// A record's still (and catalog cover) loads only when its details are opened, so the list stays quick.
(function () {
  function listen(d) {
    var box = d.querySelector(".listen[data-url]");
    if (!box) return;
    var url = box.dataset.url;
    box.removeAttribute("data-url");
    fetch(url).then(function (r) { return r.ok ? r.json() : null; }).then(function (p) {
      if (!p || !p.found) return;
      var a = document.createElement("audio");
      a.controls = true; a.preload = "none"; a.src = p.preview_url;
      var line = document.createElement("p");
      line.className = "quiet";
      line.textContent = "Listen: " + p.track + " · preview from ";
      var apple = document.createElement("a");
      apple.href = p.apple_url; apple.target = "_blank"; apple.rel = "noopener";
      apple.textContent = "Apple Music";
      line.appendChild(apple);
      box.insertBefore(a, box.firstChild);
      box.insertBefore(line, a);
    }).catch(function () {});
  }
  function story(d, again) {
    var box = again || d.querySelector(".story[data-url]");
    if (!box) return;
    var url = again ? box.dataset.storyUrl : box.dataset.url;
    if (!again) { box.dataset.storyUrl = url; box.dataset.tries = "0"; }
    box.removeAttribute("data-url");
    fetch(url).then(function (r) { return r.ok ? r.json() : null; }).then(function (s) {
      if (!s || !box.isConnected) return;
      // still being written (one at a time, Wikipedia paced): the plain line now, the
      // story when it is ready
      var tries = +box.dataset.tries;
      if (s.pending && tries < 12) {
        box.dataset.tries = String(tries + 1);
        setTimeout(function () { story(d, box); }, 5000);
      }
      if (again && s.pending) return;
      box.textContent = "";
      if (!s.sentences.length && !s.plain) return;
      if (s.sentences.length) {
        var h = document.createElement("h4"); h.textContent = "Why it's interesting";
        var p = document.createElement("p"); p.textContent = s.sentences.join(" ");
        box.appendChild(h); box.appendChild(p);
      } else {
        var q = document.createElement("p"); q.className = "quiet"; q.textContent = s.plain;
        box.appendChild(q);
      }
      if (s.sentences.length && s.sources.length) {
        var src = document.createElement("p"); src.className = "quiet src";
        src.appendChild(document.createTextNode("Written by the box's model from "));
        s.sources.forEach(function (x, i) {
          if (i) src.appendChild(document.createTextNode(" · "));
          var a = document.createElement("a");
          a.href = x.url; a.target = "_blank"; a.rel = "noopener"; a.textContent = x.name;
          src.appendChild(a);
        });
        if (s.checked) src.appendChild(document.createTextNode(", checked by Claude"));
        box.appendChild(src);
      }
    }).catch(function () {});
  }
  // also for a record's sheet (static/sheet.js): story, Listen and pictures in `root`
  window.cgLoadRec = function (root) { load(root, true); };
  function load(d, always) {
    if (!always && !d.open) return;
    story(d);
    listen(d);
    d.querySelectorAll(".still img[data-src], .pair img[data-src], .around img[data-src]").forEach(function (img) {
      img.src = img.dataset.src; img.removeAttribute("data-src");
    });
  }
  document.querySelectorAll("details.rec").forEach(function (d) {
    d.addEventListener("toggle", function () { load(d); });
    load(d);
  });
})();
