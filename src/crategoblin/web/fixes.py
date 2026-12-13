"""The owner's corrections, shown where the record is shown.

A verdict can carry a fix: Correct with a catalog-number fix ("Jamie 1320"), or Incorrect
with the real name ("Al Martino - Merry-Go-Round"). When the fix names one Discogs release
in the local catalog, the record is shown as that release: its number, its name and its
price (a read-only lookup, cached), marked "corrected by you". ranked.json is left as it
is; this is applied when a page reads it, like the thumbs, so a re-run never loses it.
A fix that names no single release still shows what the owner wrote, without a price.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.price.discogs import Client, DiscogsError
from crategoblin.price.rank import tier

WORD = re.compile(r"[0-9a-z]+")


def key(s: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (s or "").lower())


def split_fix(fix: str) -> tuple[str, str]:
    """"Jamie 1320" -> ("Jamie", "1320"); "United Artists XW077" -> ("United Artists",
    "XW077"); "45-R298" -> ("", "45-R298"): the number is the last word with a digit."""
    words = (fix or "").split()
    for i in range(len(words) - 1, -1, -1):
        if any(c.isdigit() for c in words[i]):
            j = i
            while j > 0 and any(c.isdigit() for c in words[j - 1]) and not words[j - 1].isalpha():
                j -= 1  # "45 R298" keeps both words
            return " ".join(words[:j]), " ".join(words[j:])
    return "", fix.strip()


def same_catno(a: str, b: str) -> bool:
    """Equal, or one ends the other with a prefix or suffix letter code (F-55914 / 55914,
    B-895 / 895, 45-R298 / 45-R298-49)."""
    a, b = key(a), key(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return (len(short) >= 3 and any(c.isdigit() for c in short)
            and (long_.endswith(short) or long_.startswith(short))
            and not long_.replace(short, "", 1).isdigit())


def clean_artist(a: str) -> str:
    a = re.sub(r"\s*\(\d+\)", "", a or "")          # Discogs "(2)"
    return re.sub(r"^the\s+", "", a.strip(), flags=re.IGNORECASE).lower()


def same_artist(a: str, b: str, at_least: float = 85) -> bool:
    a, b = clean_artist(a), clean_artist(b)
    return bool(a and b) and fuzz.token_set_ratio(a, b) >= at_least


class Fixes:
    def __init__(self, cfg: dict, root: Path, client: Client | None = None,
                 catalog: Path | None = None, cached: Client | None = None):
        dcfg = cfg.get("discogs") or {}
        self.tiers = cfg.get("tiers") or {}
        cache = root / dcfg.get("cache_dir", "data/discogs_api")
        self.client = client or (Client(dcfg, cache) if dcfg else None)
        # pages draw from the cache only (an empty token never reaches the network)
        self.cached = cached or (Client(dcfg, cache, token="") if dcfg else None)
        db = catalog or root / "data" / "discogs" / "catalog.db"
        self.db = (sqlite3.connect(f"file:{db}?mode=ro", uri=True, check_same_thread=False)
                   if db.exists() else None)
        self._lock = threading.Lock()
        self._memo: dict[tuple, dict | None] = {}

    def _fts(self, query: str) -> list[tuple]:
        if self.db is None:
            return []
        with self._lock:
            try:
                return self.db.execute(
                    "select r.release_id, r.master_id, r.artist, r.title, r.label, r.catno "
                    "from releases_fts f join releases r on r.release_id = f.rowid "
                    "where releases_fts match ? limit 200", (query,)).fetchall()
            except sqlite3.Error:
                return []

    @staticmethod
    def _q(col: str, text: str) -> str:
        words = WORD.findall((text or "").lower())
        return " AND ".join(f'{col}:"{w}"' for w in words)

    def by_catno(self, artist: str, fix: str, own: str = "") -> dict | None:
        """The release with this catalog number (and label, when given) by this artist; of
        several entries with that number, `own` (the pressing the app matched) when it is
        one of them, else the first entered."""
        memo = ("catno", artist, fix, own)
        if memo in self._memo:
            return self._memo[memo]
        label, num = split_fix(fix)
        out, k = None, key(num)
        if len(k) >= 3:
            # the number as a word ("55914" for F-55914, "895" for B-895), then compared whole
            words = WORD.findall(num.lower())
            rows = self._fts(self._q("catno", max(words, key=len)))
            rows = [r for r in rows if same_catno(r[5], num) and same_artist(r[2], artist)]
            if label:
                rows = [r for r in rows if same_artist(r[4], label, 80)] or rows
            exact = [r for r in rows if key(r[5]) == k]
            rows = exact or rows
            if rows:
                # one catalog number, several Discogs entries (stock, promo, a second
                # pressing plant): the first entered stands for them, and says so
                pick = next((r for r in rows if str(r[0]) == own), None) or min(
                    rows, key=lambda r: r[0])
                out = {**self._row(pick), "entries": len(rows),
                       "own": str(pick[0]) == own}
        self._memo[memo] = out
        return out

    @staticmethod
    def _row(r: tuple) -> dict:
        return {"release_id": str(r[0]), "master_id": str(r[1] or ""), "artist": r[2],
                "title": r[3], "label": r[4], "catno": r[5]}

    def price(self, release_id: str, fetch: bool) -> dict:
        """Lowest asking price, copies for sale, want and have: from the cache, and from
        Discogs (read-only) only when `fetch` (never while a page is being drawn)."""
        c = self.client if fetch else self.cached
        if c is None:
            return {}
        try:
            d = c.release(release_id)
        except DiscogsError:
            return {}
        com = d.get("community") or {}
        return {"value": d.get("lowest_price"), "for_sale": d.get("num_for_sale") or 0,
                "want": com.get("want") or 0, "have": com.get("have") or 0}

    def resolve(self, rec: dict, fix: dict) -> dict | None:
        """What the owner's fix names: {"artist", "title", "catno", "release"?}, or None."""
        v = fix.get("verdict")
        if v == 1 and fix.get("catno_fix"):
            own = str(rec.get("id")) if rec.get("kind") == "release" else ""
            rel = self.by_catno(rec.get("artist") or "", fix["catno_fix"], own)
            return {"artist": rec.get("artist"), "title": rec.get("title"),
                    "catno": split_fix(fix["catno_fix"])[1], "said": fix["catno_fix"],
                    "release": rel}
        if v == -1 and fix.get("correction"):
            artist, _, title = fix["correction"].partition(" - ")
            note = re.search(r"\(([^)]*\d[^)]*)\)\s*$", title)  # "(RCA Victor CEP-6144X)"
            title = re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()  # "(side 3)"
            # a name alone can name another format of the same song (Tango on a 10" LP
            # for the EP): only a catalog number in the correction picks the release
            rel = self.by_catno(artist.strip(), note.group(1)) if note else None
            # without a release, no number: the one read belongs to the doubtful reading
            return {"artist": artist.strip(), "title": title or artist.strip(),
                    "catno": rel["catno"] if rel else "", "said": fix["correction"],
                    "release": rel}
        return None

    def warm(self, rec: dict, fix: dict) -> None:
        """Look the named release's price up now (when a verdict is saved)."""
        got = self.resolve(rec, fix)
        if got and got["release"]:
            self.price(got["release"]["release_id"], fetch=True)

    def apply(self, recs: list[dict], reviewed: dict[str, dict], rkey) -> list[dict]:
        """Copies of the records with this person's fixes shown (only fixes of the record
        as it is named now: a re-run that names the moment differently leaves them out)."""
        out = []
        for r in recs:
            fix = reviewed.get(rkey(r))
            got = None
            if fix and (fix.get("kind"), str(fix.get("id"))) == (r.get("kind"), str(r.get("id"))):
                got = self.resolve(r, fix)
            if not got:
                out.append(r)
                continue
            was = {k: r.get(k) for k in ("artist", "title", "catno", "value")}
            r = {**r, "artist": got["artist"] or r.get("artist"),
                 "title": got["title"] or r.get("title"),
                 "catno": got["catno"] or ("" if fix["verdict"] == -1 else r.get("catno")),
                 "corrected": got["said"],
                 "corrected_was": was}
            rel = got["release"]
            if rel:
                p = self.price(rel["release_id"], fetch=False)
                r.update(fixed_url=f"https://www.discogs.com/release/{rel['release_id']}",
                         catno=rel["catno"] or r["catno"], check=False, big=False,
                         check_pressing=False, confirmed=True)
                if p:
                    r.update(value=p["value"], price_for_sale=p["for_sale"],
                             for_sale=p["for_sale"], want=p["want"], have=p["have"],
                             tier=tier(p["value"], self.tiers) if self.tiers else r.get("tier"),
                             rough=False, value_high=None, trust="ok", flip=False,
                             source="lowest asking price, the pressing you named" + (
                                 f" (first of {rel['entries']} Discogs entries with that number)"
                                 if rel.get("entries", 1) > 1 and not rel.get("own") else ""))
                else:
                    r.update(value=None, tier="", flip=False, source="price not looked up yet")
            elif got.get("artist") != was["artist"] or got.get("title") != was["title"]:
                r.update(value=None, tier="", flip=False, fixed_url="",
                         source="no single Discogs release found for your name")
            out.append(r)
        return out
