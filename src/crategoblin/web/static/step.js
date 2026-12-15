// Frame stepper: on a record's still, ‹ and › (or swipe, or the arrow keys) step earlier and
// later through its stretch of video, a quarter second at a time, with the time shown.
// Frames come from /jobs/<id>/step (decoded once on the box, then kept); one neighbour
// each side is fetched ahead.
(function () {
  function mmss(t) {
    var m = Math.floor(t / 60), s = (t - m * 60).toFixed(2);
    return m + ":" + (s < 10 ? "0" : "") + s;
  }
  function url(box, t) {
    return "/jobs/" + box.dataset.job + "/step?crop=" + encodeURIComponent(box.dataset.crop) +
      "&t=" + t.toFixed(2);
  }
  function clamp(box, t) {
    var lo = +box.dataset.lo, hi = +box.dataset.hi, st = +box.dataset.step;
    return Math.round(Math.min(Math.max(t, lo), hi) / st) * st;
  }
  function show(box, t) {
    t = clamp(box, t);
    box.dataset.at = String(t);
    var img = box.querySelector("img");
    var label = box.querySelector(".st-t");
    box.classList.add("st-busy");
    var pic = new Image();
    pic.onload = function () {
      img.src = pic.src;
      box.classList.remove("st-busy");
      var off = t - +box.dataset.t;
      label.textContent = Math.abs(off) < 0.13 ? "the app's pick" :
        (off > 0 ? "+" : "\u2212") + Math.abs(off).toFixed(2) + " s";
      label.title = mmss(t);
      var a = img.closest("a");
      if (a) a.href = pic.src;
      [t - +box.dataset.step, t + +box.dataset.step].forEach(function (n) {  // one each side
        if (n >= +box.dataset.lo && n <= +box.dataset.hi) new Image().src = url(box, clamp(box, n));
      });
    };
    pic.onerror = function () { box.classList.remove("st-busy"); label.textContent = "No frame there"; };
    pic.src = url(box, t);
  }
  function move(box, dir) {
    var at = box.dataset.at ? +box.dataset.at : +box.dataset.t;
    show(box, at + dir * +box.dataset.step);
  }
  document.addEventListener("click", function (e) {  // "Seen 2 times: 0:41 0:43"
    var g = e.target.closest && e.target.closest(".st-goto");
    if (!g || !g.dataset.lo) return;
    var box = g.closest(".rv, .sh").querySelector(".stepper[data-crop]");
    if (!box) return;
    box.dataset.crop = g.dataset.crop; box.dataset.t = g.dataset.t;
    box.dataset.lo = g.dataset.lo; box.dataset.hi = g.dataset.hi;
    show(box, +g.dataset.t);
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".st-btn");
    if (!b) return;
    e.preventDefault();
    move(b.closest(".stepper"), +b.dataset.dir);
  });
  var x0 = null;
  document.addEventListener("touchstart", function (e) {
    var box = e.target.closest && e.target.closest(".stepper");
    if (box && box.closest(".rv")) box = null;  // in Review a swipe moves to the next card
    x0 = box ? { box: box, x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
  }, { passive: true });
  document.addEventListener("touchend", function (e) {
    if (!x0) return;
    var dx = e.changedTouches[0].clientX - x0.x, dy = e.changedTouches[0].clientY - x0.y;
    if (Math.abs(dx) > 40 && Math.abs(dx) > 2 * Math.abs(dy)) move(x0.box, dx < 0 ? 1 : -1);
    x0 = null;
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    if (e.target.closest && e.target.closest("input, textarea")) return;
    var box = (e.target.closest && e.target.closest(".stepper")) ||
      (document.activeElement && document.activeElement.closest && document.activeElement.closest(".rv, .sh") || document).querySelector(".stepper");
    if (box) { e.preventDefault(); move(box, e.key === "ArrowRight" ? 1 : -1); }
  });
})();
