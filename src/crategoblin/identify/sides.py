"""Every side's title of the 7-inch singles in the monthly Discogs dump.

The catalog files a single under its A-side ("Kay Starr - Foolin' Around"), but a stack of
singles is often filmed B-side up ("Kay's Lament"). This side table, its own file next to
the catalog ([catalog] sides_db, `cg sides-build`), lists each 7-inch vinyl release's track
titles with a full-text index, so a label read finds its single by either side.
"""
from __future__ import annotations

import os
import re
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from crategoblin.identify.catalog import TOKENIZER, _records

SCHEMA = f"""
CREATE TABLE sides (release_id INTEGER PRIMARY KEY, tracks TEXT);
CREATE VIRTUAL TABLE sides_fts USING fts5(tracks, content='sides', content_rowid='release_id',
                                          tokenize='{TOKENIZER}');
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""
SEP = " / "


def parse(path: Path, size: str = '7"', most: int = 8) -> Iterator[tuple[int, str]]:
    """(release id, "A title / B title ...") for vinyl releases described as 7-inch with at
    most `most` tracks (singles and EPs, not 7-inch box sets)."""
    for r in _records(path, "release"):
        if not any(f.get("name") == "Vinyl" and any(d.text == size for d in f.iter("description"))
                   for f in r.iter("format")):
            continue
        tl = r.find("tracklist")
        titles = [(t.findtext("title") or "").strip()
                  for t in (tl.findall("track") if tl is not None else [])]
        titles = [t for t in titles if t]
        if titles and len(titles) <= most:
            yield int(r.get("id")), SEP.join(titles)


def build(db_path: Path, releases: Path, batch: int = 5000, every: int = 200_000,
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
            con.executemany("INSERT INTO sides VALUES (?,?)", rows)
            n += len(rows)
            rows = []
            if n % every < batch:
                log(f"{n:,} 7-inch releases ({time.time() - t0:,.0f}s)")
    con.executemany("INSERT INTO sides VALUES (?,?)", rows)
    n += len(rows)
    con.execute("INSERT INTO sides_fts(sides_fts) VALUES ('rebuild')")
    con.executemany("INSERT INTO meta VALUES (?,?)", {
        "releases_dump": releases.name, "rows": str(n),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "build_seconds": f"{time.time() - t0:.0f}"}.items())
    con.commit()
    con.close()
    os.replace(tmp, db_path)
    log(f"side titles built at {db_path}: {n:,} rows in {time.time() - t0:,.0f}s")
    return n


class Sides:
    """Releases whose track list holds a title read off a label."""

    def __init__(self, db_path: Path):
        self.con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True,
                                   check_same_thread=False)

    def find(self, title: str, limit: int = 50) -> list[tuple[int, list[str]]]:
        """[(release id, its track titles)] whose tracks contain every word of `title`."""
        words = re.findall(r"\w+", title.lower())
        if not words:
            return []
        q = " ".join(f'"{w}"' for w in words)
        try:
            rows = self.con.execute(
                "SELECT s.release_id, s.tracks FROM sides_fts JOIN sides s "
                "ON s.release_id = sides_fts.rowid WHERE sides_fts MATCH ? LIMIT ?",
                (q, limit)).fetchall()
        except sqlite3.Error:
            return []
        return [(rid, tracks.split(SEP)) for rid, tracks in rows]


def open_sides(cfg: dict, root: Path) -> Sides | None:
    p = (cfg.get("catalog") or {}).get("sides_db")
    if not p:
        return None
    path = root / p
    return Sides(path) if path.exists() else None
