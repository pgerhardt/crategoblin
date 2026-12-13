"""Most wanted: how many collectors want a record against how many already have it.

Read from the want and have counts pricing already fetched (ranked.json), so it costs
no Discogs requests. For an LP these are the album's (every pressing); for a 45 they are
whatever was priced (the single's master, or its release).

    ratio = (wants + 1) / (haves + 1)
    score = wants * min(ratio, ratio_cap) ** 2

Squaring the ratio keeps big common hits (1,900 want, 15,000 have) below a single with
fewer wants that almost nobody who wants it has found (365 want, 393 have). Under
`min_want` wants a record has no score: a handful of wants says little.

A record is listed under Most wanted from `list_ratio`, and a cheap one gets the WANTED
word from `badge_ratio` (a money word, WANT LIST or FLIP, comes first). This is a hint
to pick it up; it never changes a price and never sends an alert by itself.
"""

from __future__ import annotations

DEFAULTS = {"min_want": 50, "ratio_cap": 1.5, "list_ratio": 0.5, "badge_ratio": 0.8,
            "badge": True}


def ratio(r: dict) -> float:
    return ((r.get("want") or 0) + 1) / ((r.get("have") or 0) + 1)


def score(r: dict, cfg: dict | None = None) -> float | None:
    c = {**DEFAULTS, **(cfg or {})}
    w = r.get("want") or 0
    if w < c["min_want"]:
        return None
    return round(w * min(ratio(r), c["ratio_cap"]) ** 2, 1)


def annotate(recs: list[dict], cfg: dict | None = None) -> list[dict]:
    """Add mw_score, mw_listed and mw_hot to each record (in place); returns recs."""
    c = {**DEFAULTS, **(cfg or {})}
    for r in recs:
        s = score(r, c)
        r["mw_score"] = s
        r["mw_listed"] = s is not None and ratio(r) >= c["list_ratio"]
        r["mw_hot"] = bool(c["badge"] and s is not None and ratio(r) >= c["badge_ratio"]
                           and not r.get("check"))
    return recs
