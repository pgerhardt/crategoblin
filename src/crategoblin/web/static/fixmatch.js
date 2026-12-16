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
    var above = form.nextElementSibling;  // "I can't tell" and "not on Discogs" stay above the matches
    if (!above || !above.classList.contains("rv-alts")) above = form;
    var ul = above.nextElementSibling;
    if (!ul || !ul.classList.contains("fm-list")) {
      ul = document.createElement("ul");
      ul.className = "fm-list";
      above.after(ul);
    }
    ul.cgForm = form;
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
      b.dataset.detail = line(c);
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
    typed.dataset.ref = ""; typed.dataset.name = q; typed.dataset.detail = "";
    typed.textContent = "Use \u201c" + q + "\u201d as the name (not linked to Discogs)";
    li2.appendChild(typed); ul.appendChild(li2);
    clearTimeout(form.cgLook);
    var mine = form.cgShown = ++ask;  // an answer for an earlier list is dropped
    form.cgLook = setTimeout(function () { look(form, results, mine); }, 500);  // typing has stopped
  }
  function el(tag, cls, text) {
    var x = document.createElement(tag);
    if (cls) x.className = cls;
    if (text) x.textContent = text;
    return x;
  }
  // once the list stands still: pictures for the grey squares, and what tells entries with
  // the same name apart (web/alike.py)
  function look(form, results, mine) {
    var at = where(form), ul = listOf(form), by = {};
    if (!at || !ul.isConnected || !results.length) return;
    function item(ref) { return ul.querySelector('.fm-item[data-ref="' + ref + '"]'); }
    results.forEach(function (c) {
      var k = (c.artist + "|" + c.title).toLowerCase().replace(/[^a-z0-9|]/g, "");
      (by[k] = by[k] || []).push(c);
    });
    Object.keys(by).forEach(function (k) {
      var g = by[k].slice(0, 5);
      if (g.length < 2) return;
      fetch("/jobs/" + at.job + "/alike?refs=" + g.map(function (c) { return c.ref; }).join(","),
        { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : {}; })
        .then(function (d) { if (d.each && mine === form.cgShown && item(g[0].ref)) alike(form, at, g, d, item, mine); })
        .catch(function () {});
    });
    results.forEach(function (c, i) {
      var b = item(c.ref), box = b && b.querySelector(".fm-blank");
      if (!box) return;
      if (i > 5) { box.remove(); return; }  // no picture asked for: no empty square either
      var img = new Image();
      img.alt = ""; img.onload = function () { if (box.isConnected) box.replaceWith(img); };
      img.onerror = function () { box.remove(); };
      img.src = "/art/" + c.release_id + "/0?t=1";
    });
  }
  // entries that read the same: one line for all, then one short row each, the entry's photo
  // beside the owner's still, what sets it apart, and its own button (no second step)
  function alike(form, at, g, d, item, mine) {
    var ul = listOf(form), shown = g.filter(function (c) { return d.each[c.ref]; });
    if (shown.length < 2) return;
    var head = el("li", "fm-group"), own = at.host.querySelector(".stepper img, .sh-pics img, img"), after = head;
    head.appendChild(el("strong", "", d.head));
    ul.insertBefore(head, item(shown[0].ref).closest("li"));
    shown.forEach(function (c) {
      var x = d.each[c.ref], old = item(c.ref).closest("li"), li = el("li", "fm-one"), pair = el("div", "fm-pair");
      li.dataset.ref = c.ref;
      [["On Discogs", x.pictures ? "/art/" + x.id + "/0" : ""], ["Yours", own ? own.src : ""]].forEach(function (p) {
        var f = el("figure"), im = new Image();
        im.alt = p[0]; im.onerror = function () { f.classList.add("none"); };
        if (p[1]) { im.src = p[1]; f.appendChild(im); } else f.classList.add("none");
        f.appendChild(el("figcaption", "", p[0])); pair.appendChild(f);
      });
      li.appendChild(pair);
      li.appendChild(el("p", "fm-line", x.line || x.note || "Discogs gives no difference for this one."));
      if (x.matrix) li.appendChild(el("p", "fm-mx", "Matrix: " + x.matrix));
      var m = el("p", "quiet fm-facts", x.have + " have, " + x.want + " want" +
        (x.price ? ", from " + x.price : ", none for sale") + " \u00b7 "), a = el("a", "fm-out", "Discogs " + x.id);
      a.href = "https://www.discogs.com/release/" + x.id; a.target = "_blank"; a.rel = "noopener noreferrer";
      m.appendChild(a); li.appendChild(m);
      if (x.more) {
        var more = el("details", "fm-more");
        more.appendChild(el("summary", "", "More from its notes")); more.appendChild(el("p", "quiet", x.more));
        li.appendChild(more);
      }
      var use = el("button", "fm-use", "Use this one");
      use.type = "button"; use.dataset.ref = c.ref; use.dataset.name = c.artist + " - " + c.title;
      li.appendChild(use);
      old.remove(); after.after(li); after = li;
    });
    if (d.either) {
      var any = el("li", "fm-cant"), e = el("button", "fm-use fm-either", "Can\u2019t tell: name it, leave the pressing open");
      e.type = "button"; e.dataset.ref = d.either; e.dataset.name = g[0].artist + " - " + g[0].title;
      any.appendChild(e); after.after(any);
    }
    fetch("/jobs/" + at.job + "/beside?rk=" + encodeURIComponent(at.rkey) + "&refs=" +
      shown.map(function (c) { return c.ref; }).join(","), { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : {}; }).then(function (b) {
        if (mine !== form.cgShown) return;
        shown.forEach(function (c) {
          var x = b[c.ref], li = ul.querySelector('.fm-one[data-ref="' + c.ref + '"]');
          if (!x || !x.mine || !li) return;
          var f = li.querySelectorAll(".fm-pair img");
          if (f[0]) f[0].src = "/art/" + d.each[c.ref].id + "/" + x.n;
          if (f[1]) f[1].src = "/jobs/" + at.job + "/beside/" + x.mine;
          if (x.where) li.querySelector(".fm-line").textContent = x.where + (x.fits ? ". Same as yours." :
            x.fits === false ? ". Not where yours has them." : ".");
          if (x.fits) li.classList.add("fits");
        });
      }).catch(function () {});
  }
  // `whole`: only entries with every word (for the app's guess); else the closest, with why
  function find(at, q, whole) {
    return fetch("/jobs/" + at.job + "/fixsearch?q=" + encodeURIComponent(q) + (whole ? "&whole=1" : "&rk=" + encodeURIComponent(at.rkey)), { credentials: "same-origin" })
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
  // "Is it this?" on a Review card or a record's sheet: the closest entry to what was read is
  // looked up once and drawn; its Yes button carries it. Nothing is saved here. `still`: may
  // it be shown (the owner has not begun to answer); `done`: drawn.
  window.cgIsIt = function (host, still, done) {
    var box = host.querySelector(".rv-isit");
    if (!box || box.dataset.asked) return;
    box.dataset.asked = "1";
    var d = box.dataset;
    fetch("/jobs/" + host.dataset.job + "/isit?" + new URLSearchParams({ artist: d.artist || "", title: d.title || "",
      catno: d.catno || "", label: d.label || "", rk: host.dataset.rkey }), { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw r; return r.json(); }).then(function (c) {
        if (!c.ref || !box.isConnected || !still()) return;
        var fits = c.fits || [], no = box.querySelector(".rv-isit-no"), img = box.querySelector("img");
        box.querySelector("b").textContent = c.artist + " \u2013 " + c.title;
        [["label", c.label], ["catno", c.catno]].forEach(function (x) {
          if (!x[1]) return;
          var e = document.createElement(fits.indexOf(x[0]) >= 0 ? "mark" : "span");
          e.textContent = x[1];
          if (no.childNodes.length) no.appendChild(document.createTextNode(" \u00b7 "));
          no.appendChild(e);
        });
        box.querySelector(".rv-isit-why").textContent = fits.length === 2 ? "Same label and number as yours."
          : fits[0] === "catno" ? "Same number as yours." : d.catno ? "Yours reads " + d.catno + ": check the number."
          : fits[0] === "label" ? "Same label as yours. No number read."
          : c.spelled ? "Every word of this name was read on yours. No number read." : "Only the name matches. No number read.";
        box.querySelector("a").href = "https://www.discogs.com/" + (c.ref[0] === "m" ? "master/" : "release/") + c.ref.slice(1);
        var yes = host.querySelector(".rv-yes");
        yes.dataset.ref = c.ref; yes.dataset.name = c.artist + " - " + c.title;
        img.onload = function () { img.hidden = false; };
        img.src = c.thumb ? "/art/" + c.release_id : "/art/" + c.release_id + "/0";
        box.hidden = false;
        if (done) done(c);
      }).catch(function () { delete box.dataset.asked; });  // asked again when it is next near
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
  function about(box, x) {
    var f = box.querySelector(".fm-about"), use = box.querySelector(".fm-use");
    f.textContent = "";
    f.appendChild(el("span", "", x.about));
    f.appendChild(el("span", "", "Matrix: " + (x.matrix || "none listed on Discogs")));
    var l = el("span", "quiet", x.price ? "From " + x.price + " \u00b7 " : ""), a = el("a", "fm-out", "Release " + x.id);
    a.href = "https://www.discogs.com/release/" + x.id; a.target = "_blank"; a.rel = "noopener noreferrer";
    l.appendChild(a); f.appendChild(l);
    if (use) use.scrollIntoView({ block: "nearest" });
  }
  function preview(form, b) {
    // right under the row that was tapped, which stays marked
    var ul = listOf(form), box = ul.querySelector(".fm-preview") || el("div", "fm-preview"), li = b.closest("li");
    ul.querySelectorAll("li.on").forEach(function (x) { x.classList.remove("on"); });
    li.classList.add("on");
    li.insertBefore(box, b.nextSibling);
    box.textContent = "";
    var p = document.createElement("p");
    var name = b.dataset.name.replace(" - ", " \u2013 ");
    p.appendChild(document.createTextNode(blank(form) ? "Name it: " : "Change to: "));
    var strong = document.createElement("strong"); strong.textContent = name; p.appendChild(strong);
    box.appendChild(p); box.cgRef = b.dataset.ref;
    // what to check against the label in hand: label and number, matrix, what sets it apart
    var facts = el("div", "fm-about"); box.appendChild(facts);
    facts.appendChild(el("span", "", b.dataset.detail));
    if (b.dataset.ref[0] === "m") facts.appendChild(el("span", "quiet", "The album; its pressing stays open."));
    var at = where(form);
    if (at && b.dataset.ref[0] === "r") {
      fetch("/jobs/" + at.job + "/alike?refs=" + b.dataset.ref, { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : {}; }).then(function (d) {
          var x = (d.each || {})[b.dataset.ref];
          if (x && box.cgRef === b.dataset.ref && !box.querySelector(".fm-out")) about(box, x);
        }).catch(function () {});
    }
    if (!b.dataset.ref) box.appendChild(el("p", "quiet", "Saved as a name only: no Discogs link and no price."));
    var use = document.createElement("button");
    use.type = "button"; use.className = "fm-use"; use.textContent = "Use this match";
    use.dataset.ref = b.dataset.ref; use.dataset.name = b.dataset.name;
    box.appendChild(use);
    box.hidden = false;
    use.focus({ preventScroll: true });
    use.scrollIntoView({ block: "nearest" });  // clear of the tab bar (scroll-margin, app.css)
  }
  document.addEventListener("click", function (e) {
    var it = e.target.closest && e.target.closest(".fm-item");
    if (!it) return;
    var form = it.closest(".fm-list").cgForm;
    preview(form, it);
  });
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".fm-use");
    if (!b) return;
    var ul = b.closest(".fm-list"), form = ul.cgForm;
    var at = where(form);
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
