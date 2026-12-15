"""The catalog entries closest to a guess that fits no entry as a whole ("Name it").

The app's reading of a cover is often a word off ("Songs of the Residency"), takes the label
for the artist ("The Longines Symphonette Society"), or is one song of several on a 45. So:
title words with one allowed to miss, the artist's words looked up as the label too, the songs
on 7-inch releases, and the catalog number; then a score ([name_search] in config.toml).
Measured in docs/guess-search-2026-12-15.md. Local catalog only, nothing is saved."""
from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path

from rapidfuzz import fuzz
from rapidfuzz.utils import default_process as plain

NOBODY = re.compile(r"(various|unknown|unreadable)", re.IGNORECASE)
# words that say nothing about which record it is
COMMON = frozenset(["the", "and", "of", "a", "an", "in", "to", "for", "with", "his", "her", "orchestra", "volume", "vol", "no", "from", "on", "by", "records", "various", "artists", "unknown", "artist", "society", "unreadable"])
COLS = ("r.release_id, r.master_id, r.artist, r.title, r.label, r.catno, r.year, r.country, r.fmt")


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"\w+", s.lower()) if len(w) > 1 or w.isdigit()]


def _telling(s: str, n: int) -> list[str]:
    return [w for w in _words(s) if w not in COMMON][:n]


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _any(words: list[str]) -> str:
    return "(" + " OR ".join(f'"{w}"' for w in words) + ")"


def _all(words: list[str]) -> str:
    return "(" + " AND ".join(f'"{w}"' for w in words) + ")"


class Closest:
    def __init__(self, con: sqlite3.Connection, lock: threading.Lock, cfg: dict,
                 sides: Path | None = None):
        self.con, self.lock, self.cfg = con, lock, cfg
        self.sides = (sqlite3.connect(f"file:{sides}?mode=ro", uri=True, check_same_thread=False)
                      if sides and sides.is_file() else None)

    def _ask(self, con, sql: str, args: tuple) -> list[tuple]:
        with self.lock:
            try:
                return con.execute(sql, args).fetchall()
            except sqlite3.Error:
                return []

    def _match(self, query: str, limit: int, ranked: bool = False) -> list[tuple]:
        return self._ask(self.con, f"select {COLS} from releases_fts f join releases r on "
                         "r.release_id = f.rowid where releases_fts match ? "
                         + ("order by rank " if ranked else "") + f"limit {int(limit)}", (query,))

    def _candidates(self, artist: str, title: str, catno: str, label: str, single: bool) -> dict:
        """{release id: (row, has the title as one of its songs)}"""
        tw = _telling(title, 8) or _words(title)[:4]
        who = _telling(f"{artist} {label}", 10)
        rows: dict[int, tuple] = {}

        def add(found, song=False):
            for r in found:
                rows[r[0]] = (r, song or (r[0] in rows and rows[r[0]][1]))
        if tw:
            add(self._match("title : " + _all(tw), 400))
            add(self._match("title : " + _any(tw), 200, True))
            if len(tw) > 2:  # one word read wrong
                for i in range(len(tw)):
                    add(self._match("title : " + _all(tw[:i] + tw[i + 1:]), 200))
            if who:
                add(self._match(f"title : {_any(tw)} AND {{artist label}} : {_any(who)}", 300, True))
            if single and self.sides is not None:
                for (rid,) in self._ask(self.sides, "select rowid from sides_fts where sides_fts "
                                        "match ? limit 400", (_all(tw),)):
                    add(self._ask(self.con, f"select {COLS} from releases r where r.release_id = ?",
                                  (rid,)), song=True)
        if len(_key(catno)) >= 4 and any(c.isdigit() for c in catno):
            add(self._match("catno : " + _all(re.findall(r"\w+", catno)), 400))
        return rows

    def _score(self, r: tuple, song: bool, artist: str, title: str, catno: str, label: str,
               single: bool) -> tuple[float, str]:
        """How close, and what to say about it when the name alone does not show why."""
        c, t, whole = self.cfg, plain(title), plain(r[3] or "")
        parts = [plain(p) for p in re.split(r" / | // |: |\(", r[3] or "")]
        ts = max([fuzz.token_sort_ratio(t, whole)]
                 + [c.get("part_weight", 0.97) * fuzz.token_sort_ratio(t, p) for p in parts])
        if len(_telling(title, 8)) >= 3:
            ts = max(ts, c.get("inside_weight", 0.9) * fuzz.token_set_ratio(t, whole))
        why = "has this song" if song and ts < c.get("song_score", 92) else ""
        if song:
            ts = max(ts, c.get("song_score", 92))
        by = fuzz.token_set_ratio(plain(artist), plain(r[2] or "")) if artist else 0
        on = max(fuzz.token_set_ratio(plain(x), plain(r[4] or "")) for x in (artist, label))
        on = 0.9 * on if on > c.get("label_ratio", 80) else 0
        num = (fuzz.ratio(_key(catno), _key(r[5])) if len(_key(catno)) >= 4 and r[5] else 0)
        s = c.get("title_weight", 0.6) * ts + c.get("artist_weight", 0.3) * max(by, on)
        if num >= 99 and ts > 50:
            s, why = s + c.get("same_number", 25), "same catalog number"
        elif num >= 80 and ts > 60:
            s += c.get("near_number", 12)
        return s + (c.get("same_format", 4) if (r[8] == "LP") != single else 0), why

    def find(self, artist: str, title: str, catno: str = "", label: str = "", kind: str = "lp",
             limit: int = 4) -> list[tuple[str, tuple, str]]:
        """[(ref, release row, why)], the closest first, one per album."""
        artist, single = "" if NOBODY.match(artist) else artist, kind == "45"
        got = []
        for r, song in self._candidates(artist, title, catno, label, single).values():
            s, why = self._score(r, song, artist, title, catno, label, single)
            got.append((s, r, why))
        out: list[tuple[str, tuple, str]] = []
        for _s, r, why in sorted(got, key=lambda x: -x[0]):
            ref = f"m{r[1]}" if r[1] else f"r{r[0]}"
            if all(ref != o[0] for o in out):
                out.append((ref, r, why))
                if len(out) == limit:
                    break
        return out
