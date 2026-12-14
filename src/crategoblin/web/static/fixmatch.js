// Fix match: after Wrong, typing in the real-name field searches the box's own Discogs
// catalog (title / artist, a catalog number, or a pasted Discogs link) and lists up to 8
// entries; tapping one saves Wrong with that entry, so the record shows its name, price
// and the rest at once. Typing and Save without a pick still saves the name alone.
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
      none.textContent = "Nothing in the catalog for that. Save keeps the name as typed.";
      ul.appendChild(none);
      return;
    }
    results.forEach(function (c) {
      var li = document.createElement("li");
      var b = document.createElement("button");
      b.type = "button";
      b.className = "fm-item";
      b.dataset.ref = c.ref;
      b.dataset.name = c.artist + " - " + c.title;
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
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".fm-item");
    if (!b) return;
    var ul = b.closest(".fm-list"), form = ul.previousElementSibling, at = where(form);
    if (!at) return;
    var note = at.host.querySelector(".sh-saved, .rv-saved");
    var body = "rkey=" + encodeURIComponent(at.rkey) + "&verdict=-1&correction=" +
      encodeURIComponent(b.dataset.name) + "&pick=" + encodeURIComponent(b.dataset.ref);
    b.disabled = true;
    fetch("/jobs/" + at.job + "/rate", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/x-www-form-urlencoded" }, body: body
    }).then(function (r) {
      if (!r.ok) throw r;
      form.querySelector("[name=correction]").value = b.dataset.name;
      var pick = form.querySelector("[name=pick]");
      if (pick) pick.value = b.dataset.ref;
      ul.textContent = "";
      if (note) note.textContent = "Saved: " + b.dataset.name + " (corrected by you)";
      var title = at.host.querySelector(".rv-name, h3");
      if (title && at.host.classList.contains("rv")) title.textContent = b.dataset.name.replace(" - ", " \u2013 ");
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
