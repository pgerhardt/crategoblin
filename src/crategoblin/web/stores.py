"""Stores and repeat visits ("bin sessions", plan Milestone 8).

A store is the visits of one person that were filmed at the same place. Visits join
automatically when they have the same name, or were filmed within [places] same_store_m
of each other (where the first video was filmed, from its GPS; the phone's location when a
visit started only when there is no video location: a visit can be started in the car
park or down the road), unless both have names that clearly differ. They can also be joined by
hand ("same store as that visit") or kept apart ("a store of its own"):
visits.same_store holds '' (automatic), another visit's id, or '-'.

On a repeat visit each record is matched against the store's earlier visits of the same
kind (LPs against LPs, 45s against 45s): "new" if it was never seen there before, else
its earlier sightings (day, crate, place in the clip). The store page lists what the
latest visit's previous one showed and this one did not ("gone"). Crates are not the
same physical bins from one visit to the next, so crate numbers and positions are shown
as information only, never matched.

Records match by Discogs album: the master, or the release when it has none (a release
is mapped to its master through the local catalog when one is at hand). Rows the
pipeline was unsure of (check) match by name only, and so does an album named under two
different Discogs entries in two visits.
"""
from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from rapidfuzz import fuzz

from crategoblin.web.visits import Visit, Visits

ANONYMOUS = {"", "various", "unknown artist", "unknown", "various artists"}


# ---- records ----------------------------------------------------------------------------

def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^the\s+", "", s.replace("&", " and "))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


class Masters:
    """Release id -> master id from the local catalog (read-only; None when there is no
    catalog, as in tests)."""

    def __init__(self, path: Path | None):
        self.path = path if path and Path(path).exists() else None
        self._memo: dict[str, str] = {}

    def __call__(self, release_id: str) -> str:
        if not self.path or not str(release_id).isdigit():
            return ""
        if release_id not in self._memo:
            con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            try:
                row = con.execute("select master_id from releases where release_id = ?",
                                  (int(release_id),)).fetchone()
            except sqlite3.Error:
                row = None
            finally:
                con.close()
            self._memo[release_id] = str(row[0]) if row and row[0] else ""
        return self._memo[release_id]


def album(r: dict, master_of: Callable[[str], str] | None = None) -> str:
    """The Discogs album a sure record is ('m123' or 'r456'), '' for an unsure one."""
    if r.get("check") or r.get("kind") not in ("master", "release") or not r.get("id"):
        return ""
    if r["kind"] == "master":
        return f"m{r['id']}"
    m = str(r.get("master_of") or "") or (master_of(str(r["id"])) if master_of else "")
    return f"m{m}" if m else f"r{r['id']}"


def same_name(a: dict, b: dict) -> bool:
    """Artist and title agree (folded). A record with no real artist ("Various") needs
    the same long title."""
    ta, tb = fold(a.get("title", "")), fold(b.get("title", ""))
    if len(ta) < 3 or len(tb) < 3:
        return False
    aa, ab = fold(a.get("artist", "")), fold(b.get("artist", ""))
    if aa in ANONYMOUS or ab in ANONYMOUS:
        return aa == ab and len(ta) >= 16 and fuzz.ratio(ta, tb) >= 95
    return fuzz.ratio(ta, tb) >= 90 and fuzz.token_set_ratio(aa, ab) >= 85


def same_record(a: dict, b: dict, master_of: Callable[[str], str] | None = None) -> bool:
    ka, kb = album(a, master_of), album(b, master_of)
    if ka and ka == kb:
        return True
    if ka and kb and fold(a.get("artist", "")) in ANONYMOUS:
        return False  # two compilations Discogs tells apart ("Various - Greatest Hits")
    return same_name(a, b)


@dataclass
class Sighting:
    visit: Visit
    n: int            # crate number in that visit
    job: str
    r: dict

    def row(self) -> dict:
        return {"visit": self.visit.id, "started": self.visit.started, "crate": self.n,
                "t": self.r.get("t"), "job": self.job,
                "open": f"{self.r.get('kind')}-{self.r.get('id')}"}


def history(recs: list[dict], earlier: list[Sighting],
            master_of: Callable[[str], str] | None = None) -> int:
    """Mark each record with its sightings in `earlier` (latest first, one per visit) as
    r["seen_before"], and r["new_here"] when there are none. Returns how many are new."""
    new = 0
    for r in recs:
        found, visits = [], set()
        for s in earlier:
            if s.visit.id not in visits and same_record(r, s.r, master_of):
                visits.add(s.visit.id)
                found.append(s.row())
        r["seen_before"] = found
        r["new_here"] = not found
        new += not found
    return new


def gone(latest: list[dict], previous: list[Sighting],
         master_of: Callable[[str], str] | None = None) -> list[Sighting]:
    """Records the previous visit showed that the latest one did not (each once)."""
    out: list[Sighting] = []
    for s in previous:
        if not any(same_record(s.r, r, master_of) for r in latest) and \
                not any(same_record(s.r, o.r, master_of) for o in out):
            out.append(s)
    return out


# ---- stores -----------------------------------------------------------------------------

def metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def store_name(s: str) -> str:
    return fold(s.replace("’", "'"))


def joined(a: Visit, b: Visit, radius_m: float,
           at: dict[str, tuple[float, float]] | None = None) -> bool:
    """Two visits at the same store, going by name and place alone (`at`: where each was
    filmed, else its own lat/lon)."""
    na, nb = store_name(a.name), store_name(b.name)
    if na and na == nb:
        return True
    at = at or {}
    pa = at.get(a.id) or ((a.lat, a.lon) if a.lat is not None else None)
    pb = at.get(b.id) or ((b.lat, b.lon) if b.lat is not None else None)
    if pa is None or pb is None:
        return False
    d = metres(pa, pb)
    if na and nb and fuzz.token_set_ratio(na, nb) < 60 and d > 40:
        return False  # two named shops a few doors apart
    return d <= radius_m


@dataclass
class Store:
    id: str                     # its first visit's id
    name: str
    visits: list[Visit] = field(default_factory=list)  # oldest first


class Stores:
    def __init__(self, visits: Visits, radius_m: float = 150.0,
                 locate: Callable[[Visit], tuple[float, float] | None] | None = None):
        self.v, self.radius = visits, float(radius_m)
        self.locate = locate
        self.db, self._lock = visits.db, visits._lock
        with self._lock:
            cols = {r[1] for r in self.db.execute("pragma table_info(visits)")}
            for col, decl in (("same_store", "text not null default ''"),
                              ("film_lat", "real"), ("film_lon", "real")):
                if col not in cols:
                    self.db.execute(f"alter table visits add column {col} {decl}")
            self.db.commit()
        self._tried: set[str] = set()

    def filmed_at(self, vs: list[Visit]) -> dict[str, tuple[float, float]]:
        """Where each visit's first video was filmed (looked up once, then kept)."""
        with self._lock:
            have = {i: (la, lo) for i, la, lo in self.db.execute(
                "select id, film_lat, film_lon from visits where film_lat is not null")}
        for v in vs:
            if v.id not in have and v.id not in self._tried and self.locate:
                self._tried.add(v.id)  # once per process: a video still on its way
                at = self.locate(v)
                if at:
                    with self._lock:
                        self.db.execute("update visits set film_lat = ?, film_lon = ? "
                                        "where id = ?", (at[0], at[1], v.id))
                        self.db.commit()
                    have[v.id] = at
        return have

    def links(self, owner: str) -> dict[str, str]:
        with self._lock:
            return dict(self.db.execute("select id, same_store from visits where owner = ? "
                                        "and deleted_at is null", (owner,)).fetchall())

    def all(self, owner: str) -> list[Store]:
        """This person's stores, each with its visits oldest first; latest visit first."""
        vs = sorted(self.v.all(owner), key=lambda v: v.started)
        at = self.filmed_at(vs)
        link = self.links(owner)
        up = {v.id: v.id for v in vs}

        def root(x: str) -> str:
            while up[x] != x:
                up[x] = up[up[x]]
                x = up[x]
            return x

        def join(a: str, b: str) -> None:
            ra, rb = root(a), root(b)
            if ra != rb:
                up[max(ra, rb, key=order.get)] = min(ra, rb, key=order.get)

        order = {v.id: i for i, v in enumerate(vs)}
        for v in vs:
            if link.get(v.id) in up:
                join(v.id, link[v.id])
        for i, a in enumerate(vs):
            for b in vs[i + 1:]:
                if "-" not in (link.get(a.id), link.get(b.id)) and joined(a, b, self.radius, at):
                    join(a.id, b.id)
        groups: dict[str, list[Visit]] = {}
        for v in vs:
            groups.setdefault(root(v.id), []).append(v)
        stores = []
        for sid, members in groups.items():
            named = [v.name for v in members if v.name]
            stores.append(Store(sid, named[0] if named else "", members))
        stores.sort(key=lambda s: -s.visits[-1].started)
        return stores

    def of(self, v: Visit) -> Store:
        return next((s for s in self.all(v.owner) if any(x.id == v.id for x in s.visits)),
                    Store(v.id, v.name, [v]))

    def get(self, owner: str, sid: str) -> Store | None:
        return next((s for s in self.all(owner) if s.id == sid), None)

    def link(self, vid: str, to: str) -> None:
        """Join a visit to another's store (`to` a visit id), keep it apart ('-'), or
        go back to automatic ('')."""
        with self._lock:
            self.db.execute("update visits set same_store = ? where id = ?", (to[:12], vid))
            self.db.commit()
