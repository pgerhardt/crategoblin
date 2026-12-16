"""Covers that went by without a title the app could read, told once when the crate is over.

While filming a hint would come too late: a name takes 8 seconds (median) and most of these were
in view for under 3 (docs/clearer-2026-12-16.md). So the closed crate says "3 covers never showed
a title we could read", and the line opens their pictures. [web] untitled_line turns it on.
"""
from __future__ import annotations

NO_TITLE = {"no title read", "title not read", "name only", "seen, not named"}


def covers(recs: list[dict], ruled: set[str] = frozenset(), near: float = 5.0) -> list[dict]:
    """The rows of a crate, in its order, whose picture gave no title. Not a divider, nor one
    the owner said something about, nor one the app read a title for and could not find; a
    second look at an act's record within `near` seconds of a sure row of that act is that
    record, and two such looks in a row are one cover."""
    sure = [r for r in recs if not r.get("check") and r.get("artist")]
    out: list[dict] = []
    for r in sorted(recs, key=lambda r: float(r["t"])):
        why, act, t = r.get("why") or [], r.get("artist") or "", float(r["t"])
        if (not r.get("check") or r.get("divider") or not NO_TITLE & set(why)
                or f"{t:.1f}" in ruled or any(w.startswith("may say: ") for w in why)):
            continue
        if act and any(q["artist"] == act and abs(float(q["t"]) - t) <= near
                       for q in (*sure, *out[-1:]) if q.get("artist")):
            continue
        out.append(r)
    return out


def line(n: int) -> str:
    return "" if not n else (
        f"{n} cover{'s' if n != 1 else ''} never showed a title we could read")
