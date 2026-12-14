// Fix match ("What is it?"): after Wrong, typing searches the box's own Discogs catalog
// (title / artist, a catalog number, or a pasted Discogs link) and lists up to 8 entries,
// albums first, plus "use the name as typed". Tapping one only previews it ("Change to:
// ..." with its price); nothing is saved until "Use this match".
(function () {
  var timer = 0, ask = 0;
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
    var what = (c.fmt || "") + (c.master ? " album" : " pressing");
    if (c.master && c.pressings > 1) what += " (" + c.pressings + " pressings)";
    var bits = [what.trim(), c.year, c.master ? "" : c.country, c.label, c.catno]
      .filter(function (x) { return x; });
    return bits.join(" · ");
  }
  function show(form, results, q) {
    var ul = listOf(form);
    ul.textContent = "";
    if (!q) return;
    if (!results.length) {
      var none = document.createElement("li");
      none.className = "quiet fm-none";
      none.textContent = "Nothing in the catalog for that.";
      ul.appendChild(none);
    }
    results.forEach(function (c) {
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
      d.textContent = line(c);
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
  document.addEventListener("input", function (e) {
    var input = e.target, form = input.closest && input.closest("form.sh-fix, form.rv-fix");
    if (!form || input.name !== "correction") return;
    var at = where(form);
    if (!at) return;
    var pick = form.querySelector("[name=pick]");
    if (pick) pick.value = "";  // typing again: the earlier pick no longer stands
    clearTimeout(timer);
    var q = input.value.trim(), mine = ++ask;
    timer = setTimeout(function () {
      if (q.length < 2) { show(form, [], ""); return; }
      fetch("/jobs/" + at.job + "/fixsearch?q=" + encodeURIComponent(q), { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : { results: [] }; })
        .then(function (d) { if (mine === ask) show(form, d.results || [], q); })
        .catch(function () {});
    }, 200);
  });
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
    p.appendChild(document.createTextNode("Change to: "));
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
    var note = at.host.querySelector(".sh-saved, .rv-saved");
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
      var said = "Changed to " + b.dataset.name.replace(" - ", " \u2013 ") + ".";
      if (note) note.textContent = said;
      if (at.host.classList.contains("rv") && window.cgReviewLeave) {
        window.cgReviewLeave(at.host, said, function () { return window.cgReviewRate(at.host, -1, "", ""); });
        return;
      }
      // the sheet redraws with the price looked up for it (a moment for a new one)
      if (window.cgSheetReload && at.host.classList.contains("sh")) {
        setTimeout(function () { window.cgSheetReload(at.job, at.rkey); }, 1500);
      }
    }).catch(function () {
      b.disabled = false;
      if (note) note.textContent = "Not saved: no connection? Tap it again.";
    });
  });
})();
