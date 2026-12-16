"""More by this artist: which of the owner's own records are by the act of one of them.

A name counts as the same act when Discogs' artists dump says so (an alias, or a name
variation that shares a word with it) or when it is the act's name with a band behind it:
"Dave Burgess & The Toppers" and "Tex Beneke And His Orchestra" go with Dave Burgess and Tex
Beneke, and either half of "Paul Kantner, Jefferson Starship" finds the record. A single word is
never split off a longer name ("Simon" of "Simon & Garfunkel"). Records the app could not name,
or is unsure of, on which the artist's name was read, are listed apart (`seen`)."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from crategoblin.web import place
from crategoblin.web.stores import ANONYMOUS

_NUMBER = re.compile(r"\s+\(\d+\)$")
_JOIN = re.compile(r"\s*(?:,|/|;|=|&|\+|\b(?:and|with|featuring|feat|ft|vs|meets)\b\.?)\s*", re.IGNORECASE)
_BEHIND = re.compile(r"\s+(?:group|trio|quartet|quintet|sextet|orchestra|orch|band|combo)$")


def fold(name: str) -> str:
    """Comparable: no number, accents, case or leading The."""
    s = " ".join(place.words(_NUMBER.sub("", name or "")))
    return re.sub(r"^the (?=.)", "", s)


def acts(name: str) -> set[str]:
    """The acts a credit names, folded: the whole of it, and each part of two words or more."""
    name = _NUMBER.sub("", name or "").strip()
    whole = fold(name)
    if not whole or whole in ANONYMOUS:
        return set()
    out = {whole}
    for part in (whole, *(fold(p) for p in _JOIN.split(name))):
        if part.startswith(("his ", "her ", "their ", "all star")):
            continue
        for p in (part, _BEHIND.sub("", part)):
            if len(p.split()) > 1:
                out.add(p)
    return out


class Names:
    """The other names of an act, from the artists table; none when it is not there."""

    def __init__(self, db: Path | None):
        self.db = db

    def of(self, name: str) -> set[str]:
        """Folded: the act's own names, its aliases' and variations'."""
        out = acts(name)  # either act of a shared credit, the leader of a band
        own = fold(name)
        if not out or self.db is None or not Path(self.db).exists():
            return out
        con = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True)
        try:
            for (aid,) in con.execute("select id from artists where name = ?", (name.strip(),)).fetchall():
                for (n,) in con.execute(
                        "select name from artists where id in (select b from links where a = ? and "
                        "kind = 'alias' union select a from links where b = ? and kind = 'alias')",
                        (aid, aid)):
                    if len(fold(n).split()) > 1:  # "Barry" alone says too little
                        out.add(fold(n))
                for (n,) in con.execute("select name from variations where id = ?", (aid,)):
                    f = fold(n)
                    if len(f.split()) > 1 and any(len(w) > 3 and w in own.split() for w in f.split()):
                        out.add(f)
        except sqlite3.Error:
            pass
        finally:
            con.close()
        return out


def find(rows: list[dict], names: set[str]) -> tuple[list[dict], list[dict]]:
    """(records by the act, records on which only its name was read) among rows {"r": record}."""
    by, seen = [], []
    for x in rows:
        r = x["r"]
        if not r.get("wrong_only") and acts(r.get("artist") or "") & names:
            by.append(x)
        elif r.get("check") or r.get("wrong_only") or not r.get("title"):
            read = f" {' '.join(place.words(' '.join((str(r.get('text') or ''), place.guess(r)))))} "
            if any(f" {n} " in read for n in names if len(n.split()) > 1):
                seen.append(x)
    return by, seen
