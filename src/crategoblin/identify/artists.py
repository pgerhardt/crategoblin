"""Who else an artist is, from the monthly Discogs artists dump.

A credit on a pressing names a Discogs artist ("Bernard Webb", 0 releases of his own); that
he is Paul McCartney lives only in the artists dump (aliases), as do group members ("Simon &
Garfunkel" is Paul Simon and Art Garfunkel) and name variations. This side table, its own
file next to the catalog ([catalog] artists_db, `cg artists-build`), keeps those links.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from crategoblin.identify.catalog import _records

SCHEMA = """
CREATE TABLE artists (id INTEGER PRIMARY KEY, name TEXT, realname TEXT);
CREATE TABLE links (a INTEGER, b INTEGER, kind TEXT);  -- kind: alias, member (a has member b)
CREATE TABLE variations (id INTEGER, name TEXT);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""
INDEXES = """
CREATE INDEX links_a ON links (a, kind);
CREATE INDEX links_b ON links (b, kind);
CREATE INDEX variations_id ON variations (id);
CREATE INDEX artists_name ON artists (name);
"""


def parse(path: Path) -> Iterator[tuple[tuple, list[tuple], list[tuple]]]:
    """(artist row, links, name variations) per artist."""
    for r in _records(path, "artist"):
        aid = int(r.findtext("id") or 0)
        if not aid:
            continue
        row = (aid, (r.findtext("name") or "").strip(), (r.findtext("realname") or "").strip())
        links = []
        for tag, kind in (("aliases", "alias"), ("members", "member")):
            for n in r.findall(f"{tag}/name"):
                if (n.get("id") or "").isdigit():
                    links.append((aid, int(n.get("id")), kind))
        var = [(aid, (n.text or "").strip()) for n in r.findall("namevariations/name")
               if (n.text or "").strip()]
        yield row, links, var


def build(db_path: Path, dump: Path, batch: int = 20000, every: int = 1_000_000,
          log: Callable[[str], None] | None = None) -> int:
    """Write the table to a temporary file, then move it into place."""
    log = log or (lambda s: print(s, file=sys.stderr, flush=True))
    db_path = Path(db_path)
    tmp = db_path.with_name(db_path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    t0 = time.time()
    con = sqlite3.connect(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    n, rows, links, var = 0, [], [], []

    def flush() -> None:
        con.executemany("INSERT INTO artists VALUES (?,?,?)", rows)
        con.executemany("INSERT INTO links VALUES (?,?,?)", links)
        con.executemany("INSERT INTO variations VALUES (?,?)", var)
        rows.clear(), links.clear(), var.clear()

    for row, ln, vr in parse(dump):
        rows.append(row)
        links += ln
        var += vr
        n += 1
        if len(rows) >= batch:
            flush()
            if n % every < batch:
                log(f"{n:,} artists ({time.time() - t0:,.0f}s)")
    flush()
    con.executescript(INDEXES)
    con.executemany("INSERT INTO meta VALUES (?,?)", {
        "artists_dump": dump.name, "rows": str(n),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "build_seconds": f"{time.time() - t0:.0f}"}.items())
    con.commit()
    con.close()
    os.replace(tmp, db_path)
    log(f"artists built at {db_path}: {n:,} artists in {time.time() - t0:,.0f}s")
    return n


class Artists:
    """Aliases and groups of a Discogs artist id."""

    def __init__(self, db_path: Path):
        self.con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True,
                                   check_same_thread=False)

    def name(self, aid: int) -> str:
        r = self.con.execute("SELECT name FROM artists WHERE id = ?", (aid,)).fetchone()
        return r[0] if r else ""

    def aliases(self, aid: int) -> list[int]:
        """Other artist ids the same person or act records as (both directions)."""
        out = {b for (b,) in self.con.execute(
            "SELECT b FROM links WHERE a = ? AND kind = 'alias'", (aid,))}
        out |= {a for (a,) in self.con.execute(
            "SELECT a FROM links WHERE b = ? AND kind = 'alias'", (aid,))}
        out.discard(aid)
        return sorted(out)

    def groups(self, aid: int) -> list[int]:
        """Groups this artist is listed as a member of."""
        return sorted(a for (a,) in self.con.execute(
            "SELECT a FROM links WHERE b = ? AND kind = 'member'", (aid,)))
