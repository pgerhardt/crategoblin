// A record's still loads only when its details are opened, so the list stays quick.
(function () {
  function load(d) {
    var img = d.querySelector(".still img[data-src]");
    if (img && d.open) { img.src = img.dataset.src; img.removeAttribute("data-src"); }
  }
  document.querySelectorAll("details.rec").forEach(function (d) {
    d.addEventListener("toggle", function () { load(d); });
    load(d);
  });
})();
