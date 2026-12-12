"""Other Discogs masters for the same album.

Discogs often has several masters for what a shopper sees as one album: separate
recordings, reissues entered as their own master, or plain duplicates (Arthur Fiedler's
"Gaîté Parisienne" has at least four). From a cover alone the pipeline cannot tell them
apart, so which one it names can change between runs. Pricing over all of them keeps a
record's price from depending on that choice.

"Same album" is kept narrow on purpose: the same title (accents, punctuation and filler
words like "excerpts" ignored, plus a composer's name that one credit carries), the same
numbers and editions, and mostly the same artist credit.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter

from rapidfuzz import fuzz, utils

_WORD = re.compile(r"\w+")
_DIGITS = re.compile(r"\d+")
FILLER = {"the", "and", "a", "of", "his", "her", "orchestra", "excerpts", "highlights",
          "selections", "from"}
EDITION = {"vol", "volume", "part", "pt", "no", "series", "book", "ii", "iii", "iv", "v"}
COMPILATION = {"various", "various artists", "unknown artist"}


def plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return utils.default_process(s)


def same_title(a: str, b: str, artist_a: str, artist_b: str, cfg: dict) -> bool:
    """Titles of one album. Different numbers or editions never are ("The Singing Ranger"
    and "... Volume 2", "20 Solid Gold Hits" and "30 ..."). Otherwise close titles are,
    and so are titles that differ only by filler words or a name from either artist
    credit ("Offenbach Gaite Parisienne Excerpts" and "Gaite Parisienne")."""
    if set(_DIGITS.findall(a)) != set(_DIGITS.findall(b)):
        return False
    wa, wb = set(a.split()), set(b.split())
    if (wa ^ wb) & EDITION:
        return False
    if max(fuzz.ratio(a, b), fuzz.token_sort_ratio(a, b)) >= cfg["title_ratio"]:
        return True
    allowed = FILLER | set(artist_a.split()) | set(artist_b.split())
    ca, cb = Counter(a.split()), Counter(b.split())
    extra = set((ca - cb) + (cb - ca))  # repeats count: "Best Of The Best Of" differs
    return len((wa & wb) - FILLER) >= 2 and extra <= allowed


def overlap(a: str, b: str) -> float:
    """Shared words over the longer artist credit, filler aside: "Offenbach" alone does
    not match "Offenbach - Boston Pops Orchestra, Arthur Fiedler", nor "Wayne King And
    His Orchestra" "Benny Goodman And His Orchestra"."""
    x, y = set(a.split()) - FILLER, set(b.split()) - FILLER
    return len(x & y) / max(len(x), len(y), 1)


def siblings(con: sqlite3.Connection, master_id: int | str, cfg: dict) -> list[int]:
    """The album's masters: this one first, then the others by id (a stable order), at
    most cfg['max_entries'] in all. Matches of matches count too, so naming any one of
    them gives the same group (the artist rule alone is not symmetric enough)."""
    me = int(master_id)
    group, todo = {me}, [me]
    while todo and len(group) < cfg["max_entries"]:
        for other in sorted(_direct(con, todo.pop(0), cfg) - group):
            group.add(other)
            todo.append(other)
    return [me, *sorted(group - {me})[: cfg["max_entries"] - 1]]


def _direct(con: sqlite3.Connection, master_id: int, cfg: dict) -> set[int]:
    """Masters with the same title and mostly the same artist credit."""
    row = con.execute("SELECT artist, title FROM masters WHERE master_id = ?",
                      (master_id,)).fetchone()
    if not row:
        return set()
    artist, title = plain(row[0]), plain(row[1])
    two_in_one = "/" in (row[1] or "")
    if artist in COMPILATION:  # "Various – Carousel" says nothing about which album
        return set()
    words = [w for w in dict.fromkeys(_WORD.findall(title)) if len(w) > 2 and w not in FILLER]
    if not words:
        return set()
    query = " OR ".join(f'"{w}"' for w in words)
    found = set()
    for mid, a, t in con.execute(
            "SELECT m.master_id, m.artist, m.title FROM masters_fts f "
            "JOIN masters m ON m.master_id = f.rowid WHERE masters_fts MATCH ? "
            "ORDER BY bm25(masters_fts), m.master_id LIMIT ?",
            (query, cfg["fts_candidates"])):
        if ("/" in (t or "")) != two_in_one:  # "The Monkees / More Of The Monkees" is
            continue                            # two albums, not another copy of one
        a, t = plain(a), plain(t)
        if (mid != master_id and overlap(artist, a) >= cfg["artist_overlap"]
                and same_title(title, t, artist, a, cfg)):
            found.add(int(mid))
    return found
