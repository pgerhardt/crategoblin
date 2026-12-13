"""Favorites: songs a person hearted in the crate player (per person). The heart is taste,
not a verdict on the match (that is the thumbs). Kept with what was playing (the track and
its preview), and the record and the moment it was seen, so the Favorites list can show
where it was found and play it again. Not used by For you yet.
"""
from __future__ import annotations

import time

SCHEMA = """
create table if not exists favorites (
  owner text not null,
  job text not null,
  rkey text not null,                   -- the record's moment in its video
  kind text not null default '', id text not null default '',
  artist text not null default '', title text not null default '',
  track text not null default '', album text not null default '',
  preview_url text not null default '', apple_url text not null default '',
  at real not null,
  primary key (owner, job, rkey)
);
"""
COLS = ("job", "rkey", "kind", "id", "artist", "title", "track", "album", "preview_url",
        "apple_url", "at")


class Favorites:
    def __init__(self, store):
        self.db, self._lock = store.db, store._lock
        with self._lock:
            self.db.executescript(SCHEMA)
            self.db.commit()

    def set(self, owner: str, job: str, rkey: str, on: bool, rec: dict | None = None,
            song: dict | None = None) -> None:
        with self._lock:
            if not on:
                self.db.execute("delete from favorites where owner = ? and job = ? and "
                                "rkey = ?", (owner, job, rkey))
            else:
                r, s = rec or {}, song or {}
                self.db.execute(
                    "insert or replace into favorites (owner, job, rkey, kind, id, artist, "
                    "title, track, album, preview_url, apple_url, at) values "
                    "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (owner, job, rkey, str(r.get("kind") or ""), str(r.get("id") or ""),
                     r.get("artist") or "", r.get("title") or "", s.get("track") or "",
                     s.get("album") or "", s.get("preview_url") or "",
                     s.get("apple_url") or "", time.time()))
            self.db.commit()

    def has(self, owner: str, job: str, rkey: str) -> bool:
        with self._lock:
            return self.db.execute("select 1 from favorites where owner = ? and job = ? and "
                                   "rkey = ?", (owner, job, rkey)).fetchone() is not None

    def list(self, owner: str) -> list[dict]:
        """This person's favorites, the latest first."""
        with self._lock:
            rows = self.db.execute(f"select {', '.join(COLS)} from favorites where owner = ? "
                                   "order by at desc", (owner,)).fetchall()
        return [dict(zip(COLS, r)) for r in rows]
