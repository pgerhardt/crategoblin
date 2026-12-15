"""Keepers: records worth owning for the music, whatever they sell for.

pmg: musical significance and resale value are two separate measures. A $5 Ronnie Self
Columbia 45 from 1957 is one to keep; a $5 budget easy-listening compilation is not.
This scores the first, never touches a price, a tier or an alert.

From facts already on the box or in the read-only Discogs cache (one cached release
request per sure record, run after the results are shown):

    keeper = rating + demand + era + style + notability - compilation

- rating: vote-weighted (Bayesian) Discogs rating of the release, minus the prior,
  times `rating_weight` (a 4.4 from 400 votes counts, a 5.0 from 2 hardly).
- demand: `want_weight` x log10(1 + wants) + `ratio_weight` x min(wants/haves, 1.5), the
  second part only from `ratio_min_have` owners (pmg, 2026-12-15: "20 owners seems reasonable").
- era: `original` when the pressing is from within `original_years` of the album's
  first year (a period 45, a first-era LP); `reissue_penalty` when much later.
- style: the best and the worst entries of the [keeper.styles] table among the
  release's Discogs genres and styles (Rockabilly up, Easy Listening down).
- notability: `artist_weight` x log10(masters by the artist in the catalog), capped.
- compilation: `compilation_penalty` when Discogs calls the pressing a compilation.

The short reason ("1957 original · rockabilly · 365 want") is shown in a Keepers list.
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

FILE = "keepers.json"


def _num(x) -> int | None:
    try:
        n = int(str(x)[:4])
    except (TypeError, ValueError):
        return None
    return n if n > 1800 else None


def stars(rating: float, votes: int) -> str:
    """"★ 4.7 (3)": the plain Discogs average and how many voted (pmg, 2026-12-15)."""
    return f"★ {rating:.1f}" + (f" ({votes:,})" if votes else "")


def facts(rel: dict, master_year: int | None, artist_masters: int) -> dict:
    """What the score needs from a Discogs release (and the catalog)."""
    desc = [d.lower() for f in rel.get("formats") or [] for d in f.get("descriptions") or []]
    comm = rel.get("community") or {}
    r = comm.get("rating") or {}
    return {"year": _num(rel.get("year")) or _num(rel.get("released")),
            "master_year": master_year, "genres": rel.get("genres") or [],
            "styles": rel.get("styles") or [], "compilation": "compilation" in desc,
            "reissue": "reissue" in desc or "repress" in desc,
            "rating": float(r.get("average") or 0), "votes": int(r.get("count") or 0),
            "artist_masters": artist_masters}


def score(f: dict, want: int, have: int, cfg: dict) -> tuple[float, str]:
    """(keeper score, short reason)."""
    m, prior = float(cfg.get("m", 10)), float(cfg.get("prior", 3.7))
    v = f["votes"]
    rated = (v * f["rating"] + m * prior) / (v + m)
    s = float(cfg.get("rating_weight", 2.0)) * (rated - prior)
    want, have = max(0, want or 0), max(0, have or 0)
    s += float(cfg.get("want_weight", 0.5)) * math.log10(1 + want)
    if have >= int(cfg.get("ratio_min_have", 20)):  # 6 want, 5 have says nothing
        s += float(cfg.get("ratio_weight", 0.5)) * min((want + 1) / (have + 1), 1.5)
    why: list[str] = []
    year, first = f["year"], f["master_year"] or f["year"]
    if year and first and year - first <= int(cfg.get("original_years", 2)) and not f["reissue"]:
        s += float(cfg.get("original", 0.8))
        why.append(f"{first} original")
    elif year and first and year - first > int(cfg.get("reissue_after", 10)):
        s -= float(cfg.get("reissue_penalty", 0.4))
        why.append(f"{year} reissue of {first}")
    elif first:
        why.append(str(first))
    table = {k.lower(): float(w) for k, w in (cfg.get("styles") or {}).items()}
    tags = [t for t in (*f["styles"], *f["genres"]) if t.lower() in table]
    if tags:
        hi = max(tags, key=lambda t: table[t.lower()])
        lo = min(tags, key=lambda t: table[t.lower()])
        s += max(0.0, table[hi.lower()]) + min(0.0, table[lo.lower()])
        tag = hi if table[hi.lower()] > 0 else lo  # name what lifts it, if anything does
        why.append(tag.lower())
    elif f["styles"] or f["genres"]:
        why.append((f["styles"] or f["genres"])[0].lower())
    s += min(float(cfg.get("artist_cap", 0.9)),
             float(cfg.get("artist_weight", 0.3)) * math.log10(1 + f["artist_masters"]))
    if f["compilation"]:
        s -= float(cfg.get("compilation_penalty", 1.0))
        why.append("compilation")
    if want >= int(cfg.get("show_want", 50)):
        why.append(f"{want:,} want")
    if v >= int(cfg.get("show_votes", 10)) and f["rating"] >= float(cfg.get("show_rating", 4.0)):
        why.append(stars(f["rating"], v))
    return round(s, 3), " · ".join(why)


def artist_masters(con: sqlite3.Connection, artist: str) -> int:
    """Masters by this artist in the local catalog (a rough notability proxy)."""
    name = artist.split(" - ")[0].split(" / ")[0].strip()
    if name.lower() in ("various", "various artists", "unknown artist"):
        return 0
    words = [w for w in "".join(c if c.isalnum() else " " for c in name).split() if w]
    if not words:
        return 0
    q = "artist : (" + " ".join(f'"{w}"' for w in words[:6]) + ")"
    try:
        rows = con.execute("select m.artist from masters_fts f join masters m "
                           "on m.master_id = f.rowid where masters_fts match ? limit 2000",
                           (q,)).fetchall()
    except sqlite3.Error:
        return 0
    low = name.lower()
    return sum(1 for (a,) in rows if (a or "").lower().startswith(low))


def master_year(con: sqlite3.Connection, master_id) -> int | None:
    try:
        row = con.execute("select year from masters where master_id = ?",
                          (int(master_id),)).fetchone()
    except (sqlite3.Error, TypeError, ValueError):
        return None
    return _num(row[0]) if row and row[0] else None


def release_of(r: dict, con: sqlite3.Connection | None) -> tuple[str | None, bool]:
    """(the release whose facts stand for a record, is it a stand-in?): the release itself,
    the pressing read or picked, the album's most-owned pressing, else the album's main
    release in the catalog (a stand-in: an album with no pressing priced had no score)."""
    if r.get("kind") == "release":
        return str(r["id"]), False
    if r.get("kind") != "master":
        return None, False
    got = (r.get("common_ids") or r.get("pressing_ids") or [None])[0]
    if got or con is None:
        return (str(got) if got else None), False
    try:
        row = con.execute("select main_release_id from masters where master_id = ?",
                          (int(r["id"]),)).fetchone()
    except (sqlite3.Error, TypeError, ValueError):
        return None, False
    return (str(row[0]), True) if row and row[0] else (None, False)


def merge(recs: list[dict], run_dir: Path) -> list[dict]:
    """Add each record's keeper fields from run/keepers.json (in place)."""
    f = run_dir / FILE
    try:
        k = json.loads(f.read_text()) if f.exists() else {}
    except (OSError, ValueError):
        k = {}
    for r in recs:
        x = k.get(f"{r.get('kind')}-{r.get('id')}")
        if x:
            r["keeper"], r["keeper_why"] = x["keeper"], x["why"]
            if r.get("good_listen") is None and x.get("good_listen") is not None:
                r["rating"], r["votes"] = x["rating"], x["votes"]
                r["good_listen"] = x["good_listen"]
    return recs
