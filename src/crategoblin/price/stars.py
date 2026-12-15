"""Hidden stars: a famous artist behind a pen name or real name on someone else's record
("M. Rebennack" is Dr. John), found from the credits on the record's own pressings.

The artists file of the Discogs dump says which names are one person (artists.db, aliases).
A credit counts only when it is on a track of the record's most-owned pressings: a foreign
single can carry another B-side by somebody else.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterable

# design, sound and paper work is not music; the rest of a record's credits is
NOT_MUSIC = re.compile(r"design|photo|liner|art direction|artwork|engineer|master|lacquer|cover|"
                       r"illustr|layout|typograph|notes|recorded|mixed|management|published",
                       re.IGNORECASE)
WRITER = re.compile(r"writ|compos|lyric|music by|words by|songwriter", re.IGNORECASE)
NOBODY = {194, 355, 118760}  # Various, Unknown Artist, No Artist


def plain(name: str) -> str:
    return re.sub(r"\s*\(\d+\)$", "", (name or "").strip())


def _words(name: str) -> set[str]:
    return {w for w in re.findall(r"[^\W\d_]{3,}", plain(name).lower())
            if w not in ("the", "and", "his", "her", "orchestra", "band", "singers", "chorus")}


def credits(rel: dict) -> Iterable[dict]:
    """{id, name (as printed), role, track} for each music credit of a release."""
    def out(e: dict, track: str) -> dict | None:
        if not e.get("id") or NOT_MUSIC.search(e.get("role") or ""):
            return None
        return {"id": int(e["id"]), "name": plain(e.get("anv") or e.get("name") or ""),
                "role": e.get("role") or "", "track": track}

    for t in rel.get("tracklist") or []:
        for tt in [t, *(t.get("sub_tracks") or [])]:
            for e in tt.get("extraartists") or []:
                if c := out(e, tt.get("title") or t.get("title") or ""):
                    yield c
    for e in rel.get("extraartists") or []:
        if c := out(e, e.get("tracks") or ""):
            yield c


def aliases(con: sqlite3.Connection, i: int) -> list[tuple[int, str]]:
    return con.execute("SELECT id, name FROM artists WHERE id IN (SELECT b FROM links WHERE a = ? "
                       "AND kind = 'alias' UNION SELECT a FROM links WHERE b = ? AND kind = 'alias')",
                       (i, i)).fetchall()


def hidden(rels: list[dict], con: sqlite3.Connection) -> list[dict]:
    """Every credit that is another name of an artist who is not the record's own act:
    {id, name, as, role, track}. `rels`: the record's pressings, the most owned first."""
    if not rels:
        return []
    acts = [a for a in rels[0].get("artists") or [] if a.get("id")]
    mains = {int(a["id"]) for a in acts}
    mains |= {i for m in list(mains) for i, _ in aliases(con, m)}
    act_words = set().union(*(_words(a.get("name") or "") for a in acts)) if acts else set()
    tracks = {(t.get("title") or "").lower() for t in rels[0].get("tracklist") or []}
    out: dict[tuple, dict] = {}
    for rel in rels:
        for c in credits(rel):
            if c["id"] in mains | NOBODY or (rel is not rels[0] and c["track"].lower() not in tracks):
                continue
            for i, name in aliases(con, c["id"]):
                # in plain sight: the same surname, or the act's own name
                if i in mains or _words(name) & (_words(c["name"]) | act_words):
                    continue
                out.setdefault((i, c["track"]), {"id": i, "name": plain(name), "as": c["name"],
                                                 "role": c["role"], "track": c["track"]})
    return list(out.values())


def found(rels: list[dict], con: sqlite3.Connection, fame: Callable[[int, str], float],
          least: float) -> list[dict]:
    """The hidden credits of artists at least this famous, the most famous name of a person only."""
    best: dict[tuple, dict] = {}
    for h in hidden(rels, con):
        if not WRITER.search(h["role"]):
            continue
        h["fame"] = fame(h["id"], h["name"])
        k = (h["as"], h["track"])
        if h["fame"] >= least and h["fame"] > best.get(k, {}).get("fame", -1):
            best[k] = h
    return sorted(best.values(), key=lambda h: -h["fame"])


def why(hits: list[dict]) -> str:
    """One plain line: Written by Dr. John, credited as "M. Rebennack", on "Poor Boy"."""
    h = hits[0]
    same = [x for x in hits if x["track"] == h["track"]]
    did = "Written by" if WRITER.search(h["role"]) else f"{h['role'].split(',')[0].split('[')[0].strip()}:"
    names = " and ".join(dict.fromkeys(x["name"] for x in same))
    as_ = " and ".join(dict.fromkeys(f"\"{x['as']}\"" for x in same))
    return f"{did} {names}, credited as {as_}" + (f", on \"{h['track']}\"" if h["track"] else "")


def vinyl_count(con: sqlite3.Connection) -> Callable[[int, str], int]:
    """Fame: how many vinyl releases the catalog has under this name (all kinds, reissues
    included). `con`: the catalog with every kind of vinyl."""
    seen: dict[str, int] = {}

    def count(_id: int, name: str) -> int:
        if name not in seen:
            words = " ".join(re.findall(r"\w+", name))
            seen[name] = con.execute(
                "SELECT count(*) FROM releases_fts JOIN releases r ON r.release_id = "
                "releases_fts.rowid WHERE releases_fts MATCH ? AND r.artist = ?",
                (f'artist : "{words}"', name)).fetchone()[0] if words else 0
        return seen[name]
    return count
