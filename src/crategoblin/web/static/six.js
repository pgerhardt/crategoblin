// Review, six at a time (/review?show=six): six likely-right names on one screen. One button says
// all that are shown are right; a tap on one opens its own card (review.js) to fix it, and it is
// out of the six from then on, so the button never says yes to a record that was tapped as wrong.
(function () {
  var box = document.getElementById("six");
  if (!box) return;
  var tiles = [].slice.call(box.querySelectorAll(".six-one")), all = box.querySelector(".six-all"),
    back = document.querySelector(".six-back"), list = document.querySelector(".rv-list"), open = null, busy = false;
  function card(t) { return document.getElementById(t.dataset.card); }
  function left(t) { return !t.dataset.done; }
  function shown() { return tiles.filter(function (t) { return !t.hidden; }); }
  function draw() {  // the six stay the same six until every one is answered
    var now = shown().filter(left);
    if (!now.length) now = tiles.filter(left).slice(0, 6);
    tiles.forEach(function (t) {
      t.hidden = now.indexOf(t) < 0;
      var i = t.querySelector("img");
      if (!t.hidden && !i.src) i.src = i.dataset.src;
    });
    tiles.filter(left).slice(0, 12).forEach(function (t) {  // the next six, ready
      if (t.hidden) new Image().src = t.querySelector("img").dataset.src;
    });
    all.textContent = now.length > 1 ? "All " + now.length + " right" : "Right";
    all.hidden = !now.length;
    if (!now.length) box.querySelector(".six-why").textContent = "That was the last one.";
  }
  function grid() {
    if (open) open.classList.remove("open");
    open = null; back.hidden = true; box.hidden = false;
    draw(); scrollTo(0, 0);
  }
  function badge() {
    fetch("/review/count", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
      document.querySelectorAll('a[data-tab="review"] .badge').forEach(function (b) {
        b.dataset.n = d.waiting; b.textContent = d.waiting < 100 ? d.waiting : "99+"; b.hidden = !d.waiting;
      });
    }).catch(function () {});
  }
  box.addEventListener("click", function (e) {
    var t = e.target.closest(".six-one");
    if (!t || busy) return;
    open = card(t); open.classList.add("open");
    open.querySelectorAll("img[loading]").forEach(function (i) { i.loading = "eager"; });
    box.hidden = true; back.hidden = false; scrollTo(0, 0);
  });
  back.addEventListener("click", function () {  // marked wrong but not named: it is answered
    if (open && open.dataset.v !== "0") done(open, true);
    grid();
  });
  function done(c, yes) {
    tiles.forEach(function (t) { if (card(t) === c) { if (yes) t.dataset.done = "1"; else { delete t.dataset.done; t.hidden = false; } } });
  }
  list.addEventListener("rv-left", function (e) { done(e.target, true); grid(); badge(); });
  list.addEventListener("rv-back", function (e) { done(e.target, false); grid(); badge(); });
  // every answer is saved on its own; one that did not save stays on the screen
  function save(set, v) {
    var bad = 0;
    return Promise.all(set.map(function (t) {
      return window.cgReviewRate(card(t), v, "", "").then(function () {
        card(t).dataset.v = String(v); done(card(t), !!v);
      }).catch(function () { bad++; });
    })).then(function () { return bad; });
  }
  all.addEventListener("click", function () {
    var set = shown();
    if (busy || !set.length) return;
    busy = all.disabled = true;
    save(set, 1).then(function (bad) {
      busy = all.disabled = false;
      var ok = set.filter(function (t) { return t.dataset.done; });
      window.cgReviewProgress(ok.length); draw(); badge(); scrollTo(0, 0);
      if (bad) return window.cgReviewSay(bad + " not saved: no connection? Tap it again.");
      window.cgReviewSay(ok.length > 1 ? "All " + ok.length + " marked right." : "Marked right.", function () {
        save(ok, 0).then(function (n) {
          window.cgReviewProgress(n - ok.length);
          tiles.forEach(function (t) { t.hidden = ok.indexOf(t) < 0; });
          draw(); badge();
          if (n) window.cgReviewSay(n + " not undone: no connection? Try again.");
        });
      });
    });
  });
  draw();
})();
