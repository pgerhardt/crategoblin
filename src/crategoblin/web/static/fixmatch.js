// Fix match ("What is it?"): after Wrong, typing searches the box's own Discogs catalog
// (title / artist, a catalog number, or a pasted Discogs link) and lists up to 8 entries,
// albums first, plus "use the name as typed". Tapping one only previews it ("Change to:
// ..." with its price); nothing is saved until "Use this match".
(function () {
  var timer = 0, ask = 0;  // the newest search of a box is the one it shows (form.cgAsk)
  function where(form) {
    var host = form.closest("[data-job][data-rkey]");
    return host && { job: host.dataset.job, rkey: host.dataset.rkey, host: host };
  }
  function listOf(form) {
    var ul = form.nextElementSibling;
    if (!ul || !ul.classList.contains("fm-list")) {
      ul = document.createElement("ul");
      ul.className = "fm-list";
      form.after(ul);
    }
    return ul;
  }
  // what tells entries apart first: format and year, then label and number
  function line(c) {
    var what = (c.fmt || "") + (!c.master ? " pressing" : c.fmt === "LP" ? " album" : "");
    if (c.master && c.pressings > 1) what += " (" + c.pressings + " pressings)";
    var bits = [what.trim(), c.year, c.master ? "" : c.country, c.label, c.catno]
      .filter(function (x) { return x; });
    return bits.join(" · ");
  }
  // `heads`: {index: heading} over the results that follow it
  function show(form, results, q, heads) {
    var ul = listOf(form);
    ul.textContent = "";
    if (!q) return;
    if (!results.length) {
      var none = document.createElement("li");
      none.className = "quiet fm-none";
      none.textContent = "No word of that is in the catalog.";
      ul.appendChild(none);
    }
    results.forEach(function (c, i) {
      if (heads && heads[i]) {
        var h = document.createElement("li");
        h.className = "quiet fm-head"; h.textContent = heads[i];
        ul.appendChild(h);
      }
      var li = document.createElement("li");
      var b = document.createElement("button");
      b.type = "button";
      b.className = "fm-item";
      b.dataset.ref = c.ref;
      b.dataset.name = c.artist + " - " + c.title;
      b.dataset.detail = [c.label, c.year].filter(function (x) { return x; }).join(", ");
      b.dataset.price = c.price || "";
      if (c.thumb) {
        var img = document.createElement("img");
        img.src = c.thumb; img.alt = ""; img.loading = "lazy";
        b.appendChild(img);
      } else {
        var blank = document.createElement("span");
        blank.className = "fm-blank";
        b.appendChild(blank);
      }
      var t = document.createElement("span");
      t.className = "fm-text";
      var n = document.createElement("strong");
      n.textContent = c.artist + " \u2013 " + c.title;
      var d = document.createElement("span");
      d.className = "quiet";
      d.textContent = (c.why ? c.why + " \u00b7 " : "") + line(c);
      t.appendChild(n); t.appendChild(d);
      b.appendChild(t);
      li.appendChild(b);
      ul.appendChild(li);
    });
    var li2 = document.createElement("li"), typed = document.createElement("button");
    typed.type = "button"; typed.className = "fm-item fm-typed linkish";
    typed.dataset.ref = ""; typed.dataset.name = q;
    typed.textContent = "Use \u201c" + q + "\u201d as the name (not linked to Discogs)";
    li2.appendChild(typed); ul.appendChild(li2);
  }
  // `whole`: only entries with every word (for the app's guess); else the closest, with why
  function find(at, q, whole) {
    return fetch("/jobs/" + at.job + "/fixsearch?q=" + encodeURIComponent(q) + (whole ? "&whole=1" : ""), { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : { results: [] }; })
      .then(function (d) { var all = d.results || []; all.heads = d.heads; return all; });
  }
  // "Name it" on a record without a name: the app's guess goes in the box and is searched
  // at once. When no entry fits all of it, the closest ones (web/closest.py), in groups
  // that say so. Nothing is saved here. True when there was a guess to fill in.
  window.cgFixGuess = function (form) {
    var at = where(form), input = form.querySelector("[name=correction]");
    var artist = form.dataset.artist || "", title = form.dataset.title || "";
    if (!at || input.value || !(artist || title)) return false;
    var q = [artist, title].filter(Boolean).join(" - "), mine = form.cgAsk = ++ask;
    clearTimeout(timer);
    input.value = q;
    note(form, true);
    var wait = document.createElement("li");
    wait.className = "quiet fm-none"; wait.textContent = "Searching\u2026";
    listOf(form).replaceChildren(wait);
    find(at, q, true).then(function (all) {
      if (mine !== form.cgAsk) return;
      if (all.length) { show(form, all, q); return; }
      var d = form.dataset, ask4 = { artist: artist, title: title, catno: d.catno || "", label: d.label || "" };
      return fetch("/jobs/" + at.job + "/closest?" + new URLSearchParams(ask4), { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : { groups: [] }; }).then(function (d) {
          if (mine !== form.cgAsk) return;
          var rows = [], heads = {};
          (d.groups || []).forEach(function (g) { heads[rows.length] = g.head; rows = rows.concat(g.results); });
          show(form, rows, q, heads);
        });
    }).catch(function () {
      if (mine === form.cgAsk) wait.textContent = "Not searched: no connection? Change the text to try again.";
    });
    return true;
  };
  // undone: the box as it was before it was opened, so "Name it" fills the guess in again
  window.cgFixReset = function (form) {
    var box = form.parentNode.querySelector(".fm-preview");
    form.cgAsk = ++ask;
    if (box) box.hidden = true;
    form.querySelector("[name=correction]").value = "";
    form.querySelector("[name=pick]").value = "";
    show(form, [], ""); note(form, false);
  };
  function note(form, on) {  // the line that says the text is a guess
    var p = form.previousElementSibling;
    if (p && p.classList.contains("rv-guess")) p.hidden = !on;
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".rv-clear");
    if (!b) return;
    var form = b.closest("form"), input = form.querySelector("[name=correction]");
    var box = form.parentNode.querySelector(".fm-preview");
    if (box) box.hidden = true;
    input.value = "";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    show(form, [], "");
    input.focus({ preventScroll: true });
  });
  document.addEventListener("input", function (e) {
    var input = e.target, form = input.closest && input.closest("form.sh-fix, form.rv-fix");
    if (!form || input.name !== "correction") return;
    var at = where(form);
    if (!at) return;
    var pick = form.querySelector("[name=pick]");
    note(form, false);
    if (pick) pick.value = "";  // typing again: the earlier pick no longer stands
    clearTimeout(timer);
    var q = input.value.trim(), mine = form.cgAsk = ++ask;
    timer = setTimeout(function () {
      if (q.length < 2) { show(form, [], ""); return; }
      find(at, q).then(function (d) { if (mine === form.cgAsk) show(form, d, q, d.heads); })
        .catch(function () {});
    }, 200);
  });
  function blank(form) { return !!form.closest(".rv-blank"); }
  function preview(form, b) {
    var box = form.parentNode.querySelector(".fm-preview");
    if (!box) {
      box = document.createElement("div");
      box.className = "fm-preview";
      listOf(form).after(box);
    }
    box.textContent = "";
    var p = document.createElement("p");
    var name = b.dataset.name.replace(" - ", " \u2013 ");
    p.appendChild(document.createTextNode(blank(form) ? "Name it: " : "Change to: "));
    var strong = document.createElement("strong"); strong.textContent = name; p.appendChild(strong);
    if (b.dataset.detail) p.appendChild(document.createTextNode(" (" + b.dataset.detail + ")"));
    box.appendChild(p);
    var pr = document.createElement("p"); pr.className = "quiet";
    pr.textContent = b.dataset.ref ? (b.dataset.price || "Price looked up once you use it.")
      : "Saved as a name only: no Discogs link and no price.";
    box.appendChild(pr);
    var use = document.createElement("button");
    use.type = "button"; use.className = "fm-use"; use.textContent = "Use this match";
    use.dataset.ref = b.dataset.ref; use.dataset.name = b.dataset.name;
    box.appendChild(use);
    box.hidden = false;
    use.focus({ preventScroll: true });
  }
  document.addEventListener("click", function (e) {
    var it = e.target.closest && e.target.closest(".fm-item");
    if (!it) return;
    var form = it.closest(".fm-list").previousElementSibling;
    preview(form, it);
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".fm-use");
    if (!b) return;
    var box = b.closest(".fm-preview"), form = box.parentNode.querySelector("form.sh-fix, form.rv-fix");
    var ul = listOf(form), at = where(form);
    if (!at) return;
    var said_at = at.host.querySelector(".sh-saved, .rv-saved");
    var body = "rkey=" + encodeURIComponent(at.rkey) + "&verdict=-1&correction=" +
      encodeURIComponent(b.dataset.name) + (b.dataset.ref ? "&pick=" + encodeURIComponent(b.dataset.ref) : "");
    b.disabled = true;
    fetch("/jobs/" + at.job + "/rate", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: body
    }).then(function (r) {
      if (!r.ok) throw r;
      form.querySelector("[name=correction]").value = b.dataset.name;
      var pick = form.querySelector("[name=pick]");
      if (pick) pick.value = b.dataset.ref;
      ul.textContent = "";
      box.hidden = true;
      var said = (blank(form) ? "Named " : "Changed to ") + b.dataset.name.replace(" - ", " \u2013 ") + ".";
      if (said_at) said_at.textContent = said;
      if (at.host.classList.contains("rv") && window.cgReviewLeave) {
        window.cgReviewLeave(at.host, said, function () { return window.cgReviewRate(at.host, at.host.classList.contains("rv-blank") ? 0 : -1, "", ""); });
        return;
      }
      // the sheet redraws with the price looked up for it (a moment for a new one)
      if (window.cgSheetReload && at.host.classList.contains("sh")) {
        setTimeout(function () { window.cgSheetReload(at.job, at.rkey); }, 1500);
      }
    }).catch(function () {
      b.disabled = false;
      if (said_at) said_at.textContent = "Not saved: no connection? Tap it again.";
    });
  });
})();
