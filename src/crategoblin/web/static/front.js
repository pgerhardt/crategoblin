// The small picture of a crate's front record: a tap shows it large, over the page. Runs before
// sheet.js and nav.js, so a tap on it never opens the row it sits in.
(function () {
  var box = null, from = null;
  function close() { if (box) { box.remove(); box = null; if (from) from.focus({ preventScroll: true }); from = null; } }
  function show(el) {
    close();
    from = el;
    box = document.createElement("div");
    box.className = "front-big";
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-label", el.dataset.frontName || "Front record");
    var b = document.createElement("button");
    b.type = "button"; b.className = "front-close"; b.setAttribute("aria-label", "Close"); b.textContent = "✕";
    var img = document.createElement("img");
    img.alt = el.dataset.frontName || ""; img.src = el.dataset.front;
    var p = document.createElement("p");
    p.textContent = el.dataset.frontName || "";
    box.appendChild(b); box.appendChild(img); box.appendChild(p);
    document.body.appendChild(box);
    b.focus({ preventScroll: true });
  }
  // an artist's name in a row: to the page of everything by them, not the row's record
  function go(e) {
    var el = e.target.closest && e.target.closest("[data-go]");
    if (!el) return false;
    e.preventDefault(); e.stopImmediatePropagation();
    var a = document.createElement("a");
    a.href = el.dataset.go; a.hidden = true;
    document.body.appendChild(a); a.click(); a.remove();  // a plain link: nav.js may swap it in
    return true;
  }
  window.addEventListener("click", function (e) {
    if (box) { e.preventDefault(); e.stopImmediatePropagation(); return close(); }
    if (go(e)) return;
    var el = e.target.closest && e.target.closest("[data-front]");
    if (!el) return;
    e.preventDefault(); e.stopImmediatePropagation();
    show(el);
  }, true);
  window.addEventListener("keydown", function (e) {
    if (box) {
      if (e.key === "Escape" || e.key === "Enter" || e.key === " ") { e.preventDefault(); close(); }
      if (e.key !== "Tab") e.stopImmediatePropagation(); else e.preventDefault();
      return;
    }
    if ((e.key === "Enter" || e.key === " ") && go(e)) return;
    var el = (e.key === "Enter" || e.key === " ") && e.target.closest && e.target.closest("[data-front]");
    if (el) { e.preventDefault(); e.stopImmediatePropagation(); show(el); }
  }, true);
})();
