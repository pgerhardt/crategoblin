// Review: Correct / Incorrect / Hold on one record per card, saved at once (no reload),
// with the count of records done; opens at the first record not yet reviewed.
(function () {
  if (!document.querySelector(".rv")) return;
  function progress() {
    var all = document.querySelectorAll(".rv"), done = 0;
    all.forEach(function (c) { if (c.dataset.v !== "0") done++; });
    var p = document.getElementById("rv-progress");
    if (p && p.dataset.all) p.textContent = (Number(p.dataset.rated) + done) + " of " + p.dataset.all;
    else if (p) p.textContent = done + " of " + all.length;
  }
  function send(card, v, correction) {
    var body = "rkey=" + encodeURIComponent(card.dataset.rkey) + "&verdict=" + v;
    if (correction) body += "&correction=" + encodeURIComponent(correction);
    var pick = card.querySelector(".rv-fix [name=pick]");
    if (v === -1 && pick && pick.value) body += "&pick=" + encodeURIComponent(pick.value);
    var note = card.querySelector(".rv-saved");
    return fetch("/jobs/" + card.dataset.job + "/rate", { method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: body
    }).then(function (r) {
      if (!r.ok) throw r;
      note.textContent = v === 0 ? "Cleared" : "Saved";
    });
  }
  function mark(card, v) {
    card.dataset.v = String(v);
    card.querySelectorAll(".rv-btns button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(Number(b.dataset.v) === v));
    });
    card.querySelector(".rv-fix").hidden = v !== -1;
    var unk = card.querySelector(".rv-unknown");
    if (unk) unk.hidden = v !== -1;
    progress();
  }
  function next(card) {
    var n = card.nextElementSibling;
    while (n && n.dataset.v !== "0") n = n.nextElementSibling;
    if (n) n.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  var list = document.querySelector(".rv-list");
  list.addEventListener("click", function (e) {
    var b = e.target.closest(".rv-btns button");
    if (!b) return;
    var card = b.closest(".rv"), was = Number(card.dataset.v);
    var v = b.getAttribute("aria-pressed") === "true" ? 0 : Number(b.dataset.v);
    mark(card, v);
    send(card, v, v === -1 ? card.querySelector(".rv-fix [name=correction]").value : "").then(function () {
      if (v === 1 || v === 2) next(card);
      if (v === -1) card.querySelector(".rv-fix [name=correction]").focus({ preventScroll: true });
    }).catch(function () {
      mark(card, was);
      card.querySelector(".rv-saved").textContent = "Not saved: no connection? Tap again.";
    });
  });
  list.addEventListener("submit", function (e) {
    if (!e.target.classList.contains("rv-fix")) return;  // "Save as unknown cover" posts itself
    e.preventDefault();
    var card = e.target.closest(".rv");
    send(card, -1, e.target.querySelector("[name=correction]").value).then(function () { next(card); })
      .catch(function () { card.querySelector(".rv-saved").textContent = "Not saved: tap Save again."; });
  });
  if (!location.hash) {
    var first = document.querySelector('.rv[data-v="0"]');
    if (first && first !== document.querySelector(".rv")) first.scrollIntoView({ block: "start" });
  }
})();
