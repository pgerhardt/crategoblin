// A record's still (and catalog cover) loads only when its details are opened, so the list stays quick.
(function () {
  function load(d) {
    if (!d.open) return;
    d.querySelectorAll(".still img[data-src], .pair img[data-src], .around img[data-src]").forEach(function (img) {
      img.src = img.dataset.src; img.removeAttribute("data-src");
    });
  }
  document.querySelectorAll("details.rec").forEach(function (d) {
    d.addEventListener("toggle", function () { load(d); });
    load(d);
  });
})();
