"""Listen: a 30-second preview of a named record's best-known track, from the iTunes
Search API (no key), plus Apple Music and Spotify links (product plan, "Preview").

- Calls go from the box only, carry only artist / album / track text and a generic
  User-Agent, are cached on disk (data/preview/), and are paced (at most one every
  `gap_s` seconds, so under about 20 a minute) with a growing pause when Apple refuses.
- Looked up only when a record's details are opened: never in the naming or pricing
  path, and Apple being down only means no player.
- Matching is strict: the album (or, for a 45, the song) must match both artist and
  title closely; a miss shows no player. Compilations by "Various" are skipped.
- The track: the album's song that ranks highest in the artist's own iTunes song search
  (roughly popularity), else the album's first track. For a 45, the A-side song itself.
- Only the preview URL is kept (never audio); the player streams it from Apple and shows
  the Apple Music link beside it, as Apple's terms ask.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

from rapidfuzz import fuzz

from crategoblin.identify.catalog import normalize

SEARCH = "https://itunes.apple.com/search"
UA = "preview-lookup/0.1"
DEFAULTS = {"enabled": True, "gap_s": 3.0, "artist_min": 90, "title_min": 90,
            "timeout_s": 10, "country": "US", "cache_dir": "data/preview"}
_EXTRA = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")  # "(Deluxe Edition)", "[Remastered]"
_DISAMBIG = re.compile(r"\s*\(\d+\)$")             # Discogs "Artist (2)"
VARIOUS = {"various", "various artists"}


def clean(text: str) -> str:
    return normalize(_EXTRA.sub("", text or ""))


def same_artist(a: str, b: str, at_least: float) -> bool:
    a, b = clean(_DISAMBIG.sub("", a or "")), clean(b)
    a, b = re.sub(r"^the ", "", a), re.sub(r"^the ", "", b)
    return bool(a and b) and fuzz.token_set_ratio(a, b) >= at_least


def same_title(a: str, b: str, at_least: float) -> bool:
    """Close, and with the same numbers ("Class Of '65" is not "Class Of '68")."""
    a, b = clean(a), clean(b)
    return (bool(a and b) and fuzz.ratio(a, b) >= at_least
            and re.findall(r"\d+", a) == re.findall(r"\d+", b))


def spotify_url(artist: str, title: str) -> str:
    q = " ".join(x for x in (_DISAMBIG.sub("", artist or ""), title or "") if x)
    return "https://open.spotify.com/search/" + quote(q, safe="")


class Preview:
    def __init__(self, cfg: dict | None, root: Path, fetch=None):
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.on = bool(self.cfg["enabled"])
        self.cache = root / self.cfg["cache_dir"]
        self._fetch = fetch or self._http
        self._lock = threading.Lock()
        self._last = 0.0
        self._cool_until, self._strikes = 0.0, 0

    # ---- the network, paced -------------------------------------------------------

    def _http(self, params: dict) -> dict | None:
        import httpx

        r = httpx.get(SEARCH, params=params, headers={"User-Agent": UA},
                      timeout=float(self.cfg["timeout_s"]))
        if r.status_code in (403, 429) or r.status_code >= 500:
            raise RuntimeError(f"itunes {r.status_code}")
        r.raise_for_status()
        return r.json()

    def search(self, term: str, **extra) -> dict | None:
        """One iTunes search, from the cache when asked before. None while Apple is
        refusing or unreachable (not cached, so it is tried again later)."""
        params = {"term": term, "entity": "song", "limit": 50,
                  "country": self.cfg["country"], **extra}
        key = hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()
        f = self.cache / f"{key}.json"
        if f.exists():
            return json.loads(f.read_text())
        with self._lock:
            now = time.time()
            if now < self._cool_until:
                return None
            wait = self._last + float(self.cfg["gap_s"]) - now
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            try:
                got = self._fetch(params)
            except Exception as e:  # noqa: BLE001 - Apple down or refusing: no player
                self._strikes += 1
                self._cool_until = time.time() + min(3600, 30 * 2 ** self._strikes)
                print(f"preview: lookup paused ({type(e).__name__})", flush=True)
                return None
            self._strikes = 0
        self.cache.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"results": (got or {}).get("results") or []}))
        return got

    # ---- matching -----------------------------------------------------------------

    def find(self, artist: str, title: str, kind: str = "lp") -> dict | None:
        """{track, preview_url, apple_url, album} for a record, or None (no safe match,
        or Apple unavailable)."""
        if not self.on or not artist or not title or clean(artist) in VARIOUS:
            return None
        a_min, t_min = float(self.cfg["artist_min"]), float(self.cfg["title_min"])
        name = _DISAMBIG.sub("", artist)
        if kind == "45":
            title = title.split(" / ")[0]  # "A-side / B-side": the A-side song
        got = self.search(f"{name} {title}")
        songs = [s for s in (got or {}).get("results") or []
                 if s.get("previewUrl") and same_artist(artist, s.get("artistName", ""), a_min)]
        if kind == "45":
            pick = next((s for s in songs if same_title(title, s.get("trackName", ""), t_min)),
                        None)
            return self._out(pick)
        album = [s for s in songs if same_title(title, s.get("collectionName", ""), t_min)]
        if not album:
            return None
        top = self.search(name, attribute="artistTerm")
        order = [clean(s.get("trackName", "")) for s in (top or {}).get("results") or []
                 if same_artist(artist, s.get("artistName", ""), a_min)]
        ranked = [s for s in album if clean(s.get("trackName", "")) in order]
        if ranked:
            pick = min(ranked, key=lambda s: order.index(clean(s.get("trackName", ""))))
        else:
            pick = min(album, key=lambda s: (s.get("discNumber") or 1, s.get("trackNumber") or 99))
        return self._out(pick)

    @staticmethod
    def _out(s: dict | None) -> dict | None:
        if not s:
            return None
        return {"track": s.get("trackName", ""), "album": s.get("collectionName", ""),
                "preview_url": s["previewUrl"],
                "apple_url": s.get("trackViewUrl") or s.get("collectionViewUrl") or ""}
