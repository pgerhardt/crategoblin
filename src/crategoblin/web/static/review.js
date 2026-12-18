// Review: Right / Wrong / Hold on one record per card, saved at once (no reload). A card
// leaves the list as soon as it is labeled, with a short note and Undo; Wrong first opens
// "What is it?" (static/fixmatch.js finds the match), and the card leaves once that is
// answered or one of the plain choices under it is tapped.
(function () {
  if (!document.querySelector(".rv")) return;
  var SAID = { "1": "Marked right.", "2": "Held: it is in the Held list.",
    dunno: "Marked wrong, name unknown.", unknown: "Kept in Unknown covers.",
    repeat: "Counted once: same record as the one before.",
    none: "Left out: not a record.", discard: "Discarded.",
    after: "Counted once: same record as the one after." };
  function post(url, body) {
    return fetch(url, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: body
    }).then(function (r) { if (!r.ok) throw r; return r; });
  }
  function rate(card, v, correction, pick) {
    var body = "rkey=" + encodeURIComponent(card.dataset.rkey) + "&verdict=" + v;
    if (correction) body += "&correction=" + encodeURIComponent(correction);
    if (pick) body += "&pick=" + encodeURIComponent(pick);
    return post("/jobs/" + card.dataset.job + "/rate", body);
  }
  function mark(card, name, value) {
    return post("/jobs/" + card.dataset.job + "/mark", "rkey=" + encodeURIComponent(card.dataset.rkey) +
      "&name=" + name + "&value=" + encodeURIComponent(value));
  }
  function badge(d) {  // the Review tab's count: the cards of its own first page only
    if (!list.hasAttribute("data-counted")) return;
    document.querySelectorAll('a[data-tab="review"] .badge').forEach(function (b) {
      var n = Math.max(0, (Number(b.dataset.n) || 0) + d);  // the text may be "99+"
      b.dataset.n = n; b.textContent = n < 100 ? n : "99+"; b.hidden = !n;  // kept, for Undo
    });
  }
  function progress(d) {
    var p = document.getElementById("rv-progress");
    if (!p) return;
    p.textContent = p.textContent.replace(/^\d+/, function (n) { return Math.max(0, Number(n) - d); });
  }
  var toast = document.createElement("div");
  toast.className = "rv-toast"; toast.hidden = true; toast.setAttribute("role", "status");
  document.body.appendChild(toast);
  var undoFn = null, timer = 0;
  function say(text, undo) {
    toast.textContent = text;
    undoFn = undo || null;
    if (undo) {
      var b = document.createElement("button");
      b.type = "button"; b.className = "linkish"; b.textContent = "Undo";
      b.addEventListener("click", function () { var f = undoFn; toast.hidden = true; if (f) f(); });
      toast.appendChild(document.createTextNode(" "));
      toast.appendChild(b);
    }
    toast.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(function () { toast.hidden = true; }, 6000);
  }
  // only once the card is gone: its height moves everything below it, and a scroll begun
  // before that ended past the next record
  function next(card) {
    var n = card.nextElementSibling;
    while (n && (n.hidden || n.dataset.ruled || n.dataset.v !== "0")) n = n.nextElementSibling;
    if (n) n.scrollIntoView({ behavior: "instant", block: "start" });
    return !!n;
  }
  function chip(d) {  // the "(65)" of the list that is open
    var a = document.querySelector('.chips [aria-current="true"]');
    if (a) a.textContent = a.textContent.replace(/\((\d+)\)/, function (_, n) { return "(" + (Number(n) + d) + ")"; });
  }
  // the cards that show this one as their "Before" or "After" say what became of it
  function tellNear(card, text) {
    document.querySelectorAll('[data-near="' + card.dataset.job + "-" + card.dataset.rkey + '"] b').forEach(function (b) {
      if (b.dataset.was === undefined) b.dataset.was = b.textContent;
      b.textContent = text || b.dataset.was;
    });
  }
  function unnamed(card) { return card.classList.contains("rv-blank"); }
  // pmg, 2026-12-18: "if i tap name it, something scrolljacks me ... and the images dissapear".
  // The box that opens is not scrolled to: the page stays put, and only if the box begins
  // below the screen does it move up, just enough to show the box's top. The box shows the
  // card's picture too (.rv-wrong-pic), so it is in view while naming.
  function peek(box) {
    function show() {  // again once "Is it this?" above it has come in and moved it down
      var top = box.getBoundingClientRect().top, room = window.innerHeight;
      if (!box.hidden && top > room - 260) window.scrollBy({ top: top - (room - 260), behavior: "instant" });
    }
    show(); setTimeout(show, 500);
  }
  // the card leaves; Undo brings it back as it was and clears what was saved
  function leave(card, text, undo) {
    card.hidden = true;
    card.dispatchEvent(new CustomEvent("rv-left", { bubbles: true }));
    if (unnamed(card)) tellNear(card, text.replace(/\.$/, ""));
    if (!list.classList.contains("six-cards") && !next(card)) text += " That was the last one.";
    badge(-1); progress(1); chip(-1);
    say(text, function () {
      undo().then(function () {
        card.hidden = false; card.dispatchEvent(new CustomEvent("rv-back", { bubbles: true })); tellNear(card, ""); badge(1); progress(-1); chip(1);
        pressed(card, 0);
        if (unnamed(card) && window.cgFixReset) window.cgFixReset(card.querySelector(".rv-fix"));
        if (!list.classList.contains("six-cards")) card.scrollIntoView({ block: "start" });
      }).catch(function () { say("Not undone: no connection? Try again."); });
    });
  }
  window.cgReviewLeave = leave;  // fixmatch.js: after "Use this match"
  window.cgReviewRate = rate; window.cgReviewSay = say; 
  window.cgReviewProgress = function (d) { progress(d); chip(-d); };
  function pressed(card, v) {
    card.dataset.v = String(v);
    card.querySelectorAll(".rv-btns button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(Number(b.dataset.v) === v));
    });
    card.querySelector(".rv-wrong").hidden = v !== -1;
  }
  var list = document.querySelector(".rv-list");
  list.addEventListener("click", function (e) {
    var b = e.target.closest(".rv-btns button:not(.rv-yes, .rv-skip), .rv-alts button, .rv-pick, .rv-as");
    if (!b) return;
    var card = b.closest(".rv");
    if (b.classList.contains("rv-pick")) {  // this pressing: the name is right too
      var val = b.dataset.val, name = b.dataset.name;
      card.querySelectorAll(".rv-pick").forEach(function (x) { x.disabled = true; });
      mark(card, "pressing", val).then(function () { return rate(card, 1, "", ""); }).then(function () {
        card.querySelectorAll(".rv-pick").forEach(function (x) { x.disabled = false; });
        card.dataset.v = "1";
        leave(card, "Confirmed: " + name + ".", function () {
          return mark(card, "pressing", "").then(function () { return rate(card, 0); });
        });
      }).catch(function () {
        card.querySelectorAll(".rv-pick").forEach(function (x) { x.disabled = false; });
        say("Not saved: no connection? Tap it again.");
      });
      return;
    }
    if (b.dataset.row !== undefined) {  // Not a record, Same as before / after: one tap, its own state
      var row = b.dataset.row;
      b.disabled = true;
      mark(card, "row", row).then(function () {
        b.disabled = false;
        if (!row) {  // "Put it back", from the Reviewed list
          var told = card.querySelector(".rv-ruled");
          if (told) told.remove();
          card.removeAttribute("data-ruled");
          b.dataset.row = "none"; b.textContent = "Not a record";
          return say("Back in your list.");
        }
        leave(card, SAID[row], function () { return mark(card, "row", ""); });
      }).catch(function () { b.disabled = false; say("Not saved: no connection? Tap it again."); });
      return;
    }
    if (b.classList.contains("rv-asread")) {
      // "It's <what was read>, not on Discogs": the reading saved as this person's name for it,
      // no price, no link, and kept in Unknown covers (pmg 2026-12-18). One tap.
      var named = b.dataset.name;
      b.disabled = true;
      rate(card, -1, named, "").then(function () {
        return post("/jobs/" + card.dataset.job + "/unknown", "t=" + encodeURIComponent(card.dataset.rkey)
          + "&name=" + encodeURIComponent(named)).catch(function () {});
      }).then(function () {
        b.disabled = false;
        leave(card, "Saved as " + named + ", not on Discogs.", function () {
          return post("/jobs/" + card.dataset.job + "/unknown", "remove=1&t=" + encodeURIComponent(card.dataset.rkey))
            .catch(function () {}).then(function () { return rate(card, 0); });
        });
      }).catch(function () { b.disabled = false; say("Not saved: no connection? Tap it again."); });
      return;
    }
    if (b.dataset.act) {  // a choice under "What is it?" (Wrong is already saved)
      var act = b.dataset.act, done, blank = card.classList.contains("rv-blank");
      var typed = act === "unknown" && blank ? (card.querySelector(".rv-fix [name=correction]") || {}).value || "" : "";
      typed = typed.trim().slice(0, 200);
      if (act === "dunno") done = rate(card, -1, "", "");
      else if (act === "unknown") done = post("/jobs/" + card.dataset.job + "/unknown", "t=" + encodeURIComponent(card.dataset.rkey)
        + (typed ? "&name=" + encodeURIComponent(typed) : ""));
      else done = mark(card, "row", act);
      // no name yet: opening "Name it" saved nothing, so the choice itself takes it off the list,
      // with the text in the box as its name: the reading, or as changed (pmg 2026-12-18)
      if (blank && act !== "dunno") done = done.then(function () { return rate(card, -1, typed, ""); });
      b.disabled = true;
      done.then(function () {
        b.disabled = false;
        leave(card, act === "dunno" && blank ? "No name given." : SAID[act], function () {
          var back = act === "repeat" || act === "none" ? mark(card, "row", "")
            : act === "unknown" && blank ? post("/jobs/" + card.dataset.job + "/unknown",
              "remove=1&t=" + encodeURIComponent(card.dataset.rkey)) : Promise.resolve();
          return blank ? back.then(function () { return rate(card, 0); }) : back;
        });
      }).catch(function () { b.disabled = false; say("Not saved: no connection? Tap it again."); });
      return;
    }
    if (b.dataset.v === "-1" && card.classList.contains("rv-blank") && card.dataset.v !== "-1") {
      // "Name it" only opens the box: nothing is saved until a match or a choice is tapped
      var box = card.querySelector(".rv-wrong"), open = box.hidden;
      box.hidden = !open;
      b.setAttribute("aria-pressed", String(open));
      if (!open) return;
      var form = card.querySelector(".rv-fix");
      if (!window.cgFixGuess(form)) form.querySelector("[name=correction]").focus({ preventScroll: true });
      peek(box);
      return;
    }
    var was = Number(card.dataset.v);
    var v = b.getAttribute("aria-pressed") === "true" ? 0 : Number(b.dataset.v);
    pressed(card, v);
    rate(card, v, "", "").then(function () {
      if (v === 1 || v === 2) leave(card, SAID[String(v)], function () { return rate(card, 0); });
      else if (v === -1) {
        say("Marked wrong. Tell us what it is if you know.");
        card.querySelector(".rv-fix [name=correction]").focus({ preventScroll: true });
        peek(card.querySelector(".rv-wrong"));
      } else say("Cleared.");
    }).catch(function () {
      pressed(card, was);
      say("Not saved: no connection? Tap again.");
    });
  });
  // "Is it this?": the closest entry to what was read (fixmatch.js), looked up as its card
  // comes near. Yes names the record at once (Undo takes it back); Skip saves nothing.
  function isit(card) {
    window.cgIsIt(card, function () {
      return card.dataset.v === "0" && card.querySelector(".rv-wrong").hidden;
    }, function (c) {
      var yes = card.querySelector(".rv-yes"), skip = card.querySelector(".rv-skip");  // in the thumb bar
      // the button says what it saves: the box with the name may be below the screen
      yes.innerHTML = "<span></span><small></small>";
      yes.firstChild.textContent = "Yes: " + c.title; yes.lastChild.textContent = c.artist;
      yes.hidden = false;
      if (!unnamed(card)) return;
      var name = card.querySelector('.rv-btns [data-v="-1"]');
      name.dataset.was = name.textContent; name.textContent = "No, search";
      if (skip) skip.hidden = false;
    });
  }
  if (window.IntersectionObserver) {
    var near = new IntersectionObserver(function (all) {
      all.forEach(function (x) { if (x.isIntersecting) isit(x.target); });
    }, { rootMargin: "600px 0px" });
    document.querySelectorAll(".rv").forEach(function (c) { if (c.querySelector(".rv-isit")) near.observe(c); });
  }
  list.addEventListener("click", function (e) {
    var b = e.target.closest(".rv-yes, .rv-skip");
    if (!b) return;
    var card = b.closest(".rv");
    if (b.classList.contains("rv-skip")) return go(card, 1);
    b.disabled = true;
    rate(card, -1, b.dataset.name, b.dataset.ref).then(function () {
      b.disabled = false;
      leave(card, "Named " + b.dataset.name.replace(" - ", " \u2013 ") + ".", function () { return rate(card, 0); });
    }).catch(function () { b.disabled = false; say("Not saved: no connection? Tap it again."); });
  });
  // swipe left or right: the next or the previous card. It never answers one: a tap that
  // ends a swipe is dropped
  function go(card, way) {
    var n = card;
    do { n = way > 0 ? n.nextElementSibling : n.previousElementSibling; } while (n && n.hidden);
    if (!n) return say(way > 0 ? "That was the last one." : "That is the first one.");
    n.scrollIntoView({ behavior: "instant", block: "start" });
    n.classList.remove("rv-from-r", "rv-from-l");
    void n.offsetWidth;  // starts the slide again
    n.classList.add(way > 0 ? "rv-from-r" : "rv-from-l");
  }
  var from = null, swiped = 0;
  list.addEventListener("touchstart", function (e) {
    var t = e.touches[0], at = e.target;
    from = e.touches.length === 1 && t.clientX > 24 && t.clientX < window.innerWidth - 24 &&
      !at.closest("input, .fm-pics") ? { x: t.clientX, y: t.clientY, at: Date.now(), card: at.closest(".rv") } : null;
  }, { passive: true });
  list.addEventListener("touchend", function (e) {
    var f = from, t = e.changedTouches[0];
    from = null;
    if (!f || !f.card || e.touches.length) return;
    var dx = t.clientX - f.x, dy = t.clientY - f.y;
    if (Math.abs(dx) < 60 || Math.abs(dx) < 2 * Math.abs(dy) || Date.now() - f.at > 900) return;
    swiped = Date.now();
    go(f.card, dx < 0 ? 1 : -1);
  });
  list.addEventListener("touchcancel", function () { from = null; });
  document.addEventListener("click", function (e) {
    if (Date.now() - swiped < 400 && e.target.closest(".rv-list")) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  // a new version of the app is live: this page loads itself again, at the same card, but
  // never while something is open, typed or can still be undone
  function busy() {
    var a = document.activeElement;
    return document.body.classList.contains("sheet-open") || !toast.hidden || (a && a.matches("input, textarea")) ||
      !!list.querySelector(".rv:not([hidden]) .rv-wrong:not([hidden]), .fm-list li");
  }
  function fresh() {
    if (document.hidden || busy()) return;
    fetch("/review/count", { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : {}; }).then(function (d) {
      if (!d.version || d.version === document.body.dataset.version || busy()) return;
      var here = [].find.call(list.children, function (c) { return !c.hidden && c.getBoundingClientRect().bottom > 120; });
      if (here) sessionStorage.setItem("rv-at", here.id);
      location.reload();
    }).catch(function () {});
  }
  setInterval(fresh, 60000);
  document.addEventListener("visibilitychange", fresh);
  window.addEventListener("pageshow", function (e) { if (e.persisted) fresh(); });
  window.cgReviewFresh = fresh;
  list.addEventListener("submit", function (e) {  // "What is it?" searches as you type
    if (e.target.closest(".rv-fix")) e.preventDefault();
  });
  var back = sessionStorage.getItem("rv-at"), kept = back && document.getElementById(back);
  sessionStorage.removeItem("rv-at");
  if (kept) kept.scrollIntoView({ block: "start" });
  else if (!location.hash) {
    var first = document.querySelector('.rv[data-v="0"]');
    if (first && first !== document.querySelector(".rv")) first.scrollIntoView({ block: "start" });
  }
})();
