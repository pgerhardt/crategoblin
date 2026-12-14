"""Release details from the monthly Discogs dump, so the API is not asked for them.

A side table next to the catalog (its own file, [catalog] details_db): for every vinyl
release in the dump, its formats (name, qty, text, descriptions), track positions,
identifiers (barcode, matrix / runout) and labels with catalog numbers. These are what
sets.py (2+ disc sets) and pressing.py (telling pressings apart) read from a release.
Market data (prices, copies for sale, have / want, ratings) is not in the dump: that
still comes from the API.

`Local.release(rid)` answers in the API's shape for those fields, or None when the
release is not in the dump (newer than it, or not vinyl): the caller then asks the API.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from crategoblin.identify.catalog import _records

SCHEMA = """
CREATE TABLE details (release_id INTEGER PRIMARY KEY, master_id INTEGER,
                      formats TEXT, positions TEXT, identifiers TEXT, labels TEXT,
                      country TEXT, released TEXT);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def parse(path: Path, vinyl: str = "Vinyl") -> Iterator[tuple]:
    for r in _records(path, "release"):
        fmts = [{"name": f.get("name") or "", "qty": f.get("qty") or "1",
                 "text": f.get("text") or "",
                 "descriptions": [d.text for d in f.iter("description") if d.text]}
                for f in r.iter("format")]
        if not any(f["name"] == vinyl for f in fmts):
            continue
        tl = r.find("tracklist")  # top-level tracks only, as the API lists them
        pos = [(t.findtext("position") or "").strip()
               for t in (tl.findall("track") if tl is not None else [])]
        ids = [{"type": i.get("type") or "", "description": i.get("description") or "",
                "value": i.get("value") or ""} for i in r.iter("identifier")]
        lbs = r.find("labels")
        labels = [{"name": lb.get("name") or "", "catno": lb.get("catno") or ""}
                  for lb in (lbs.findall("label") if lbs is not None else [])]
        mid = r.findtext("master_id")
        yield (int(r.get("id")), int(mid) if mid and mid.strip().isdigit() else None,
               json.dumps(fmts, separators=(",", ":")),
               json.dumps([p for p in pos if p], separators=(",", ":")),
               json.dumps(ids, separators=(",", ":")),
               json.dumps(labels, separators=(",", ":")),
               (r.findtext("country") or "").strip(), (r.findtext("released") or "").strip())


def build(db_path: Path, releases: Path, batch: int = 5000, every: int = 500_000,
          log: Callable[[str], None] | None = None) -> int:
    """Write the side table to a temporary file, then move it into place."""
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    db_path = Path(db_path)
    tmp = db_path.with_name(db_path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    t0 = time.time()
    con = sqlite3.connect(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    n, rows = 0, []
    for row in parse(releases):
        rows.append(row)
        if len(rows) >= batch:
            con.executemany("INSERT INTO details VALUES (?,?,?,?,?,?,?,?)", rows)
            n += len(rows)
            rows = []
            if n % every < batch:
                log(f"{n:,} vinyl releases ({time.time() - t0:,.0f}s)")
    con.executemany("INSERT INTO details VALUES (?,?,?,?,?,?,?,?)", rows)
    n += len(rows)
    con.executemany("INSERT INTO meta VALUES (?,?)", {
        "releases_dump": releases.name, "rows": str(n),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "build_seconds": f"{time.time() - t0:.0f}"}.items())
    con.commit()
    con.close()
    os.replace(tmp, db_path)
    log(f"release details built at {db_path}: {n:,} rows in {time.time() - t0:,.0f}s")
    return n


class Local:
    """Release details from the side table, in the API's shape (only these fields)."""

    def __init__(self, db_path: Path):
        self.con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True,
                                   check_same_thread=False)
        self.hits = 0

    def release(self, rid) -> dict | None:
        try:
            row = self.con.execute(
                "SELECT master_id, formats, positions, identifiers, labels, country, released "
                "FROM details WHERE release_id = ?", (int(rid),)).fetchone()
        except (ValueError, sqlite3.Error):
            return None
        if row is None:
            return None
        self.hits += 1
        mid, fmts, pos, ids, labels, country, released = row
        return {"id": int(rid), "master_id": mid, "formats": json.loads(fmts),
                "tracklist": [{"position": p, "type_": "track"} for p in json.loads(pos)],
                "identifiers": json.loads(ids), "labels": json.loads(labels),
                "country": country, "released": released, "_local": True}


def open_local(cfg: dict, root: Path) -> Local | None:
    """The side table when [catalog] details_db is set and built, else None."""
    p = (cfg.get("catalog") or {}).get("details_db")
    if not p:
        return None
    path = root / p
    return Local(path) if path.exists() else None
