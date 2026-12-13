// The crate player: plays the 30-second previews of a list (a crate in filming order, a
// visit's records or Finds in their current sort, Favorites), one after another. It lives
// outside <main>, so while it plays a tap on a link swaps the page in place (nav.js) and
// the music goes on. Lock-screen and headphone buttons through the Media Session API.
// Its queue and place are kept in localStorage, so a reload shows it again, paused.
(function () {
  if (window.cgPlayer) return;
  var box = document.getElementById("player");
  if (!box) return;
  var audio = box.querySelector("audio");
  var el = function (sel) { return box.querySelector(sel); };
  var KEY = "cgPlayer";
  var st = { queue: [], i: 0, at: 0 };   // queue items: {u, title, artist, img, open}
  var got = {};                          // preview url -> answer (or false: none)
  var asking = {};

  function save() {
    try {
      localStorage.setItem(KEY, JSON.stringify({ queue: st.queue, i: st.i,
        at: audio.currentTime || 0 }));
    } catch (e) {}
  }

  function lookup(item) {
    if (!item) return Promise.resolve(false);
    if (got[item.u] !== undefined) return Promise.resolve(got[item.u]);
    if (asking[item.u]) return asking[item.u];
    asking[item.u] = fetch(item.u, { credentials: "same-origin" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (p) { got[item.u] = p && p.found ? p : false; return got[item.u]; })
      .catch(function () { return false; })
      .then(function (v) { delete asking[item.u]; return v; });
    return asking[item.u];
  }

  // look the next two up while this one plays (the box paces Apple; nothing stalls)
  function ahead(from) {
    var n = from + 1;
    lookup(st.queue[n]).then(function () { return lookup(st.queue[n + 1]); });
  }

  function show(item, p) {
    box.hidden = false;
    document.body.classList.add("playing");
    el(".pl-title").textContent = item.title;
    el(".pl-artist").textContent = item.artist + (p && p.track && p.track !== item.title
      ? " · " + p.track : "");
    var img = el(".pl-img");
    if (item.img) { img.src = item.img; img.hidden = false; } else { img.hidden = true; }
    el(".pl-open").href = item.open || "#";
    var apple = el(".pl-apple");
    apple.href = (p && p.apple_url) || "https://music.apple.com";
    var heart = el(".pl-heart");
    heart.disabled = !p;
    heart.setAttribute("aria-pressed", p && p.fav ? "true" : "false");
    if ("mediaSession" in navigator && window.MediaMetadata) {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: (p && p.track) || item.title, artist: item.artist,
        album: (p && p.album) || "", artwork: item.img ? [{ src: new URL(item.img,
          location.href).href, sizes: "300x300", type: "image/jpeg" }] : [] });
    }
  }

  var tries = 0;
  function play(i, start, at) {
    if (i < 0 || i >= st.queue.length) { stop(false); return; }
    st.i = i;
    var item = st.queue[i];
    show(item, got[item.u] || null);
    el(".pl-where").textContent = (i + 1) + " of " + st.queue.length;
    lookup(item).then(function (p) {
      if (st.i !== i) return;               // skipped meanwhile
      if (!p) {                             // no preview: the next one
        if (++tries > st.queue.length) { stop(false); return; }
        return play(i + (dir || 1), start);
      }
      tries = 0;
      show(item, p);
      if (audio.dataset.u !== item.u) {
        audio.src = p.preview_url;
        audio.dataset.u = item.u;
      }
      if (at) audio.currentTime = at;
      if (start) audio.play().catch(function () { paused(); });
      save();
      ahead(i);
    });
  }
  var dir = 1;

  function paused() {
    window.cgPlaying = !audio.paused;
    el(".pl-play").setAttribute("aria-label", audio.paused ? "Play" : "Pause");
    el(".pl-play").classList.toggle("on", !audio.paused);
    if ("mediaSession" in navigator) {
      navigator.mediaSession.playbackState = audio.paused ? "paused" : "playing";
    }
  }

  function stop(clear) {
    audio.pause();
    paused();
    if (clear) {
      st.queue = []; st.i = 0; box.hidden = true;
      document.body.classList.remove("playing");
      try { localStorage.removeItem(KEY); } catch (e) {}
    }
  }

  // a list on the page, in its order: rows carrying data-play
  function listFrom(root, order) {
    var rows = Array.prototype.slice.call(root.querySelectorAll("[data-play]"));
    if (order === "t") {
      rows.sort(function (a, b) { return parseFloat(a.dataset.t) - parseFloat(b.dataset.t); });
    }
    var seen = {};
    return rows.map(function (r) {
      var img = r.querySelector("img.th");
      return { u: r.dataset.play, open: r.dataset.open || r.getAttribute("href") || "",
        title: (r.querySelector(".title") || {}).textContent || "",
        artist: (r.querySelector(".artist") || {}).textContent || "",
        img: img ? img.getAttribute("src") : "" };
    }).filter(function (x) { return !seen[x.u] && (seen[x.u] = true); });
  }

  window.cgPlayer = {
    start: function (root, order, from) {
      st.queue = listFrom(root || document, order);
      if (!st.queue.length) return;
      dir = 1; tries = 0;
      var i = from ? st.queue.findIndex(function (x) { return x.u === from; }) : 0;
      play(Math.max(0, i), true);
    }
  };

  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-play-list]");
    if (!b) return;
    e.preventDefault();
    var root = document.querySelector(b.dataset.playList) || document.querySelector("main");
    window.cgPlayer.start(root, b.dataset.order || "");
  });

  el(".pl-play").addEventListener("click", function () {
    if (!audio.src) return play(st.i, true);
    if (audio.paused) audio.play().catch(paused); else audio.pause();
  });
  el(".pl-next").addEventListener("click", function () { dir = 1; play(st.i + 1, true); });
  el(".pl-prev").addEventListener("click", function () {
    if (audio.currentTime > 3) { audio.currentTime = 0; return; }
    dir = -1; play(st.i - 1, true);
  });
  el(".pl-close").addEventListener("click", function () { stop(true); });
  el(".pl-heart").addEventListener("click", function () {
    var item = st.queue[st.i], h = el(".pl-heart");
    if (!item) return;
    var on = h.getAttribute("aria-pressed") !== "true";
    var u = new URL(item.u, location.href);
    var body = new URLSearchParams({ t: u.searchParams.get("t"), on: on ? "1" : "0" });
    fetch(u.pathname.replace(/\/preview$/, "/favorite"), { method: "POST",
      credentials: "same-origin", body: body }).then(function (r) {
      if (!r.ok) return;
      h.setAttribute("aria-pressed", on ? "true" : "false");
      if (got[item.u]) got[item.u].fav = on;
    });
  });
  el(".pl-open").addEventListener("click", function (e) {
    var href = el(".pl-open").getAttribute("href");
    if (!href || href === "#") { e.preventDefault(); return; }
    var item = st.queue[st.i];  // its row on this page: the record's sheet over the list
    var row = item && document.querySelector('a.rec[data-sheet][data-play="' + item.u + '"]');
    if (row && window.cgSheet) { e.preventDefault(); window.cgSheet.openRow(row); return; }
    if (window.cgGo) { e.preventDefault(); window.cgGo(href); }
  });

  audio.addEventListener("play", paused);
  audio.addEventListener("pause", function () { paused(); save(); });
  audio.addEventListener("ended", function () { dir = 1; play(st.i + 1, true); });
  window.addEventListener("pagehide", save);

  if ("mediaSession" in navigator) {
    var ms = navigator.mediaSession;
    try {
      ms.setActionHandler("play", function () { audio.play(); });
      ms.setActionHandler("pause", function () { audio.pause(); });
      ms.setActionHandler("nexttrack", function () { dir = 1; play(st.i + 1, true); });
      ms.setActionHandler("previoustrack", function () { dir = -1; play(st.i - 1, true); });
    } catch (e) {}
  }

  // back after a reload: the same queue and place, paused (browsers do not start sound
  // without a tap)
  try {
    var old = JSON.parse(localStorage.getItem(KEY) || "null");
    if (old && old.queue && old.queue.length) {
      st.queue = old.queue;
      play(Math.min(old.i || 0, old.queue.length - 1), false, old.at || 0);
    }
  } catch (e) {}
})();
