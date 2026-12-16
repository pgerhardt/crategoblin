"""A 12-inch single filed in a crate of LPs.

The catalog search of an LP crate leaves singles out ([formats] allowed), so that an album is
not named after its hit. A 12-inch single then stays unnamed however well it was read ("Stevie
Wonder / Skeletons"). Here it gets its turn, last: only when no step named the picture, the act
and the title read are the single's, letter for letter but for spelling habits, no LP has that act
and title, and a second witness agrees (the other model, or the text reader on the title).
"""
from __future__ import annotations

from rapidfuzz import fuzz

from crategoblin.identify import catalog, ocr, vlm

KIND = '12"'


def _plain(s: object) -> str:
    return vlm._fold(str(s or ""))


def _same(a: dict, b: dict) -> bool:
    return bool(_plain(a.get("title"))) and _plain(a.get("title")) == _plain(b.get("title")) \
        and fuzz.token_sort_ratio(_plain(a.get("artist")), _plain(b.get("artist"))) >= 90


def _printed(title: str, entry: dict, share: float) -> bool:
    """Most words of the title (two at least) are in what the text reader saw."""
    words = {w for w in _plain(title).split() if w not in vlm._FILLER}
    seen = set(_plain(entry.get("ocr_text")).split())
    return len(words) >= 2 and len(words & seen) >= share * len(words)


def single(con, entry: dict, cfg: dict) -> catalog.Candidate | None:
    reads = [d for d in (entry.get("claude_read"), entry.get("vlm_read")) if d]
    if not reads or (entry.get("claude_read") or {}).get("confident") is False:
        return None
    d = reads[0]
    act, title = _plain(d.get("artist")), _plain(d.get("title"))
    if not act or not title or act == title:
        return None
    if not (len(reads) == 2 and _same(*reads)
            or _printed(str(d["title"]), entry, cfg.get("printed_share", 0.8))):
        return None

    def fits(c: catalog.Candidate) -> bool:
        return fuzz.token_sort_ratio(act, _plain(c.artist)) >= 90 and \
            _plain(c.title).replace(" ", "") == title.replace(" ", "")

    q = f"{d['artist']} {d['title']}"
    # an LP of that name is for the steps before this one; a doubt between the two stays one
    if any(fits(c) for c in catalog._search(con, q, 20, 300, allowed=frozenset({"LP"}))):
        return None
    hits = [c for c in catalog._search(con, q, 20, 300, allowed=frozenset({KIND})) if fits(c)]
    masters = {c.id: c for c in hits if c.kind == "master"}
    if masters:
        return next(iter(masters.values())) if len(masters) == 1 else None
    return hits[0] if len(hits) == 1 else None


def mark(con, entries: list[dict], cfg: dict) -> int:
    """Name what is left; how many were. A name that stands in handwriting only stays out."""
    if not catalog.has_kinds(con):
        return 0
    n = 0
    for e in entries:
        if e.get("method") or e.get("master_id") or e.get("release_id") or e.get("handwriting"):
            continue
        c = single(con, e, cfg)
        if c is not None:
            ocr.name_entry(e, c, "twelve")
            n += 1
    return n
