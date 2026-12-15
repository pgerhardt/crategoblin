"""Misprints: a pressing printed wrong, its own category (pmg, 2026-12-14: "misprints are
probably their own category"), apart from gems and Shiny variants, and no price claim.

A record shows the fact only when its own pressing is known (pinned or named by the
owner) and that pressing is a misprint: Discogs lists the format "Misprint" (the dump's
release-details table), or the owner ruled it ([[misprints.rulings]] in config.toml). An
album that merely has a misprint pressing somewhere is not marked (it would be noise).
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from pathlib import Path

from crategoblin.price.discogs import DiscogsError

RELEASE = re.compile(r"/release/(\d+)")


class Misprints:
    def __init__(self, details_db: Path | None, cfg: dict | None = None, cached=None):
        self.cfg = cfg or {}
        self.cached = cached  # a cache-only Discogs client: answers already fetched, no requests
        self.ruled = {str(x["release"]): str(x["why"]) for x in self.cfg.get("rulings") or []
                      if x.get("release") and x.get("why")}
        self.db = details_db if details_db and Path(details_db).exists() else None
        self._con = None
        self._lock = threading.Lock()

    def _live(self, rid: str) -> str | None:
        """The same, from the /releases answer already cached (newer than the dump: an
        edit made since counts, and a later dump cannot take it away)."""
        if self.cached is None or not rid.isdigit():
            return None
        try:
            d = self.cached.release(rid)
        except (DiscogsError, KeyError, OSError, ValueError):  # not fetched yet: say nothing
            return None
        for f in d.get("formats") or []:
            if "Misprint" in (f.get("descriptions") or []):
                return (f.get("text") or "").strip()
        return None

    def _dump(self, rid: str) -> str | None:
        """Discogs' word for a misprint release ('' when it says nothing more), or None."""
        if self.db is None or not rid.isdigit():
            return None
        with self._lock:
            if self._con is None:
                self._con = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True,
                                            check_same_thread=False)
            row = self._con.execute("select formats from details where release_id = ?",
                                    (int(rid),)).fetchone()
        if not row:
            return None
        for f in json.loads(row[0] or "[]"):
            if "Misprint" in (f.get("descriptions") or []):
                return (f.get("text") or "").strip()
        return None

    def formats(self, rid: str) -> str:
        """A release's format words, "LP, Album, Promo": the cached answer, else the dump."""
        d = None
        if self.cached is not None and rid.isdigit():
            try:
                d = self.cached.release(rid).get("formats")
            except (DiscogsError, KeyError, OSError, ValueError):
                d = None
        if d is None and self.db is not None and rid.isdigit():
            self._dump(rid)  # opens the table
            with self._lock:
                row = self._con.execute("select formats from details where release_id = ?",
                                        (int(rid),)).fetchone()
            d = json.loads(row[0] or "[]") if row else None
        return ", ".join(w for f in d or [] for w in f.get("descriptions") or [])

    def why(self, r: dict) -> str:
        if r.get("check") or r.get("wrong_only"):
            return ""
        ids = [str(i) for i in r.get("pressing_ids") or []]
        if r.get("kind") == "release":
            ids.append(str(r.get("id")))
        m = RELEASE.search(str(r.get("fixed_url") or ""))
        if m:
            ids = [m.group(1)]  # the pressing the owner named settles it
        for rid in ids:
            if rid in self.ruled:
                return self.ruled[rid]
        for rid in ids:
            got = self._live(rid)
            got = got if got is not None else self._dump(rid)
            if got is not None:
                return "Discogs lists this pressing as a misprint" + (f" ({got})" if got else "")
        return ""

    def annotate(self, recs: list[dict]) -> list[dict]:
        if not self.cfg.get("enabled", True):
            return recs
        for r in recs:
            w = self.why(r)
            if w:
                r["misprint"] = w
        return recs
