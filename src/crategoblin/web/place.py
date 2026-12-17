"""Where a record sits, so it can be found again on a store's shelf: what is at the front of
its crate (on top of its stack, for 7-inch), its number from there, and what is on either side.

Positions count the rows as filmed, without those the owner folded into another or discarded.
`search` looks through the owner's own records, not Discogs: every row of every crate."""
from __future__ import annotations

import math
import re
import unicodedata

from rapidfuzz import fuzz


def name_of(r: dict) -> str:
    """The record in a line: its name, or what the app thinks an unnamed one may be."""
    if r.get("title") and not r.get("wrong_only"):
        return " – ".join(x for x in (r.get("artist"), r["title"]) if x)
    if r.get("divider"):
        return f"the divider {r['divider']}"
    if r.get("nameless"):
        return "a record with no name in the picture"
    g = "" if r.get("wrong_only") else guess(r)
    return f"not named, maybe {g}" if g else "a record not named yet"


def guess(r: dict) -> str:
    return next((w[9:] for w in r.get("why") or [] if w.startswith("may say: ")), "").strip()


def how_far(n: int, of: int) -> str:
    """"near the front", "about halfway", ... for record `n` of `of`."""
    f = (n - 0.5) / of
    return ("near the front" if f < 0.15 else "about a quarter of the way back" if f < 0.3 else
            "about a third of the way back" if f < 0.42 else "about halfway" if f < 0.58 else
            "about two thirds of the way back" if f < 0.72 else
            "about three quarters of the way back" if f < 0.87 else "near the back")


def annotate(recs: list[dict], job_id: str, kind: str | None, sides: int = 2,
             unread=lambda r: False) -> list[dict]:
    """Put `spot` on each record of one finished crate: its place among them. `unread` says of
    which rows only the artist was read (web.unread)."""
    order = sorted((r for r in recs if r.get("t") is not None), key=lambda r: r["t"])
    if not order:
        return recs
    stack, m, first = kind == "45", len(order), order[0]
    names = [f"{r['artist']}, album not read" if unread(r) else name_of(r) for r in order]
    pic = next((r["crop"] for r in order[:1] if r.get("crop")), "")
    for i, r in enumerate(order):
        r["spot"] = {
            "n": i + 1, "of": m, "stack": stack, "job": job_id, "first": names[0], "pic": pic,
            "t": first["t"], "from": "from the top" if stack else "from the front",
            "maybe": "" if r.get("title") else guess(r),
            "far": "" if stack or m < 6 else how_far(i + 1, m),
            "before": names[max(0, i - sides):i], "after": names[i + 1:i + 1 + sides]}
    return recs


# ---- search ------------------------------------------------------------------------------
def plain(s: str) -> str:
    """Lower case, without accents: "Tarragó" is tarrago."""
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower().replace("&", " and ")


def words(s: str) -> list[str]:
    return re.findall(r"[^\W_]+", re.sub(r"['’`]", "", plain(s)))


SMALL = {"the", "a", "an", "and", "of", "in", "on", "to", "for", "with", "by", "his", "her"}


class Row:
    """One record's words, in the order they count: its name, its numbers, what was read."""

    def __init__(self, r: dict):
        was = r.get("corrected_was") or {}
        nums = [r.get("catno"), r.get("catno_read")]
        named = not r.get("wrong_only")
        self.name = set(words(f"{r.get('artist') or ''} {r.get('title') or ''}")) if named else set()
        self.maybe = set(words(" ".join(str(x or "") for x in (
            guess(r), r.get("text"), r.get("label"), r.get("series"), was.get("title"),
            was.get("artist"), *nums))))
        self.tight = "".join(words(f"{r.get('artist') or ''} {r.get('title') or ''}")) if named else ""
        self.nums = ["".join(words(x)) for n in nums for x in str(n or "").split(",") if x.strip()]
        self.read = "".join(words(str(r.get("text") or "")))

    def word(self, w: str) -> float:
        """How well one typed word fits, 0 to 1."""
        if w in self.name:
            return 1.0
        if any(w in n for n in self.nums) and any(c.isdigit() for c in w) and len(w) > 2:
            return 1.0
        if len(w) > 2 and any(x.startswith(w) for x in self.name):
            return 0.95
        if len(w) > 3 and max((fuzz.ratio(w, x) for x in self.name), default=0) >= 78:
            return 0.85
        if w in self.maybe or len(w) > 3 and any(x.startswith(w) for x in self.maybe):
            return 0.75
        if len(w) > 4 and max((fuzz.ratio(w, x) for x in self.maybe), default=0) >= 82:
            return 0.6
        return 0.0


def search(rows: list[dict], q: str, enough: float = 0.55, most: int = 60) -> tuple[list, list]:
    """(the records that fit, close ones) among rows {"r": record, ...}, best first. No word
    is required; a letter wrong, a missing accent or a run-together name is forgiven."""
    typed = list(dict.fromkeys(words(q)))[:12]
    tight = "".join(words(q))
    if not typed or len(tight) < 2:
        return [], []
    have = [(x, Row(x["r"])) for x in rows]
    fits = [[row.word(w) for w in typed] for _, row in have]
    weight = []
    for i, w in enumerate(typed):  # a rare word says more; one no record has says little
        n = sum(f[i] > 0.7 for f in fits)
        weight.append(0.25 if not n else 0.2 if w in SMALL else math.log(2 + len(rows) / n))
    got = []
    for (x, row), f in zip(have, fits, strict=True):
        s = sum(a * b for a, b in zip(f, weight, strict=True)) / sum(weight)
        if len(tight) > 4:  # "bopalena", "ED-2001" typed as ed2001
            if any(tight == n for n in row.nums):
                s = 2.0
            elif tight in row.tight or any(tight in n for n in row.nums):
                s = max(s, 1.0)
            elif any(c.isdigit() for c in tight) and tight in row.read:
                s = max(s, 0.75)
        if s >= enough:
            got.append((s, x))
    got.sort(key=lambda g: -g[0])  # stable: equal ones keep the order they came in
    best = got[0][0] if got else 0
    sure = [x for s, x in got if s >= min(0.9, best - 0.1)]
    near = [x for s, x in got if s < min(0.9, best - 0.1)]
    return sure[:most], near[:12]


def by_song(rows: list[dict], q: str, skip: list[dict] = (), enough: float = 0.85,
            most: int = 20) -> list[dict]:
    """The rows with a song on them ("songs": titles) that fits what was typed; words of the
    record's own name may be typed along with it. Each gets `song`, the one that fits."""
    typed = [w for w in dict.fromkeys(words(q)) if w not in SMALL][:12]
    if not typed:
        return []
    left = [x for x in rows if x.get("songs") and not any(x is y for y in skip)]
    sets = [[(s, set(words(s))) for s in x["songs"]] for x in left]
    every = set().union(*(w for row in sets for _, w in row)) if sets else set()
    like = {w: {v for v in every if v == w or len(w) > 3 and (
        v.startswith(w) or fuzz.ratio(w, v) >= 80)} for w in typed}
    got = []
    for x, row in zip(left, sets, strict=True):
        name = set(words(f"{x['r'].get('artist') or ''} {x['r'].get('title') or ''}"))
        best = (0.0, 0.0, "")
        for s, have in row:
            on = [bool(like[w] & have) for w in typed]
            fit = sum(a or w in name for a, w in zip(on, typed, strict=True)) / len(typed)
            if any(a and w not in name for a, w in zip(on, typed, strict=True)):
                best = max(best, (fit, fuzz.ratio(" ".join(typed), plain(s)), s))
        if best[0] >= enough:
            got.append((best, x))
    got.sort(key=lambda g: (-g[0][0], -g[0][1]))
    for best, x in got[:most]:
        x["song"] = best[2]
    return [x for _, x in got[:most]]
