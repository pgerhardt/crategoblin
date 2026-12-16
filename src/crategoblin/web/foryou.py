"""For you in the web app: each person's taste profile, and each record's details.

The profile comes from the person's Discogs collection and want list, read-only:
- the box's own Discogs account (the token in .env) for the box's person, the one the
  home network acts as (accounts.lan_user), who is the account's owner;
- nobody else yet: a linked Discogs account (settings) is identity-only so far, so other
  people get no For you until reading their lists with their own token is added.
Lists come from the Discogs cache when fresh (the pricing step refreshes them daily) and
are kept in memory for [for_you] refresh_minutes. A record's artists, labels, styles and
year come from its cached Discogs release (the one Good listen rated); the web app never
asks Discogs for a record.
"""
from __future__ import annotations

import os
import threading
import time
import urllib.parse
from pathlib import Path

from crategoblin.price import foryou
from crategoblin.price.discogs import Client, DiscogsError


class ForYou:
    def __init__(self, cfg: dict, root: Path, box_user, client: Client | None = None,
                 cache_only: Client | None = None):
        """`box_user()`: who the box's Discogs account belongs to ('' when nobody yet)."""
        self.cfg = cfg.get("for_you") or {}
        self.quest = cfg.get("quest") or {}
        dcfg = cfg.get("discogs") or {}
        cache = root / dcfg.get("cache_dir", "data/discogs_api")
        self.client = client or (Client(dcfg, cache) if dcfg else None)
        # record details: the cache only (an empty token never reaches the network)
        self.cached = cache_only or (Client(dcfg, cache, token="") if dcfg else None)
        self.box_user = box_user
        self._lock = threading.Lock()
        self._memo: dict[str, tuple[float, foryou.Profile | None]] = {}
        self._info: dict[str, dict] = {}
        self._owned: dict[str, list[dict]] = {}

    @property
    def on(self) -> bool:
        return (bool(self.cfg.get("enabled", True)) and self.client is not None
                and bool(self.client.token))  # no box token: no lists to read

    def profile(self, owner: str) -> foryou.Profile | None:
        if not self.on or not owner or owner != self.box_user():
            return None
        ttl = 60 * float(self.cfg.get("refresh_minutes", 60))
        with self._lock:
            at, prof = self._memo.get(owner, (0.0, None))
            if time.time() - at < ttl:
                return prof
            prof = self._load(owner)
            # a failed read is tried again after a few minutes, not on every page
            self._memo[owner] = (time.time() - (ttl - 300 if prof is None else 0), prof)
            return prof

    def collection(self, owner: str) -> list[dict]:
        """The person's Discogs collection as Discogs lists it, the latest added first."""
        return self._owned.get(owner, []) if self.profile(owner) else []

    def _load(self, owner: str) -> foryou.Profile | None:
        c = self.client
        age = float(self.quest.get("refresh_hours", 24)) / 24
        try:
            user = os.environ.get("DISCOGS_USER") or c.identity_username()
            u = urllib.parse.quote(user)
            owned = self._pages(f"/users/{u}/collection/folders/0/releases", "releases", age)
            wants = self._pages(f"/users/{u}/wants", "wants", age)
        except (DiscogsError, OSError, KeyError, ValueError) as e:
            print(f"for you: lists not read ({type(e).__name__})", flush=True)
            return None
        self._owned[owner] = sorted(owned, key=lambda e: str(e.get("date_added") or ""), reverse=True)
        return foryou.Profile.build(owned, wants)

    def _pages(self, path: str, key: str, age: float) -> list[dict]:
        out, page = [], 1
        while page <= 50:
            d = self.client.get(path, {"page": page, "per_page": 100}, max_age_days=age)
            out += d.get(key, [])
            if page >= int((d.get("pagination") or {}).get("pages", 1) or 1):
                break
            page += 1
        return out

    def info(self, r: dict) -> dict:
        """The record's cached Discogs release ({} when not cached)."""
        rid = r.get("fixed_release") or (
            r.get("id") if r.get("kind") == "release" else (r.get("common_ids") or [None])[0])
        if not rid or self.cached is None:
            return {}
        hit = self._info.get(str(rid))
        if hit is None:
            try:
                d = self.cached.get(f"/releases/{rid}", max_age_days=3650)
            except (DiscogsError, OSError, ValueError):
                d = {}
            # only what matching needs, kept in memory (a release is a few KB)
            hit = {k: d.get(k) for k in ("artists", "labels", "styles", "genres", "year")
                   if d.get(k)}
            if len(self._info) > 50000:
                self._info.clear()
            self._info[str(rid)] = hit
        return hit

    def annotate(self, owner: str, recs: list[dict]) -> list[dict]:
        return foryou.annotate(recs, self.profile(owner), self.info, self.cfg)
