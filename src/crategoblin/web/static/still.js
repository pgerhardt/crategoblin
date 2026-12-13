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
  function load(d) {
    if (!d.open) return;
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
